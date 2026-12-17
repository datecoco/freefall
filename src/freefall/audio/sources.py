"""Audio sources yielding mono PCM16 chunks: WAV files (real-time paced or
fast) and the live microphone (optional `voice` extra)."""
from __future__ import annotations

import array
import asyncio
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator

from .vad import rms_dbfs

CHUNK_MS = 30


def read_wav(path: str | Path) -> tuple[bytes, int]:
    """Return (mono PCM16LE bytes, sample_rate)."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit PCM WAV is supported")
        rate = w.getframerate()
        ch = w.getnchannels()
        data = w.readframes(w.getnframes())
    if ch == 1:
        return data, rate
    samples = array.array("h")
    samples.frombytes(data)
    mono = array.array("h", (sum(samples[i : i + ch]) // ch for i in range(0, len(samples), ch)))
    return mono.tobytes(), rate


def write_wav(path: str | Path, pcm: bytes, rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


def resample(pcm: bytes, src: int, dst: int) -> bytes:
    """Linear resampling of mono PCM16, good enough for speech."""
    if src == dst:
        return pcm
    s = array.array("h")
    s.frombytes(pcm)
    n = int(len(s) * dst / src)
    out = array.array("h", [0] * n)
    for i in range(n):
        pos = i * src / dst
        j = int(pos)
        frac = pos - j
        a = s[j] if j < len(s) else 0
        b = s[j + 1] if j + 1 < len(s) else a
        out[i] = int(a + (b - a) * frac)
    return out.tobytes()


async def wav_chunks(path: str | Path, realtime: bool = True, chunk_ms: int = CHUNK_MS) -> AsyncIterator[tuple[bytes, int]]:
    pcm, rate = read_wav(path)
    step = rate * chunk_ms // 1000 * 2
    for i in range(0, len(pcm), step):
        if realtime:
            await asyncio.sleep(chunk_ms / 1000)
        yield pcm[i : i + step], rate


def input_devices(devices) -> list[tuple[int, str]]:
    """(index, name) of every device that can record, from sd.query_devices()."""
    return [(i, str(d["name"])) for i, d in enumerate(devices) if d.get("max_input_channels", 0) > 0]


def resolve_mic_device(spec: str | None, devices, default_index: int | None = None) -> tuple[int | None, str, bool]:
    """Pick the input device. spec: None/'' (system default), an index, or part of a
    name (case-insensitive). Returns (index or None for default, name, is_default)."""
    inputs = input_devices(devices)
    names = dict(inputs)
    spec = (spec or "").strip()
    if not spec:
        if default_index is not None and default_index in names:
            return None, names[default_index], True
        return None, "(알 수 없음)", True
    if spec.isdigit():
        idx = int(spec)
        if idx not in names:
            raise ValueError(f"입력 장치 번호 {idx} 이(가) 없습니다. 사용 가능: {_fmt_devices(inputs)}")
        return idx, names[idx], idx == default_index
    hits = [(i, n) for i, n in inputs if spec.lower() in n.lower()]
    if not hits:
        raise ValueError(f"'{spec}' 이(가) 들어간 입력 장치가 없습니다. 사용 가능: {_fmt_devices(inputs)}")
    i, n = hits[0]
    return i, n, i == default_index


def _fmt_devices(inputs: list[tuple[int, str]]) -> str:
    return ", ".join(f"{i}: {n}" for i, n in inputs) or "(없음)"


def format_device_list(devices, default_index: int | None = None) -> str:
    lines = [f"  {i}: {n}" + (" (기본 입력)" if i == default_index else "") for i, n in input_devices(devices)]
    return "\n".join(lines) or "  (입력 장치가 없습니다)"


def default_input_index(sd) -> int | None:
    try:
        idx = int(sd.default.device[0])
        return idx if idx >= 0 else None
    except Exception:
        return None


@dataclass
class SilenceWatch:
    """Warns once if the first `window_s` seconds of input never rise above `floor_db`."""

    window_s: float = 4.0
    floor_db: float = -65.0
    _t: float = 0.0
    _peak: float = -120.0
    done: bool = False

    def feed(self, pcm: bytes, rate: int) -> bool:
        """True exactly once, when the window ends and input was nearly silent."""
        if self.done:
            return False
        self._peak = max(self._peak, rms_dbfs(pcm))
        self._t += len(pcm) / 2 / rate
        if self._peak >= self.floor_db:
            self.done = True
            return False
        if self._t >= self.window_s:
            self.done = True
            return True
        return False


def silence_warning(name: str, devices, default_index: int | None = None, mic_hint: str = "MacBook Air") -> str:
    return (f"⚠ 마이크에서 소리가 거의 들어오지 않습니다. 입력 장치: {name}. "
            f"시스템 설정 > 사운드 > 입력 에서 '{mic_hint} 마이크'를 고르거나 "
            f"FREEFALL_MIC_DEVICE='{mic_hint}' 로 실행해 보세요.\n"
            f"사용 가능한 입력 장치:\n{format_device_list(devices, default_index)}")


def open_mic_info(spec: str | None = None):
    """Return (devices, device_index_or_None, name, is_default, default_index). Needs sounddevice."""
    try:
        import sounddevice as sd
    except ImportError as exc:  # pragma: no cover - optional
        raise RuntimeError("live mic needs the voice extra: pip install 'freefall[voice]'") from exc
    devices = list(sd.query_devices())
    dflt = default_input_index(sd)
    idx, name, is_default = resolve_mic_device(spec, devices, dflt)
    return devices, idx, name, is_default, dflt


async def mic_chunks(rate: int = 16000, chunk_ms: int = CHUNK_MS, device: int | None = None) -> AsyncIterator[tuple[bytes, int]]:
    """Live microphone via sounddevice (pip install 'freefall[voice]').
    `device` is a sounddevice input index; None = system default."""
    try:
        import sounddevice as sd
    except ImportError as exc:  # pragma: no cover - optional
        raise RuntimeError("live mic needs the voice extra: pip install 'freefall[voice]'") from exc
    loop = asyncio.get_running_loop()
    q: asyncio.Queue[bytes] = asyncio.Queue()

    def cb(indata, frames, t, status):  # pragma: no cover - needs hardware
        loop.call_soon_threadsafe(q.put_nowait, bytes(indata))

    blocksize = rate * chunk_ms // 1000
    with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16", blocksize=blocksize, device=device, callback=cb):
        while True:
            yield await q.get(), rate
