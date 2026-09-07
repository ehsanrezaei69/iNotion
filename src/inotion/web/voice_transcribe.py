"""
Voice transcription helper.
Receives audio file (WebM/OGG/MP4) and returns Persian text.

Provider priority:
  1. Groq whisper-large-v3  — if GROQ_API_KEY is set (higher accuracy, ~189x speed)
  2. OpenAI whisper-1       — fallback if OPENAI_API_KEY is set

Groq free tier: 7200 seconds/day  https://console.groq.com
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


async def transcribe_audio(audio_bytes: bytes, filename: str = "voice.webm") -> str:
    """
    Transcribe audio bytes to Persian text.
    Tries Groq first (better Persian accuracy), falls back to OpenAI Whisper
    when Groq is missing or fails (e.g. 403 / network).
    Raises RuntimeError if neither API key is configured / usable.
    """
    import logging

    logger = logging.getLogger(__name__)
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    if groq_key:
        try:
            return await _transcribe_groq(audio_bytes, filename, groq_key)
        except Exception as exc:  # noqa: BLE001
            if not openai_key:
                raise
            logger.warning("Groq transcription failed (%s); falling back to OpenAI Whisper", exc)

    if openai_key:
        return await _transcribe_openai(audio_bytes, filename, openai_key)

    raise RuntimeError(
        "No transcription API key set. "
        "Set GROQ_API_KEY (recommended) or OPENAI_API_KEY."
    )


async def _transcribe_groq(audio_bytes: bytes, filename: str, api_key: str) -> str:
    """Use Groq whisper-large-v3 — higher accuracy for Persian, ~189x real-time speed."""
    try:
        from groq import AsyncGroq
    except ImportError as exc:
        raise RuntimeError("groq package not installed — run: pip install groq") from exc

    suffix = Path(filename).suffix or ".webm"
    tmp_path = _write_tmp(audio_bytes, suffix)
    try:
        client = AsyncGroq(api_key=api_key)
        with open(tmp_path, "rb") as f:
            transcript = await client.audio.transcriptions.create(
                model="whisper-large-v3",
                file=(filename, f, _mime_for(suffix)),
                language="fa",
                response_format="text",
            )
        return str(transcript).strip()
    finally:
        _remove_tmp(tmp_path)


async def _transcribe_openai(audio_bytes: bytes, filename: str, api_key: str) -> str:
    """Fallback: OpenAI whisper-1."""
    try:
        from openai import AsyncOpenAI
    except ImportError as exc:
        raise RuntimeError("openai package not installed") from exc

    suffix = Path(filename).suffix or ".webm"
    tmp_path = _write_tmp(audio_bytes, suffix)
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
        _remove_tmp(tmp_path)


def _write_tmp(data: bytes, suffix: str) -> str:
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        return tmp.name


def _remove_tmp(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _mime_for(suffix: str) -> str:
    mapping = {
        ".webm": "audio/webm",
        ".ogg":  "audio/ogg",
        ".mp4":  "audio/mp4",
        ".m4a":  "audio/mp4",
        ".wav":  "audio/wav",
        ".mp3":  "audio/mpeg",
        ".flac": "audio/flac",
    }
    return mapping.get(suffix.lower(), "audio/webm")
