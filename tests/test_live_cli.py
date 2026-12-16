"""`freefall live` (terminal realtime voice): offline tests with the fake live backend."""
import array
import asyncio
import math
from io import BytesIO

import pytest
from PIL import Image

from freefall import cli
from freefall.config import Config
from freefall.live import fake as fake_mod
from freefall.live_cli import LatencyTracker, TerminalSession, run_live
from freefall.types import Frame

RATE = 24000
CH = RATE * 40 // 1000


def tone(n_chunks):
    a = array.array("h", (int(0.3 * 32767 * math.sin(2 * math.pi * 220 * i / RATE)) for i in range(CH * n_chunks)))
    return a.tobytes()


async def source(script):
    """Chunks of 40 ms at ~10x real time: speech, quiet, speech, quiet."""
    for kind, n in script:
        for _ in range(n):
            yield tone(1) if kind == "v" else b"\0" * (CH * 2)
            await asyncio.sleep(0.004)
    for _ in range(40):
        yield b"\0" * (CH * 2)
        await asyncio.sleep(0.004)


def jpeg():
    b = BytesIO()
    Image.new("RGB", (640, 400), "black").save(b, "JPEG")
    return b.getvalue()


class Cap:
    def __init__(self, s):
        s.ring.push(Frame(jpeg(), 640, 400, s.clock.now()))
        self.stopped = False

    def stop(self):
        self.stopped = True


def args(**kw):
    base = dict(live=False, yes_live=False, mic_device=None, wav=None, wav_tail=0.0, seconds=6.0, no_tap=True,
                live_provider="fake:fixture", capture_backend="auto")
    base.update(kw)
    return type("A", (), base)()


@pytest.fixture
def scripted(monkeypatch):
    # no pointer targets: the offline run needs no AX tree or grounder
    monkeypatch.setattr(fake_mod, "FIXTURE_SCRIPT", [[("act", {"lines": ['type "hello"', "press enter"]})]])


def run(a, **kw):
    out = []
    cfg = Config(provider="fake:scripted", decider="local", grounder="", live_provider="fake:fixture")
    rc = asyncio.run(run_live(a, cfg, say=out.append, capture_factory=Cap,
                              source=kw.pop("source", source([("v", 12), ("q", 20)])), mic_info=("테스트 마이크", True)))
    return rc, "\n".join(out)


def test_dry_run_session_prints_korean_status_and_latency(scripted):
    rc, text = run(args())
    assert rc == 0
    for part in ("실시간 음성 모드를 시작", "fake:fixture", "연습 모드", "테스트 마이크 (기본 입력)", "Esc", "Ctrl+C",
                 "들은 말", "실행하려는 명령: type", "would post", "⏱ 지연", "끝났습니다"):
        assert part in text, (part, text)


def test_live_mode_refuses_scripted_model_even_with_real_flag(scripted):
    rc, text = run(args(live=True))
    assert "denied" in text and "would post" not in text
    assert "실제 모드" in text and "실행함" not in text


def test_cmd_live_refuses_fake_in_live_mode_and_missing_key(capsys, monkeypatch):
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(["live", "--live", "--yes-live", "--live-provider", "fake:fixture"]) == 2
    assert "쓸 수 없습니다" in capsys.readouterr().out
    assert cli.main(["live", "--live-provider", "gemini-live:gemini-4-live"]) == 2
    assert "API 키가 없습니다" in capsys.readouterr().out


def test_latency_tracker_measures_from_last_voiced_chunk():
    t = LatencyTracker()
    for i in range(10):
        t.feed(1.0 + i * 0.04, True)  # speech 1.00-1.36
    assert t.on_action(1.9)["ms_after_speech_end"] == 540
    assert t.on_action(2.0) is None  # only the first action per utterance
    t.feed(5.0, True)  # a new utterance after a pause
    assert t.on_action(5.1)["mid_speech"] is True


def test_confirm_prompt_in_terminal_uses_yes_no():
    async def go(answer):
        s = TerminalSession(Config(), lambda m: None)
        s.confirm_input = lambda prompt: answer
        return await s.request("k", "confirm.request", 5, summary="press cmd+q")

    assert asyncio.run(go("y")) is True
    assert asyncio.run(go("")) is False
