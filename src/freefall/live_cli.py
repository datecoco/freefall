"""`freefall live`: a realtime voice session in the terminal, no menu-bar app.

It runs the brain's own Session + LiveAgent in-process (a "local" session, like
the MCP server), so the safety gate, dry-run and the Esc-twice kill switch are
the same code the app uses:

    mic (sounddevice) or --wav ──> Session.media (kind 2, PCM16 24 kHz) ──> LiveAgent ──> Gemini Live
    screen (Capturer, Python) ───> Session.ring ─────────────────────────────┘     │ tool calls
    Session.live_act -> SafetyGate -> Executor (dry-run: simulated / --live: Quartz)

Output is Korean, for a beginner at the terminal. Nothing is injected unless
--live is given and confirmed. API keys are never printed.
"""
from __future__ import annotations

import array
import asyncio
import math
import os
import re
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .audio.sources import (SilenceWatch, mic_chunks, open_mic_info, read_wav, resample, silence_warning)
from .commands import MUTATING
from .live.agent import voiced
from .server.session import Session

HEADER = struct.Struct(">BdI")
RATE = 24000  # the live path takes PCM16 mono 24 kHz
CHUNK_MS = 40
STOP_HELP = "멈추는 법: Esc 를 1초 안에 두 번 누르거나, Ctrl+C"


# --------------------------------------------------------------- latency
@dataclass
class LatencyTracker:
    """Speech end -> first acting command, from the audio we feed.

    An utterance is a run of voiced chunks with gaps shorter than `gap_s`.
    The first mutating command after it starts is measured against the last
    voiced chunk heard so far; if that was under `live_s` ago the user was
    still talking (the model acted mid-sentence)."""

    gap_s: float = 0.8
    live_s: float = 0.3
    start: float | None = None
    last_voice: float | None = None
    acted: bool = True
    results: list[dict] = field(default_factory=list)

    def feed(self, t: float, is_voiced: bool) -> None:
        if not is_voiced:
            return
        if self.last_voice is None or t - self.last_voice > self.gap_s:
            self.start, self.acted = t, False
        self.last_voice = t

    def on_action(self, t: float) -> dict | None:
        if self.acted or self.last_voice is None:
            return None
        self.acted = True
        r = {
            "speech_start": self.start,
            "speech_end": self.last_voice,
            "action_t": t,
            "ms_after_speech_end": round((t - self.last_voice) * 1000),
            "mid_speech": t - self.last_voice < self.live_s,
        }
        self.results.append(r)
        return r


