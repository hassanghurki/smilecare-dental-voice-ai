"""
services/elevenlabs_service.py — Text-to-speech via ElevenLabs.

Returns raw MP3 bytes suitable for forwarding directly to the browser.
"""

from __future__ import annotations

import httpx

from config import settings
from utils.logger import get_logger

logger = get_logger(__name__)

_ELEVENLABS_BASE = "https://api.elevenlabs.io/v1"


async def text_to_mp3(text: str, call_sid: str = "") -> bytes:
    """
    Convert *text* to raw mp3 audio bytes using ElevenLabs.
    This is ideal for standard browser playback.
    """
    url = (
        f"{_ELEVENLABS_BASE}/text-to-speech"
        f"/{settings.elevenlabs_voice_id}"
        f"/stream"
    )

    headers = {
        "xi-api-key": settings.elevenlabs_api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }

    payload = {
        "text": text,
        "model_id": "eleven_turbo_v2",
        "output_format": "mp3_44100_128",
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.75,
        },
    }

    logger.info(
        "Requesting ElevenLabs TTS (MP3)",
        extra={"call_sid": call_sid, "text_length": len(text)},
    )

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(url, json=payload, headers=headers)

        if response.status_code != 200:
            logger.error(
                "ElevenLabs TTS (MP3) request failed",
                extra={
                    "call_sid": call_sid,
                    "status": response.status_code,
                    "body": response.text[:200],
                },
            )
            response.raise_for_status()

        audio_bytes = response.content

    return audio_bytes
