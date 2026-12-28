"""No device access, playback, network, or model download in the test suite."""

import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from arknights_tutor import speech
from tools import speech_model


class Player:
    def __init__(self):
        self.returncode = None
        self.stopped = threading.Event()

    def poll(self):
        return self.returncode

    def communicate(self, data, timeout):
        self.stopped.wait(timeout=2)
        return (b"", b"")

    def kill(self):
        self.returncode = -9
        self.stopped.set()


@pytest.fixture
def audio(monkeypatch):
    instance = speech.Speech()
    monkeypatch.setattr(speech, "_tts", lambda text, volume: (["dummy"], text.encode()))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: Player())
    yield instance
    instance.close()


def test_speech_interruption_and_reminder_priority(audio):
    assert audio.speak("第一句")
    first = audio._player
    assert not audio.speak("提醒", reminder=True)
    assert audio.speaking and not first.stopped.is_set()
    assert audio.speak("新问题")
    assert first.stopped.is_set()
    second = audio._player
    assert not audio.speak("静音", volume=0)
    assert second.stopped.is_set() and not audio.speaking
    audio.close()
    assert not audio.speak("过期")
    assert audio.output_error == ""


def test_preflight_does_not_probe_devices(audio, monkeypatch, tmp_path):
    monkeypatch.setenv("ARKNIGHTS_ASR_DIR", str(tmp_path))
    monkeypatch.setattr(speech.importlib.util, "find_spec", lambda name: True)
    monkeypatch.setattr(speech.importlib.metadata, "version", lambda name: "1.13.8")
    monkeypatch.setitem(
        sys.modules,
        "sounddevice",
        SimpleNamespace(query_devices=lambda **kw: pytest.fail()),
    )
    assert "模型" in audio.input_issue()
    with pytest.raises(RuntimeError, match="模型"):
        audio.start_recording()
    assert not audio.finish_recording()


@pytest.fixture
def microphone(monkeypatch, audio):
    class Stream:
        def __init__(self, *, samplerate, channels, dtype, callback):
            assert samplerate == 48000 and channels == 1 and dtype == "int16"
            self.samplerate = samplerate
            self.callback = callback
            self.closed = False

        def start(self):
            assert not audio.speaking

        def close(self):
            self.closed = True

    fake = SimpleNamespace(
        query_devices=lambda kind: {"default_samplerate": 48000},
        RawInputStream=Stream,
        CallbackStop=StopIteration,
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(audio, "input_issue", lambda: "")
    return fake


def test_push_to_talk(audio, microphone, monkeypatch):
    audio.speak("未讲完的回答")
    player = audio._player
    audio.start_recording()
    stream = audio._stream
    assert player.stopped.is_set()
    assert not audio.speak("不可播")
    with pytest.raises(RuntimeError, match="正在"):
        audio.start_recording()
    stream.callback(b"abcdefgh", 4, None, SimpleNamespace(input_overflow=False))

    def transcribe(data, rate, *, generation):
        assert stream.closed and not audio._buffer
        assert data == b"abcdefgh" and rate == 48000
        return "技能"

    monkeypatch.setattr(audio, "transcribe", transcribe)
    assert audio.finish_recording() == "技能"
    assert not audio.finish_recording()
    assert audio.speak("本次回答")


def test_buffer_bound_and_cancel(audio, microphone):
    audio.start_recording()
    stream = audio._stream
    limit = 48000 * 2 * speech.MAX_SECONDS
    with pytest.raises(StopIteration):
        stream.callback(
            bytes(limit + 2),
            limit // 2 + 1,
            None,
            SimpleNamespace(input_overflow=False),
        )
    assert len(audio._buffer) == limit
    audio.cancel_recording()
    assert stream.closed and not audio._buffer
    assert audio.finish_recording() == ""


def test_overflow_discarded(audio, microphone):
    audio.start_recording()
    audio._stream.callback(bytes(60), 30, None, SimpleNamespace(input_overflow=True))
    with pytest.raises(RuntimeError, match="丢帧"):
        audio.finish_recording()
    assert not audio._buffer


def test_permission_failure(audio, microphone, monkeypatch):
    def denied(self):
        raise PermissionError()

    monkeypatch.setattr(microphone.RawInputStream, "start", denied)
    with pytest.raises(RuntimeError, match="麦克风权限"):
        audio.start_recording()
    assert audio._stream is None
    assert audio.speak("仍可听答案")


def test_late_recognition_after_close(audio, monkeypatch):
    reader = Player()

    def late(data, timeout):
        audio.close()
        return ("旧内容".encode(), b"")

    reader.communicate = late
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: reader)
    assert audio.transcribe(bytes(6400), 16000) == ""
    assert reader.stopped.is_set()


def test_tts_stdin_and_volume(monkeypatch):
    text = "中文 [[volm 1]] $(Write-Output 1)"
    monkeypatch.setattr(sys, "platform", "darwin")
    args, payload = speech._tts(text, 15)
    assert "Tingting" in args and text not in args
    assert payload.startswith(b"[[volm 0.15]]") and payload.count(b"[[") == 1
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", "C:/Windows")
    args, payload = speech._tts(text, 120)
    assert text not in " ".join(args) and payload.decode() == text
    assert "Volume = 100" in args[-1] and "zh-CN" in args[-1]


def test_missing_or_corrupt_files(monkeypatch, tmp_path):
    monkeypatch.setattr(speech, "MODEL_FILES", {"tiny": (3, "a" * 64)})
    assert not speech.check_model(tmp_path, verify=False)
    (tmp_path / "tiny").write_bytes(b"bad")
    assert speech.check_model(tmp_path, verify=False)
    assert not speech.check_model(tmp_path)


def test_model_installer_keeps_previous_files(monkeypatch, tmp_path):
    monkeypatch.setenv("ARKNIGHTS_ASR_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["speech_model.py"])
    old = tmp_path / "model.int8.onnx"
    old.write_bytes(b"old")

    def download(url, destination, size, digest):
        if destination.name == "tokens.txt":
            raise ValueError("broken")
        destination.write_bytes(b"new")

    monkeypatch.setattr(speech_model, "download", download)
    with pytest.raises(ValueError, match="broken"):
        speech_model.main()
    assert old.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [old]


def test_transcription_cancellation_before_subprocess(audio, monkeypatch):
    stale = audio._generation
    audio.cancel_recording()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail())
    assert audio.transcribe(bytes(6400), 16000, generation=stale) == ""


def test_download_checks_digest_and_length(tmp_path):
    import hashlib

    data = b"test"
    fixture = tmp_path / "example"
    fixture.write_bytes(data)
    correct = hashlib.sha256(data).hexdigest()
    speech_model.download(fixture.as_uri(), tmp_path / "ok", 4, correct)
    assert (tmp_path / "ok").read_bytes() == data
    with pytest.raises(ValueError, match="SHA-256"):
        speech_model.download(fixture.as_uri(), tmp_path / "bad", 4, "0" * 64)
    with pytest.raises(ValueError, match="大小"):
        speech_model.download(fixture.as_uri(), tmp_path / "long", 3, correct)


def test_real_child_loads_runtime_and_discards_silence(monkeypatch, tmp_path):
    """Exercise native library loading even without a model or devices."""
    monkeypatch.setenv("ARKNIGHTS_ASR_DIR", str(tmp_path))
    engine = speech.Speech()
    try:
        assert engine.transcribe(bytes(16000), 16000) == ""
    finally:
        engine.close()