# --------------------------------------------------------------- session
class TerminalSession(Session):
    """A local Session that talks to the terminal instead of an app."""

    def __init__(self, cfg, say):
        super().__init__(cfg)
        self.say = say
        self.dry = True
        self.tracker = LatencyTracker()
        self.pending_user = ""
        self.user_flush = None
        self.heard = 0
        self.acts = 0
        self.confirm_input = None  # tests replace this: (prompt) -> str

    # events the app would draw become lines of text
    async def emit(self, kind, **d):
        if kind == "live.transcript":
            if d.get("role") == "user":
                self.pending_user = d.get("text", "")
                self._schedule_user_flush(immediate=bool(d.get("final")))
            elif d.get("final"):
                self.flush_user()
                self.say(f"🤖 모델 답: {d.get('text', '').strip()}")
        elif kind == "say":
            self.flush_user()
            self.say(f"💬 모델이 화면에 보여 주는 말: {d.get('text', '')}")
        elif kind == "live.state" and d.get("error"):
            self.say(f"⚠ 실시간 연결 문제: {d['error']}")
        elif kind == "error":
            self.say(f"⚠ 오류: {d.get('message') or d.get('code')}")
        elif kind == "computer.safety.finished" and d.get("outcome") not in (None, "allow"):
            reason = f" ({d['reason']})" if d.get("reason") else ""
            self.say(f"🛡 안전 검사: {d['outcome']}{reason}")

    async def emit_media(self, kind, payload):
        pass  # the agent's own voice is not played: no audio output settings are touched

    def _schedule_user_flush(self, immediate=False):
        if self.user_flush is not None:
            self.user_flush.cancel()
            self.user_flush = None
        if immediate:
            self.flush_user()
        else:
            self.user_flush = asyncio.get_running_loop().call_later(0.9, self.flush_user)

    def flush_user(self):
        if self.user_flush is not None:
            self.user_flush.cancel()
            self.user_flush = None
        text, self.pending_user = self.pending_user.strip(), ""
        if text:
            self.heard += 1
            self.say(f"👂 들은 말: {text}")

    async def live_act(self, lines):
        self.flush_user()
        for line in lines:
            self.say(f"▶ 실행하려는 명령: {line}" + ("  [연습 모드: 실제로 보내지 않음]" if self.dry else ""))
        out = await super().live_act(lines)
        now = self.clock.now()
        for line, status in zip(lines, out):
            bad = any(w in status for w in ("denied", "error", "skipped", "busy"))
            if self.dry and not bad:
                self.say(f"   would post: {status}")
            else:
                self.say(f"   {'실패' if bad else '실행함'}: {status}")
            verb = line.split(None, 1)[0].lower() if line.strip() else ""
            if verb in MUTATING and not bad:
                self.acts += 1
                if (m := self.tracker.on_action(now)) is not None:
                    when = ("말하는 도중에 실행" if m["mid_speech"]
                            else f"말이 끝난 뒤 {m['ms_after_speech_end']} ms 만에 첫 동작")
                    self.say(f"⏱ 지연: {when}")
        return out

    async def request(self, key, kind, timeout, **data):
        if kind != "confirm.request":
            return await super().request(key, kind, timeout, **data)
        self.flush_user()
        prompt = f"\n[확인] {data.get('summary', '')} 을(를) 실행할까요? [y/N] "
        ask = self.confirm_input or input
        try:
            answer = await asyncio.wait_for(asyncio.to_thread(ask, prompt), timeout=timeout)
        except Exception:
            return False
        return answer.strip().lower() in {"y", "yes", "예", "네", "ㅇ"}


# ----------------------------------------------------------------- audio
async def wav_source(path, tail_s: float):
    """The WAV (resampled to 24 kHz) in 40 ms chunks at real-time pace, then
    silence for `tail_s` so the model can answer."""
    pcm, rate = read_wav(path)
    pcm = resample(pcm, rate, RATE)
    step = RATE * CHUNK_MS // 1000 * 2
    chunks = [pcm[i : i + step] for i in range(0, len(pcm), step)]
    chunks += [b"\0" * step] * int(tail_s * 1000 / CHUNK_MS)
    t0 = time.monotonic()
    for i, c in enumerate(chunks):
        yield c.ljust(step, b"\0")
        delay = t0 + (i + 1) * CHUNK_MS / 1000 - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)


async def mic_source(idx):
    """Microphone at 24 kHz; if the device refuses that, its own rate, resampled."""
    gen = mic_chunks(rate=RATE, chunk_ms=CHUNK_MS, device=idx)
    try:
        first = await gen.__anext__()
    except Exception:
        import sounddevice as sd

        native = int(sd.query_devices(idx, "input")["default_samplerate"])
        async for pcm, rate in mic_chunks(rate=native, chunk_ms=CHUNK_MS, device=idx):
            yield resample(pcm, rate, RATE)
        return
    yield first[0]
    async for pcm, _ in gen:
        yield pcm


# ------------------------------------------------- permission, log, meter
SCREEN_HELP = (
    "터미널 앱에 '화면 기록' 권한이 없어서 화면을 볼 수 없습니다. 마이크 문제가 아닙니다.",
    "해결 순서:",
    "  1) 시스템 설정 > 개인정보 보호 및 보안 > 화면 및 시스템 오디오 녹음 을 엽니다.",
    "  2) 목록에서 '터미널' 을 켭니다. (다른 터미널 앱을 쓰면 그 앱을 켭니다)",
    "  3) 터미널을 완전히 종료(Cmd+Q)한 뒤 다시 열고, 한 번 더 실행합니다.",
)


