import asyncio
import uuid
import json
from datetime import datetime, timezone
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from database.client import get_client
from services.deepgram_service import create_deepgram_connection
from services.elevenlabs_service import text_to_mp3
from agent.main_agent import main_agent_executor, SUPERVISOR_PROMPT
from agent.state import DentalCallState
from langchain_core.messages import HumanMessage, SystemMessage
from utils.logger import get_logger
from utils.session import load_session_from_db, save_session_to_db
from config import settings

logger = get_logger(__name__)
router = APIRouter()

# In-memory session store for browser calls
browser_sessions: dict[str, DentalCallState] = {}

# Track the in-flight reply task per session so we can cancel it on barge-in
active_reply_tasks: dict[str, asyncio.Task] = {}


def init_state(call_sid: str, call_log_id: str | None = None) -> DentalCallState:
    # Inject current date so the LLM and all sub-agents can resolve relative dates (tomorrow, next week, etc.)
    today_str = datetime.now().strftime("%A, %B %d, %Y")
    system_prompt_with_date = SUPERVISOR_PROMPT + f"\n\nIMPORTANT: Today's date is {today_str}. Use this to resolve relative dates."

    return {
        "call_sid": call_sid,
        "call_log_id": call_log_id,
        "patient_id": None,
        "is_new_patient": False,
        "verified": False,
        "active_agent": None,
        "messages": [SystemMessage(content=system_prompt_with_date)],
        "subagent_messages": [],
        "last_action_result": None,
        "error": None,
    }


async def generate_reply(transcript: str, call_sid: str, websocket: WebSocket) -> bytes | None:
    """
    Passes transcript to agent, gets response text, sends it to UI, and converts to MP3 audio.
    Returns raw MP3 bytes or None on error.
    """
    state = browser_sessions.get(call_sid)
    if not state and settings.use_db_session:
        state = await asyncio.to_thread(load_session_from_db, call_sid)
    if not state:
        state = init_state(call_sid)
    prev_msg_count = len(state["messages"])
    state["messages"] = list(state["messages"]) + [HumanMessage(content=transcript)]

    try:
        result = await main_agent_executor.ainvoke(state)
        browser_sessions[call_sid] = result
        if settings.use_db_session:
            # Dispatch to a background thread to prevent blocking the ASGI event loop
            asyncio.create_task(asyncio.to_thread(save_session_to_db, result.get("call_log_id"), result))

        # Extract new AI messages generated in this turn
        new_messages = result["messages"][prev_msg_count + 1:]

        ai_contents = []
        for msg in new_messages:
            if msg.type == "ai" and getattr(msg, "content", ""):
                content = msg.content.strip()
                try:
                    parsed = json.loads(content)
                    if "active_agent" in parsed:
                        ai_contents.append("Please hold on for a moment while I transfer you.")
                        continue
                    if "action" in parsed:
                        # For errors: speak the error message so the user isn't left in silence
                        if parsed.get("action") == "error" and parsed.get("error"):
                            ai_contents.append(parsed["error"])
                        # For complete: the main agent will follow up — no need to speak raw JSON
                        continue
                except Exception:
                    pass

                # Double-check to exclude any raw JSON strings
                if "active_agent" not in content and "action" not in content:
                    ai_contents.append(content)

        ai_message = " ".join(ai_contents).strip()
        if not ai_message:
            ai_message = "Please hold on for a moment."

        # 1. Instantly send the text response to the UI so the user sees it
        try:
            await websocket.send_json({"event": "transcript", "text": ai_message, "speaker": "agent"})
        except Exception:
            pass  # Ignore websocket errors here

        # 2. Turn to audio — catch TTS failures separately so they don't crash the WS loop
        try:
            audio_bytes = await text_to_mp3(ai_message, call_sid)
            return audio_bytes
        except Exception as tts_err:
            logger.error(f"TTS failed for call {call_sid}: {tts_err}")
            # Notify the frontend UI about the TTS failure without crashing the connection
            try:
                await websocket.send_json({
                    "event": "error",
                    "message": "Voice service is temporarily unavailable. Please check ElevenLabs API key / quota."
                })
            except Exception:
                pass
            return None

    except asyncio.CancelledError:
        # Task was cancelled (barge-in) — this is expected, exit cleanly
        logger.info("Reply task cancelled due to barge-in", extra={"call_sid": call_sid})
        return None
    except Exception as e:
        logger.error(f"Error in main agent (browser): {e}")
        return None


async def generate_greeting(call_sid: str, websocket: WebSocket) -> bytes | None:
    """
    Triggers the AI to produce its opening greeting immediately on call connect,
    without waiting for the user to speak first.
    """
    # Use a synthetic trigger message that tells Sara to greet
    greeting_trigger = "[CALL_STARTED] — Greet the caller warmly. Introduce yourself as Sara from SmileCare Dental Clinic and ask how you can help."
    return await generate_reply(greeting_trigger, call_sid, websocket)


def _cancel_active_task(call_sid: str) -> None:
    """Cancel any in-flight reply task for this session (barge-in support)."""
    task = active_reply_tasks.pop(call_sid, None)
    if task and not task.done():
        task.cancel()
        logger.info("Cancelled in-flight reply task", extra={"call_sid": call_sid})


