"""Run on GEMINI_API_KEY alone: planner, decider (danger + completion) and STT. No real network."""
import asyncio
import base64
import json

import httpx
import pytest

from freefall.audio.stt import GeminiTranscription, make_stt
from freefall.cli import _config_from_args, build_parser, doctor_notes, gemini_report, serve_notes
from freefall.commands import parse_line
from freefall.config import Config, load_config
from freefall.decide import get_decider
from freefall.decide.base import risk, step_done
from freefall.decide.gemini_decisions import GeminiDecider
from freefall.providers import _http
from freefall.safety import SafetyGate

BASE = "https://generativelanguage.googleapis.com/v1beta"
KEYS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
        "OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "FREEFALL_PROVIDER", "FREEFALL_DECIDER", "FREEFALL_STT")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    yield
    _http._clients.clear()


def mock_gemini(monkeypatch, reply, seen):
    """Route the pooled Gemini client through a fake transport (nothing leaves the process)."""
    def handler(request: httpx.Request):
        seen.append(request)
        if callable(reply):
            return reply(request)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(reply)}]}}]})

    _http._clients[BASE] = httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_only_a_gemini_key_makes_gemini_the_default(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    cfg = load_config()
    assert cfg.provider.startswith("gemini:") and cfg.decider.startswith("gemini:") and cfg.stt.startswith("gemini:")
    assert len(cfg.gemini_defaults) == 3 and any("Gemini-only" in n for n in doctor_notes(cfg))
    assert any("Gemini-only" in n for n in serve_notes(cfg))
    assert cfg.dry_run is True


def test_google_api_key_works_too(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "g-key")
    assert load_config().decider.startswith("gemini:")


def test_other_keys_and_explicit_choices_win(monkeypatch):
    assert load_config().provider == Config().provider and load_config().gemini_defaults == []  # no key at all
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("OPENAI_API_KEY", "o")
    cfg = load_config()
    assert cfg.decider == "openai:gpt-6-luna" and cfg.stt.startswith("openai:")  # an OpenAI key keeps its defaults
    assert cfg.provider.startswith("gemini:")  # but no OpenRouter key: planner on Gemini
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setenv("FREEFALL_DECIDER", "local")
    assert load_config().decider == "local"


def test_cli_flag_beats_the_fallback_and_key_env_is_seen(monkeypatch):
    monkeypatch.setenv("MY_GEM", "g")
    args = build_parser().parse_args(["run", "--text", "x", "--key-env", "gemini=MY_GEM", "--provider", "ollama:llava"])
    cfg = _config_from_args(args)
    assert cfg.provider == "ollama:llava" and cfg.decider.startswith("gemini:")


def test_doctor_report_is_clear(monkeypatch):
    assert "no Gemini key" in gemini_report(Config())[0]
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    rows = "\n".join(gemini_report(load_config()))
    assert "only model key" in rows and "decider (danger + completion)" in rows and "MISSING" not in rows


def test_decider_registry_resolves_gemini(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    d = get_decider("gemini:gemini-3.1-flash-lite", Config())
    assert isinstance(d, GeminiDecider) and d.name == "gemini:gemini-3.1-flash-lite"
    assert get_decider("gemini", Config()).model == "gemini-3.1-flash-lite"


def test_decider_calls_only_google_with_the_key_header(monkeypatch):
    seen = []
    mock_gemini(monkeypatch, {"answers": [{"name": "risk", "type": "score", "score": 4}]}, seen)
    d = GeminiDecider("gemini-3.1-flash-lite", "secret-key", BASE)
    answers = asyncio.run(d.decide([risk(5)], text="Proposed action: click 1 1"))
    assert answers[0].score == 4 and answers[0].backend == "gemini:gemini-3.1-flash-lite"
    (req,) = seen
    assert req.url.host == "generativelanguage.googleapis.com"
    assert req.url.path.endswith("/models/gemini-3.1-flash-lite:generateContent")
    assert req.headers["x-goog-api-key"] == "secret-key" and "authorization" not in req.headers
    assert "secret-key" not in str(req.url)
    body = json.loads(req.content)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "Proposed action" in json.dumps(body["contents"])


def test_decider_sends_screenshots_and_parses_fenced_json(monkeypatch):
    from freefall.types import Frame

    seen = []
    fenced = "```json\n" + json.dumps({"answers": [{"name": "step_done", "type": "predicate", "probability": 0.9}]}) + "\n```"
    mock_gemini(monkeypatch, lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": fenced}]}}]}), seen)
    frame = Frame(jpeg=b"\xff\xd8fake", seq=1, t=0.0, width=1, height=1)
    ans = asyncio.run(GeminiDecider("gemini-3.1-flash-lite", "k", BASE).decide([step_done()], text="x", images=[frame]))
    assert ans[0].probability == 0.9
    parts = json.loads(seen[0].content)["contents"][0]["parts"]
    assert any("inline_data" in p and base64.b64decode(p["inline_data"]["data"]).startswith(b"\xff\xd8") for p in parts)


def test_decider_errors_are_clean_and_never_leak_the_key(monkeypatch):
    seen = []
    mock_gemini(monkeypatch, lambda r: httpx.Response(403, json={"error": {"message": "API key not valid"}}), seen)
    with pytest.raises(Exception) as e:
        asyncio.run(GeminiDecider("gemini-3.1-flash-lite", "secret-key", BASE).decide([risk()], text="x"))
    assert "secret-key" not in str(e.value) and "403" in str(e.value)
    with pytest.raises(Exception, match="no Gemini API key"):
        asyncio.run(GeminiDecider("m", None, BASE).decide([risk()]))
    mock_gemini(monkeypatch, {"answers": []}, [])
    with pytest.raises(ValueError):  # incomplete answers are rejected, like every backend
        asyncio.run(GeminiDecider("m", "k", BASE).decide([risk()]))


def test_400_on_thinking_config_retries_without_it(monkeypatch):
    calls = []

    def reply(req):
        calls.append(json.loads(req.content)["generationConfig"])
        if "thinkingConfig" in calls[-1]:
            return httpx.Response(400, json={"error": {"message": "thinking not supported"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": json.dumps({"answers": [{"name": "risk", "type": "score", "score": 0}]})}]}}]})

    mock_gemini(monkeypatch, reply, [])
    d = GeminiDecider("gemini-3.1-flash-lite", "k", BASE)
    assert asyncio.run(d.decide([risk()]))[0].score == 0
    assert "thinkingConfig" in calls[0] and "thinkingConfig" not in calls[1] and d.thinking is None


def test_danger_judgment_end_to_end_with_gemini_only(monkeypatch):
    """The safety gate asks Gemini; a high score needs confirmation, a low one passes."""
    for score, action in ((4, "confirm"), (0, "allow")):
        mock_gemini(monkeypatch, {"answers": [{"name": "risk", "type": "score", "score": score}]}, [])
        gate = SafetyGate(GeminiDecider("gemini-3.1-flash-lite", "k", BASE), threshold=0.6, levels=5)
        v = asyncio.run(gate.check(parse_line("click 10 10")))
        assert v.action == action and v.backend == "gemini:gemini-3.1-flash-lite"


def test_decider_failure_falls_back_to_local_not_to_another_vendor(monkeypatch):
    seen = []
    mock_gemini(monkeypatch, lambda r: httpx.Response(500, text="boom"), seen)
    gate = SafetyGate(GeminiDecider("gemini-3.1-flash-lite", "k", BASE), levels=5)
    v = asyncio.run(gate.check(parse_line('type "send the payment now"')))
    assert v.backend.startswith("local") and {r.url.host for r in seen} == {"generativelanguage.googleapis.com"}


def test_gemini_stt(monkeypatch):
    seen = []
    mock_gemini(monkeypatch, lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": " hello world "}]}}]}), seen)
    stt = make_stt("gemini:gemini-3.1-flash-lite", Config(key_envs={"gemini": ["GEMINI_API_KEY"]}))
    assert isinstance(stt, GeminiTranscription)
    stt._key = "k"
    assert asyncio.run(stt.transcribe(b"\0\0" * 1600, 16000)) == "hello world"
    assert seen[0].url.host == "generativelanguage.googleapis.com" and seen[0].headers["x-goog-api-key"] == "k"
