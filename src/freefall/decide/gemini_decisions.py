"""Decisions (danger, step done, replan, target) answered by Gemini alone.

Talks only to generativelanguage.googleapis.com (config base_url "gemini"),
with the same `x-goog-api-key` header the Gemini planner uses, so one
GEMINI_API_KEY (or GOOGLE_API_KEY) is enough for the whole agent. One
non-streaming generateContent call per batch of questions, JSON mode on,
answers validated exactly like the other backends.

    --decider gemini                       gemini-3.1-flash-lite
    --decider gemini:gemini-3.1-flash-lite
"""
from __future__ import annotations

import json
from time import perf_counter

from ..providers._http import post_json
from ..providers.base import Message, ProviderError
from ..providers.gemini import build_payload, default_thinking
from .structured import _PROMPT, answers, parse_json_answers, request_payload, validate

DEFAULT_MODEL = "gemini-3.1-flash-lite"


class GeminiDecider:
    def __init__(self, model: str, api_key: str | None, base_url: str, timeout_s: float = 30.0):
        self.model = (model or DEFAULT_MODEL).removeprefix("models/")
        self.name = f"gemini:{self.model}"
        self._key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.thinking = default_thinking(self.model)

    def _body(self, questions, text, images, state, thinking):
        messages = [Message("system", _PROMPT), Message("user", json.dumps(request_payload(questions, text, state)))]
        body = build_payload(messages, images, max(800, 128 * len(questions)), thinking)
        body["generationConfig"]["temperature"] = 0
        body["generationConfig"]["responseMimeType"] = "application/json"
        return body

    async def decide(self, questions, *, text="", images=(), state=None):
        if not questions:
            return []
        validate(questions)
        if not self._key:
            raise ProviderError("no Gemini API key (set GEMINI_API_KEY)")
        start = perf_counter()
        url = f"{self.base_url}/models/{self.model}:generateContent"
        headers = {"x-goog-api-key": self._key, "content-type": "application/json"}
        try:
            data = await post_json(
                url, headers=headers, payload=self._body(questions, text, images, state, self.thinking),
                base_url=self.base_url, timeout=self.timeout_s,
            )
        except ProviderError as exc:
            # Some models reject a thinking setting with HTTP 400; drop it once and retry.
            if not (self.thinking and "HTTP 400" in str(exc)):
                raise
            self.thinking = None
            data = await post_json(
                url, headers=headers, payload=self._body(questions, text, images, state, None),
                base_url=self.base_url, timeout=self.timeout_s,
            )
        parts = [
            p.get("text", "")
            for cand in data.get("candidates", [])[:1]
            for p in cand.get("content", {}).get("parts", [])
            if not p.get("thought")
        ]
        if not any(parts):
            raise ProviderError("Gemini returned no decision text (blocked or empty reply)")
        return answers(questions, parse_json_answers("".join(parts)), self.name, start)


def create(model, config):
    return GeminiDecider(model, config.api_key("gemini"), config.base_url("gemini"))
