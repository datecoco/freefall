"""Pluggable speech-to-text. Specs:

  openai:<model>      OpenAI /v1/audio/transcriptions (e.g. gpt-4o-mini-transcribe)
  groq:<model>        any OpenAI-compatible transcription endpoint via base_urls
  gemini:<model>      Gemini generateContent with inline audio (GEMINI_API_KEY only)
  fake:<text>         returns fixed text (tests)
"""
from __future__ import annotations

import io
import time
import wave
from typing import Protocol

import httpx

from ..config import Config, split_spec
from ..providers._http import client


class STT(Protocol):
    name: str

    async def transcribe(self, pcm: bytes, rate: int) -> str: ...


def pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


class OpenAITranscription:
    def __init__(self, model: str, api_key: str | None, base_url: str, vendor: str = "openai"):
        self.model = model
        self.name = f"{vendor}:{model}"
        self._key = api_key
        self.base_url = base_url
        self.last_ms = 0.0

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        if not self._key:
            raise RuntimeError(f"no API key for STT {self.name}")
        t0 = time.perf_counter()
        resp = await client(self.base_url).post(
            f"{self.base_url}/audio/transcriptions",
            headers={"authorization": f"Bearer {self._key}"},
            data={"model": self.model, "response_format": "json"},
            files={"file": ("audio.wav", pcm_to_wav(pcm, rate), "audio/wav")},
            timeout=httpx.Timeout(30.0),
        )
        self.last_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code >= 400:
            raise RuntimeError(f"STT HTTP {resp.status_code}: {resp.text[:200]}")
        return (resp.json().get("text") or "").strip()


class GeminiTranscription:
    """Speech to text with the Gemini key alone (generativelanguage.googleapis.com)."""

    def __init__(self, model: str, api_key: str | None, base_url: str):
        self.model = (model or "gemini-3.1-flash-lite").removeprefix("models/")
        self.name = f"gemini:{self.model}"
        self._key = api_key
        self.base_url = base_url.rstrip("/")
        self.last_ms = 0.0

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        import base64

        from ..providers._http import post_json

        if not self._key:
            raise RuntimeError(f"no API key for STT {self.name}")
        t0 = time.perf_counter()
        body = {
            "contents": [{"role": "user", "parts": [
                {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(pcm_to_wav(pcm, rate)).decode()}},
                {"text": "Transcribe this audio verbatim. Reply with only the transcript, no commentary."},
            ]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 400},
        }
        data = await post_json(
            f"{self.base_url}/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self._key, "content-type": "application/json"},
            payload=body, base_url=self.base_url, timeout=30.0,
        )
        self.last_ms = (time.perf_counter() - t0) * 1000
        parts = [p.get("text", "") for c in data.get("candidates", [])[:1]
                 for p in c.get("content", {}).get("parts", []) if not p.get("thought")]
        return "".join(parts).strip()


class FakeSTT:
    def __init__(self, text: str = ""):
        self.text = text
        self.name = "fake"
        self.calls = 0

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        self.calls += 1
        # Partial transcripts grow with audio length, like a real recognizer.
        words = self.text.split()
        secs = len(pcm) / 2 / rate
        n = max(1, min(len(words), int(secs * 3)))
        return " ".join(words[:n])


def make_stt(spec: str, config: Config) -> STT:
    vendor, model = split_spec(spec)
    if vendor == "fake":
        return FakeSTT(model)
    if vendor in {"openai", "groq", "openai-compatible"}:
        return OpenAITranscription(model, config.api_key(vendor), config.base_url(vendor), vendor)
    if vendor in {"gemini", "google"}:
        return GeminiTranscription(model, config.api_key("gemini"), config.base_url("gemini"))
    raise ValueError(f"unknown STT {spec!r}")
