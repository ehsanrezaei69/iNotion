"""
Whisper transcription helper.
Receives audio file (WebM/OGG/MP4) and returns Persian text via OpenAI Whisper API.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


async def transcribe_audio(audio_bytes: bytes, filename: str = "voice.webm") -> str:
    """
    Send audio bytes to OpenAI Whisper and return transcribed text in Persian.
    Raises RuntimeError on failure.
    """
    try:
        from openai import AsyncOpenAI
    except ImportError as exc:
        raise RuntimeError("openai package not installed") from exc

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set")

    suffix = Path(filename).suffix or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name

    try:
        client = AsyncOpenAI(api_key=api_key)
        with open(tmp_path, "rb") as f:
            transcript = await client.audio.transcriptions.create(
                model="whisper-1",
                file=(filename, f, _mime_for(suffix)),
                language="fa",
                response_format="text",
            )
        return str(transcript).strip()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _mime_for(suffix: str) -> str:
    mapping = {
        ".webm": "audio/webm",
        ".ogg": "audio/ogg",
        ".mp4": "audio/mp4",
        ".m4a": "audio/mp4",
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
    }
    return mapping.get(suffix.lower(), "audio/webm")
