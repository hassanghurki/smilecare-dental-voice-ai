import pytest
import asyncio
from unittest.mock import patch, AsyncMock, MagicMock
from ws.browser_handler import generate_reply, browser_sessions
from config import settings
from agent.state import DentalCallState
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

@pytest.fixture
def mock_websocket():
    return AsyncMock()

@pytest.fixture
def mock_db_state():
    return {
        "call_sid": "browser_test123",
        "call_log_id": "log_789",
        "patient_id": "pat_000",
        "is_new_patient": False,
        "verified": True,
        "active_agent": "reschedule",
        "messages": [
            SystemMessage(content="System prompt"),
            HumanMessage(content="I want to reschedule"),
            AIMessage(content="Sure, what time?")
        ],
        "subagent_messages": [],
        "last_action_result": None,
        "error": None
    }

@pytest.mark.asyncio
async def test_session_resumption_from_db(mock_websocket, mock_db_state):
    # Ensure in-memory store is empty
    call_sid = "browser_test123"
    browser_sessions.pop(call_sid, None)
    
    # Enable DB session
    settings.use_db_session = True

    # Patch the DB loader to return our mock state
    with patch("ws.browser_handler.load_session_from_db") as mock_load:
        mock_load.return_value = mock_db_state
        
        # Patch the agent executor so it doesn't actually run LangChain
        with patch("ws.browser_handler.main_agent_executor.ainvoke", new_callable=AsyncMock) as mock_ainvoke:
            
            # The agent returns the state with a new AI message appended
            mock_returned_state = mock_db_state.copy()
            mock_returned_state["messages"] = mock_db_state["messages"] + [
                HumanMessage(content="Next Tuesday"),
                AIMessage(content="Okay, booked for Tuesday.")
            ]
            mock_ainvoke.return_value = mock_returned_state

            # Patch TTS so we don't call ElevenLabs
            with patch("ws.browser_handler.text_to_mp3", new_callable=AsyncMock) as mock_tts:
                mock_tts.return_value = b"audio_bytes"

                # Patch save_session_to_db to verify it gets called
                with patch("ws.browser_handler.save_session_to_db") as mock_save:
                    
                    # 1. Execute the reply generation
                    result = await generate_reply("Next Tuesday", call_sid, mock_websocket)

                    # 2. Yield to allow the background save task to execute
                    await asyncio.sleep(0.1)

                    # Assertions
                    # Did it load from DB?
                    mock_load.assert_called_once_with(call_sid)
                    
                    # Did it pass the loaded state to the agent?
                    called_state = mock_ainvoke.call_args[0][0]
                    assert called_state["active_agent"] == "reschedule"
                    assert called_state["verified"] is True
                    
                    # Did it save back to the DB?
                    mock_save.assert_called_once()
                    assert mock_save.call_args[0][0] == "log_789"
                    
                    # Did it update the in-memory cache?
                    assert call_sid in browser_sessions
                    assert browser_sessions[call_sid]["active_agent"] == "reschedule"
                    assert len(browser_sessions[call_sid]["messages"]) == 5
                    
                    # Did it return audio?
                    assert result == b"audio_bytes"
