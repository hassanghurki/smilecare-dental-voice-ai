"""
services/deepgram_service.py — Real-time speech-to-text via Deepgram SDK v3+.

Creates a live transcription connection configured for Twilio's µ-law 8 kHz
audio stream.  The caller supplies an async callback that fires on each
final transcript.
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from deepgram import (
    DeepgramClient,
    DeepgramClientOptions,
    LiveOptions,
    LiveTranscriptionEvents,
)

from config import settings
from utils.logger import get_logger

logger = get_logger(__name__)

TranscriptCallback = Callable[[str, float], Awaitable[None]]


async def create_deepgram_connection(
    on_transcript: TranscriptCallback,
    call_sid: str = "",
    encoding: str = "mulaw",
    sample_rate: int = 8000,
    endpointing: int = 1000
) -> "DeepgramClient":
    """
    Open a Deepgram live-transcription WebSocket.
    """
    loop = asyncio.get_event_loop()

    client = DeepgramClient(
        settings.deepgram_api_key,
        config=DeepgramClientOptions(verbose=False),
    )

    dg_connection = client.listen.asynclive.v("1")

    # ── Event Handlers ────────────────────────────────────────────────────

    async def _on_message(self, result, **kwargs):  # type: ignore[override]
        """Called by Deepgram for every transcription result."""
        try:
            sentence = result.channel.alternatives[0].transcript
            confidence = result.channel.alternatives[0].confidence or 0.0
            is_final = result.is_final

            if sentence and is_final:
                logger.info(
                    "Deepgram final transcript",
                    extra={"call_sid": call_sid, "transcript": sentence},
                )
                await on_transcript(sentence, confidence)
        except Exception as exc:
            logger.exception(
                "Error processing Deepgram transcript",
                extra={"call_sid": call_sid, "error": str(exc)},
            )

    async def _on_error(self, error, **kwargs):  # type: ignore[override]
        logger.error(
            "Deepgram error",
            extra={"call_sid": call_sid, "error": str(error)},
        )

    async def _on_close(self, close, **kwargs):  # type: ignore[override]
        logger.info("Deepgram connection closed", extra={"call_sid": call_sid})

    dg_connection.on(LiveTranscriptionEvents.Transcript, _on_message)
    dg_connection.on(LiveTranscriptionEvents.Error, _on_error)
    dg_connection.on(LiveTranscriptionEvents.Close, _on_close)

    # ── Live Options ──────────────────────────────────────────────────────
    options = LiveOptions(
        model="nova-2",
        language="en-US",
        encoding=encoding,
        sample_rate=sample_rate,
        channels=1,
        punctuate=True,
        interim_results=False,
        endpointing=endpointing,
    )

    started = await dg_connection.start(options)
    if not started:
        raise RuntimeError("Failed to start Deepgram live transcription connection")

    logger.info("Deepgram live connection started", extra={"call_sid": call_sid})
    return dg_connection
