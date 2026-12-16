import array
import asyncio

import pytest

from freefall.audio import FakeSTT, VoicePipeline
from freefall.audio.sources import (SilenceWatch, format_device_list, input_devices, resolve_mic_device,
                                    silence_warning)

RATE = 16000
DEVS = [
    {"name": "WH-CH720N", "max_input_channels": 1},
    {"name": "MacBook Air 마이크", "max_input_channels": 1},
    {"name": "MacBook Air 스피커", "max_input_channels": 0},
]


def chunk(amp, ms=30):
    n = RATE * ms // 1000
    return array.array("h", [amp if i % 2 else -amp for i in range(n)]).tobytes()


def test_input_devices_skip_outputs():
    assert input_devices(DEVS) == [(0, "WH-CH720N"), (1, "MacBook Air 마이크")]


def test_resolve_default_by_index_and_by_name():
    assert resolve_mic_device(None, DEVS, 0) == (None, "WH-CH720N", True)
    assert resolve_mic_device("1", DEVS, 0) == (1, "MacBook Air 마이크", False)
    assert resolve_mic_device("macbook air", DEVS, 0) == (1, "MacBook Air 마이크", False)
    assert resolve_mic_device("wh-ch", DEVS, 0)[2] is True


def test_resolve_errors_list_devices():
    with pytest.raises(ValueError, match="WH-CH720N"):
        resolve_mic_device("nope", DEVS, 0)
    with pytest.raises(ValueError):
        resolve_mic_device("2", DEVS, 0)  # output-only device


def test_device_list_marks_default():
    assert "0: WH-CH720N (기본 입력)" in format_device_list(DEVS, 0)


def test_silence_watch_warns_once_after_window():
    w = SilenceWatch()
    hits = [w.feed(chunk(4), RATE) for _ in range(200)]  # ~ -82 dBFS, 6 s
    assert hits.count(True) == 1
    assert hits.index(True) >= int(4.0 / 0.03) - 1


def test_silence_watch_quiet_if_sound_arrives():
    w = SilenceWatch()
    hits = [w.feed(chunk(150 if i == 20 else 3), RATE) for i in range(200)]  # ~ -47 dBFS blip
    assert not any(hits)


def test_silence_warning_text():
    msg = silence_warning("WH-CH720N", DEVS, 0)
    assert "WH-CH720N" in msg and "FREEFALL_MIC_DEVICE" in msg and "MacBook Air 마이크" in msg


def test_pipeline_calls_on_speech_start():
    calls = []
    pipe = VoicePipeline(FakeSTT("hi"), None, on_speech_start=lambda: calls.append(1))

    async def src():
        for _ in range(10):
            yield chunk(300), RATE
        for _ in range(40):
            yield chunk(0), RATE

    asyncio.run(pipe.run(src()))
    assert calls == [1]