@router.websocket("/browser")
async def websocket_endpoint(websocket: WebSocket):
    """
    WebSocket endpoint for the browser-based frontend.
    Accepts:
      - Raw binary audio chunks (PCM16, 16kHz) → forwarded to Deepgram
      - JSON text messages: {"event": "barge_in"} → cancels in-flight TTS reply
    Returns:
      - JSON text: transcripts, status events
      - Binary: MP3 audio from ElevenLabs
    """
    await websocket.accept()
    call_sid = f"browser_{uuid.uuid4().hex[:8]}"
    logger.info("Browser call started", extra={"call_sid": call_sid})

    # Create call log in database
    db = get_client()
    try:
        res = await asyncio.to_thread(
            lambda: db.table("call_logs").insert({
                "twilio_call_sid": call_sid,
                "status": "initiated",
                "caller_number": "BrowserClient",
                "called_number": "SmileCareAI"
            }).execute()
        )
        call_log_id = res.data[0]["id"] if res.data else None
        
        # Pre-populate the session so the call_log_id is securely tracked
        browser_sessions[call_sid] = init_state(call_sid, call_log_id)
    except Exception as e:
        logger.error(f"Failed to create call log in DB: {e}", extra={"call_sid": call_sid})

    # Send a welcome message payload so frontend knows we are connected
    await websocket.send_json({"event": "connected", "call_sid": call_sid})

    async def on_transcript(transcript: str, confidence: float) -> None:
        """Callback from Deepgram when a sentence is fully transcribed."""
        # Cancel any in-flight reply from the previous turn (barge-in at the server level)
        _cancel_active_task(call_sid)

        # 1. Send text to frontend for the UI transcript display
        try:
            await websocket.send_json({"event": "transcript", "text": transcript, "speaker": "user"})
        except Exception:
            pass

        # 2. Wrap the reply in a cancellable task
        task = asyncio.create_task(generate_reply(transcript, call_sid, websocket))
        active_reply_tasks[call_sid] = task

        try:
            audio_bytes = await task
        except asyncio.CancelledError:
            return
        finally:
            active_reply_tasks.pop(call_sid, None)

        if audio_bytes:
            try:
                await websocket.send_bytes(audio_bytes)
            except Exception:
                pass

    # Setup Deepgram — endpointing at 800ms: snappier than default 1200ms
    # but still long enough for users to finish saying a phone number or email
    try:
        dg_connection = await create_deepgram_connection(
            on_transcript,
            call_sid=call_sid,
            encoding="linear16",
            sample_rate=16000,
            endpointing=settings.deepgram_endpointing      # Configurable silence delay (default 1500ms) for phone numbers + barge-in
        )
    except Exception as exc:
        logger.exception("Deepgram connection failed", extra={"call_sid": call_sid, "error": str(exc)})
        try:
            await asyncio.to_thread(
                lambda: db.table("call_logs").update({
                    "status": "failed",
                    "ended_at": datetime.now(timezone.utc).isoformat()
                }).eq("twilio_call_sid", call_sid).execute()
            )
        except Exception:
            pass
        await websocket.close(code=1011)
        return

    # ── Send the greeting immediately after Deepgram is ready ─────────────
    try:
        greeting_task = asyncio.create_task(generate_greeting(call_sid, websocket))
        active_reply_tasks[call_sid] = greeting_task
        greeting_audio = await greeting_task
        active_reply_tasks.pop(call_sid, None)
        if greeting_audio:
            await websocket.send_bytes(greeting_audio)
    except Exception as exc:
        logger.warning(f"Greeting failed (non-fatal): {exc}", extra={"call_sid": call_sid})
        active_reply_tasks.pop(call_sid, None)

    # ── Main receive loop ──────────────────────────────────────────────────
    try:
        while True:
            # Use receive() to handle both binary audio and JSON control messages
            message = await websocket.receive()

            if "bytes" in message and message["bytes"]:
                # Raw PCM audio from the microphone → forward to Deepgram
                if dg_connection:
                    await dg_connection.send(message["bytes"])

            elif "text" in message and message["text"]:
                # JSON control message from the frontend
                try:
                    data = json.loads(message["text"])
                    if data.get("event") == "barge_in":
                        logger.info("Barge-in received from frontend", extra={"call_sid": call_sid})
                        _cancel_active_task(call_sid)
                except Exception:
                    pass

    except WebSocketDisconnect:
        logger.info("Browser disconnected", extra={"call_sid": call_sid})
    except Exception as exc:
        logger.exception("Error in browser websocket loop", extra={"call_sid": call_sid, "error": str(exc)})
    finally:
        # Cancel any lingering task
        _cancel_active_task(call_sid)

        ended_at = datetime.now(timezone.utc)
        patient_id = None
        transcript_json = []

        state = browser_sessions.pop(call_sid, None)
        if not state and settings.use_db_session:
            state = await asyncio.to_thread(load_session_from_db, call_sid)
        
        if state:
            patient_id = state.get("patient_id")
            for msg in state["messages"]:
                if msg.type in ("human", "ai") and msg.content:
                    # Skip internal trigger messages
                    if "[CALL_STARTED]" in msg.content:
                        continue
                    transcript_json.append({
                        "speaker": "user" if msg.type == "human" else "agent",
                        "content": msg.content,
                        "spoken_at": ended_at.isoformat()
                    })

        # Update call log on complete
        try:
            await asyncio.to_thread(
                lambda: db.table("call_logs").update({
                    "status": "completed",
                    "patient_id": patient_id,
                    "ended_at": ended_at.isoformat(),
                    "transcript": transcript_json
                }).eq("twilio_call_sid", call_sid).execute()
            )
        except Exception as e:
            logger.error(f"Failed to update call log in DB: {e}", extra={"call_sid": call_sid})

        try:
            await dg_connection.finish()
        except Exception:
            pass
        logger.info("Browser call finished", extra={"call_sid": call_sid})