def screen_access() -> bool | None:
    """CGPreflightScreenCaptureAccess: True/False, or None if it can't be asked (not macOS)."""
    try:
        import Quartz

        return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        return None


def level_db(pcm: bytes) -> float:
    """RMS of PCM16LE in dBFS (-96 for silence)."""
    a = array.array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    if not a:
        return -96.0
    rms = math.sqrt(sum(x * x for x in a) / len(a))
    return max(-96.0, 20 * math.log10(rms / 32768)) if rms > 0 else -96.0


def level_bar(db: float) -> str:
    """-60..-10 dBFS onto eight block heights."""
    blocks = "▁▂▃▄▅▆▇█"
    return blocks[max(0, min(7, int((db + 60) / 50 * 7.999)))]


class Console:
    """Prints lines, plus one in-place meter line that never gets mixed into them."""

    def __init__(self):
        self.tty = sys.stdout.isatty()
        self.dirty = False

    def say(self, msg):
        if self.dirty:
            print("\r\033[K", end="")
            self.dirty = False
        print(msg, flush=True)

    def meter(self, text):
        if self.tty:
            print("\r\033[K" + text, end="", flush=True)
            self.dirty = True
        else:
            print(text, flush=True)


class SessionLog:
    """~/.freefall/logs/live-YYYYmmdd-HHMMSS.log (dir 700, file 600): the text lines only.
    Never frames or audio; API key values are scrubbed from every line."""

    def __init__(self, directory=None):
        self.path = None
        self.f = None
        try:
            d = Path(directory) if directory else Path.home() / ".freefall" / "logs"
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(d, 0o700)
            self.path = d / time.strftime("live-%Y%m%d-%H%M%S.log")
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            os.chmod(self.path, 0o600)
            self.f = os.fdopen(fd, "a", encoding="utf-8")
        except OSError:
            self.path = self.f = None

    def write(self, line: str) -> None:
        if self.f is None:
            return
        for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
            v = os.environ.get(k)
            if v and len(v) >= 8:
                line = line.replace(v, "[키 숨김]")
        line = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[키 숨김]", line)
        try:
            self.f.write(time.strftime("%H:%M:%S ") + line.replace("\r", "") + "\n")
            self.f.flush()
        except OSError:
            pass

    def close(self):
        if self.f is not None:
            try:
                self.f.close()
            except OSError:
                pass
            self.f = None


# ------------------------------------------------------------------- run
def describe_args(args) -> str:
    return "실제 모드 ⚠ 진짜로 클릭/입력합니다" if args.live else "연습 모드 (아무것도 클릭/입력하지 않습니다)"


async def run_live(args, cfg, *, say=None, meter=None, log_dir=None, **kw) -> int:
    """Run one session with a text log of what was shown (see SessionLog)."""
    console = Console()
    if say is None:
        say, default_meter = console.say, console.meter
    else:
        default_meter = lambda text: None  # noqa: E731  (tests/embedding: no in-place line)
    meter = meter or default_meter
    log = SessionLog(log_dir)

    def tee(msg):
        for part in str(msg).split("\n"):
            log.write(part)
        say(msg)

    try:
        rc = await _run_live(args, cfg, tee, meter, log, **kw)
    finally:
        if log.path is not None:
            say(f"기록: {log.path}")
        log.close()
    return rc


