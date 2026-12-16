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


# ---------------------------------------------------- permission, log, meter
import os
import stat

from freefall import live_cli


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def run_logged(a, tmp_path, **kw):
    out, meters = [], []
    cfg = Config(provider="fake:scripted", decider="local", grounder="", live_provider="fake:fixture")
    kw.setdefault("capture_factory", Cap)
    rc = asyncio.run(run_live(a, cfg, say=out.append, meter=meters.append, log_dir=tmp_path / "logs",
                              source=source([("v", 12), ("q", 20)]), mic_info=("테스트 마이크", True), **kw))
    return rc, "\n".join(out), meters


def test_screen_permission_denied_is_explained_before_starting(tmp_path):
    rc, text, _ = run_logged(args(), tmp_path, preflight=lambda: False)
    assert rc == 2
    assert "'화면 기록' 권한이 없어서" in text and "마이크 문제가 아닙니다" in text
    assert "Cmd+Q" in text and "화면 및 시스템 오디오 녹음" in text
    assert "실시간 음성 모드를 시작" not in text


def test_no_frames_shows_capturer_error_and_stats(tmp_path, monkeypatch):
    class Dead:
        last_error = "not authorized"
        stats = {"grabs": 0, "errors": 7}

        def __init__(self, s):
            pass

        def stop(self):
            pass

    async def no_wait(self, t):
        return False

    monkeypatch.setattr(type(Session_ring()), "wait_first", no_wait)
    rc, text, _ = run_logged(args(), tmp_path, capture_factory=Dead)
    assert rc == 2
    assert "not authorized" in text and "'errors': 7" in text and "마이크 문제가 아닙니다" in text


def Session_ring():
    from freefall.capture.ring import FrameRing
    return FrameRing()


def test_session_log_permissions_content_and_no_secrets(tmp_path, monkeypatch, scripted):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRETKEY12345678")
    rc, text, meters = run_logged(args(), tmp_path)
    assert rc == 0
    logs = list((tmp_path / "logs").glob("live-*.log"))
    assert len(logs) == 1
    assert stat.S_IMODE(os.stat(tmp_path / "logs").st_mode) == 0o700
    assert stat.S_IMODE(os.stat(logs[0]).st_mode) == 0o600
    body = logs[0].read_text()
    assert "들은 말" in body and "실행하려는 명령" in body and "테스트 마이크" in body
    assert "SECRETKEY" not in body
    assert f"기록: {logs[0]}" in text.splitlines()[-1]


def test_log_scrubs_key_values(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRETKEY12345678")
    log = live_cli.SessionLog(tmp_path / "l")
    log.write("오류 SECRETKEY12345678 와 AIzaSyA1234567890123456789012345")
    log.close()
    assert "SECRET" not in log.path.read_text() and "AIza" not in log.path.read_text()


def test_mic_meter_helpers():
    assert live_cli.level_db(b"\0" * 100) == -96.0
    assert -15 < live_cli.level_db(tone(1)) < -12
    assert live_cli.level_bar(-70) == "▁" and live_cli.level_bar(-5) == "█"


def test_meter_emitted_about_once_per_second(tmp_path, monkeypatch):
    seq = iter(x * 0.5 for x in range(10000))
    monkeypatch.setattr(live_cli.time, "monotonic", lambda: next(seq))
    rc, _, meters = run_logged(args(), tmp_path)
    assert meters and all(m.startswith("🎤 마이크 소리:") and "dBFS" in m for m in meters)