async def _run_live(args, cfg, say, meter, log, *, capture_factory=None, source=None, mic_info=None,
                    preflight=None) -> int:
    """Run one session. Returns a process exit code.

    capture_factory(session) -> object with .stop(), pushes frames into session.ring (tests);
    source: async iterator of 24 kHz PCM16 chunks (tests); mic_info: (name, is_default) for it."""
    from .act.quartz import DryRunBackend
    from .providers._http import aclose_all
    from .safety import KillSwitch

    live = bool(args.live)
    s = TerminalSession(cfg, say)
    s.dry = not live
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    capturer = monitor = feeder = None

    try:
        # ---- mode
        if live:
            s.modes, s.consent, s.mode = {"dry-run", "drive"}, True, "drive"
            s.killswitch = KillSwitch()
            if capture_factory is None:  # the test seam keeps real input out of tests
                from .act.quartz import QuartzBackend

                s.exec_backend = QuartzBackend()
            else:
                s.exec_backend = DryRunBackend()

        # ---- audio source (resolved first: a bad --mic-device should fail fast)
        mic_name = devices = dflt = watch = None
        if source is None:
            if args.wav:
                if not Path(args.wav).is_file():
                    say(f"WAV 파일을 찾을 수 없습니다: {args.wav}")
                    return 2
                source = wav_source(args.wav, args.wav_tail)
                mic_label = f"WAV 파일 {args.wav} (실시간 속도로 재생)"
            else:
                spec = args.mic_device or os.environ.get("FREEFALL_MIC_DEVICE")
                try:
                    devices, idx, name, is_default, dflt = open_mic_info(spec)
                except (ValueError, RuntimeError) as exc:
                    say(f"마이크를 열 수 없습니다: {exc}")
                    return 2
                mic_name = name
                source = mic_source(idx)
                mic_label = f"{name}" + (" (기본 입력)" if is_default else "")
                watch = SilenceWatch()
        else:
            mic_label = (mic_info[0] + (" (기본 입력)" if mic_info[1] else "")) if mic_info else "테스트 입력"

        # ---- screen (ask the OS first: a denied permission only shows up as silence later)
        check = preflight or (screen_access if capture_factory is None else (lambda: True))
        if check() is False:
            for line in SCREEN_HELP:
                say(line)
            return 2
        if capture_factory is not None:
            capturer = capture_factory(s)
        else:
            try:
                from .capture.backends import make_backend
                from .capture.capturer import Capturer
                from .capture.displays import pick_display

                capturer = Capturer(
                    make_backend(args.capture_backend, cfg.excluded_apps()), pick_display(cfg.display),
                    s.clock, s.ring, fps=cfg.fps, max_edge=cfg.max_edge, jpeg_quality=cfg.jpeg_quality,
                ).start()
            except Exception as exc:
                say(f"화면을 캡처할 수 없습니다: {exc}")
                for line in SCREEN_HELP:
                    say(line)
                return 2
        if not await s.ring.wait_first(8):
            say("화면 프레임을 받지 못했습니다.")
            err = getattr(capturer, "last_error", None)
            stats = getattr(capturer, "stats", None)
            say(f"   캡처 오류: {err or '(오류 메시지 없음)'}")
            if stats:
                say(f"   캡처 통계: {stats}")
            for line in SCREEN_HELP:
                say(line)
            return 2

        # ---- kill switch (Esc twice)
        if s.killswitch is None:
            s.killswitch = KillSwitch()
        if not args.no_tap:
            from .act.interrupt import UserInputMonitor

            monitor = UserInputMonitor(
                s.killswitch, on_kill=lambda: loop.call_soon_threadsafe(stop.set)
            ).start()
            if monitor.error:
                say(f"경고: {monitor.error}. Esc 두 번 정지가 꺼져 있습니다.")
                if live:
                    say("Esc 두 번 정지를 쓸 수 없어 실제 모드를 시작하지 않습니다. "
                        "(터미널에 '입력 모니터링' 권한을 주세요)")
                    return 2
        elif live and capture_factory is None:
            say("--no-tap 으로는 실제 모드를 시작하지 않습니다.")
            return 2

        # ---- connect
        provider = args.live_provider or cfg.live_provider
        try:
            await s.live_start(provider)
        except Exception as exc:
            say(f"실시간 연결에 실패했습니다 ({type(exc).__name__}). 키/인터넷 연결을 확인해 주세요.")
            return 1
        if s.live is None:
            say("실시간 세션이 시작되지 않았습니다.")
            return 1

        say("🎙 실시간 음성 모드를 시작합니다")
        say(f"   모델: {s.live.backend.name}")
        say(f"   모드: {describe_args(args)}")
        say(f"   마이크: {mic_label}")
        say(f"   기록 파일: {log.path}" if log.path else "   (기록 파일을 만들지 못했습니다)")
        say(f"   {STOP_HELP}" + (f"  (자동 종료: {args.seconds:g}초 뒤)" if args.seconds else ""))
        say("   말씀해 보세요. 말이 끝나면 바로 반응합니다.")

        # ---- feed audio
        seq = 0
        last_heard = -1e9
        lvl = {"peak": -96.0, "t": time.monotonic(), "log_t": time.monotonic(), "log_peak": -96.0, "bars": ""}

        def track_level(pcm):
            db = level_db(pcm)
            lvl["peak"], lvl["log_peak"] = max(lvl["peak"], db), max(lvl["log_peak"], db)
            t = time.monotonic()
            if t - lvl["t"] >= 1.0:
                lvl["bars"] = (lvl["bars"] + level_bar(lvl["peak"]))[-12:]
                meter(f"🎤 마이크 소리: {lvl['bars']} {lvl['peak']:.0f} dBFS")
                lvl["t"], lvl["peak"] = t, -96.0
            if t - lvl["log_t"] >= 5.0:
                log.write(f"마이크 레벨(5초 최대): {lvl['log_peak']:.0f} dBFS")
                lvl["log_t"], lvl["log_peak"] = t, -96.0

        async def feed():
            nonlocal seq, last_heard
            async for pcm in source:
                if len(pcm) % 2:
                    pcm = pcm[:-1]
                now = s.clock.now()
                track_level(pcm)
                v = voiced(pcm)
                s.tracker.feed(now, v)
                if v and time.monotonic() - last_heard >= 3.0:
                    say("🎙 소리를 들었어요, 알아듣는 중...")
                if v:
                    last_heard = time.monotonic()
                if watch is not None and watch.feed(pcm, RATE):
                    say(silence_warning(mic_name or "?", devices, dflt))
                seq += 1
                s.media(HEADER.pack(2, now, seq) + pcm)
                await asyncio.sleep(0)
            await asyncio.sleep(1.0)  # let in-flight tool calls finish
            stop.set()

        feeder = asyncio.create_task(feed())
        timeout = args.seconds if args.seconds else None
        try:
            await asyncio.wait_for(stop.wait(), timeout)
        except TimeoutError:
            say(f"정해 둔 {args.seconds:g}초가 지나 종료합니다.")
        if s.killswitch.stopped:
            say(f"🛑 정지: {s.killswitch.reason}")
    except asyncio.CancelledError:
        say("\n중단합니다 (Ctrl+C).")
        raise
    finally:
        if feeder is not None:
            feeder.cancel()
            await asyncio.gather(feeder, return_exceptions=True)
        s.flush_user()
        if monitor:
            monitor.stop()
        summary = s.live.summary() if s.live is not None else None
        try:
            await s.close()
        except Exception:
            pass
        if capturer is not None:
            try:
                capturer.stop()
            except Exception:
                pass
        await aclose_all()
    if summary:
        say("")
        say(f"끝났습니다. 들은 말 {s.heard}번, 실행한 동작 {s.acts}개, 화면 {summary['frames_sent']}장 전송"
            f", 예상 비용 ${summary['cost_usd']:.4f}")
        for e in summary["errors"]:
            say(f"   오류 기록: {e}")
        lat = s.tracker.results
        if lat:
            vals = [r["ms_after_speech_end"] for r in lat if not r["mid_speech"]]
            say("⏱ 말 끝 → 첫 동작: " + ", ".join(f"{r['ms_after_speech_end']} ms" + (" (말하는 중)" if r["mid_speech"] else "")
                                               for r in lat)
                + (f"  (가장 짧은 값 {min(vals)} ms)" if vals else ""))
    return 0
