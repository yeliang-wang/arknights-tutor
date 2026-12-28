"""Push-to-talk Mandarin input and interruptible, local system speech."""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import os
import subprocess
import sys
import threading
from contextlib import suppress
from pathlib import Path

MODEL_NAME = "sherpa-onnx-paraformer-zh-small-2024-03-09"
MODEL_FILES = {
    "model.int8.onnx": (
        81828675,
        "3ef6c19369b912f7caf3cef8e545c5ccd1a33d9d7ec792a46668dc41c4b229ec",
    ),
    "tokens.txt": (
        75352,
        "4b2d964e18b9cf139b473003b6698fb2ed9a2a5ec55b93daa677b28f578897aa",
    ),
}
MAX_SECONDS = 30
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def model_dir() -> Path:
    root = (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2]
    )
    return Path(
        os.environ.get("ARKNIGHTS_ASR_DIR", root / ".models" / MODEL_NAME)
    ).resolve()


def check_model(folder: Path, *, verify: bool = True) -> bool:
    try:
        for name, (size, expected) in MODEL_FILES.items():
            file = folder / name
            if not file.is_file() or file.stat().st_size != size:
                return False
            if verify:
                with file.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                        return False
    except OSError:
        return False
    return True


def _decode(pcm: bytes, rate: int, folder: Path) -> str:
    """Run only in the recognizer child. Never write the recording to disk."""
    import numpy as np
    import sherpa_onnx

    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    if samples.size < rate // 5 or np.max(np.abs(samples)) < 0.002:
        return ""
    if not check_model(folder):
        raise ValueError("语音模型校验失败")
    recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=str(folder / "model.int8.onnx"),
        tokens=str(folder / "tokens.txt"),
        num_threads=2,
        provider="cpu",
    )
    stream = recognizer.create_stream()
    stream.accept_waveform(rate, samples)
    recognizer.decode_stream(stream)
    return stream.result.text.strip()


# Only constants and a clamped integer go into the script. Text goes over stdin.
_WINDOWS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  $cn = $voice.GetInstalledVoices() | Where-Object {
    $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'zh-CN'
  } | Select-Object -First 1
  if (-not $cn) { exit 2 }
  $voice.SelectVoice($cn.VoiceInfo.Name)
  $voice.Volume = __VOLUME__
  $voice.SetOutputToDefaultAudioDevice()
  $reader = [System.IO.StreamReader]::new([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)
  $voice.Speak($reader.ReadToEnd())
} finally { $voice.Dispose() }
"""


def _tts(text: str, volume: int) -> tuple[list[str], bytes]:
    volume = max(0, min(100, int(volume)))
    if sys.platform == "darwin":
        # Only allow the volume command we add, never inline commands in a lesson.
        plain = text.replace("[", "（").replace("]", "）")
        return [
            "/usr/bin/say",
            "-v",
            "Tingting",
        ], f"[[volm {volume / 100:.2f}]]{plain}".encode()
    if sys.platform == "win32":
        exe = (
            Path(os.environ["SystemRoot"])
            / r"System32\WindowsPowerShell\v1.0\powershell.exe"
        )
        script = _WINDOWS_SCRIPT.replace("__VOLUME__", str(volume))
        return [
            str(exe),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ], text.encode()
    raise OSError("未支持本机语音组件")


class Speech:
    """One recording, one recognition job, and at most one playing answer."""

    def __init__(self):
        self._lock = threading.RLock()
        self._closed = False
        self._generation = 0
        self._stream = None
        self._buffer = bytearray()
        self._overflow = False
        self._reader = None
        self._player = None
        self.output_error = ""

    def input_issue(self) -> str:
        """Cheap preflight. Never probe or start a microphone here."""
        if self._closed:
            return "语音已关闭"
        for lib in ("sounddevice", "numpy", "sherpa_onnx"):
            if importlib.util.find_spec(lib) is None:
                return f"缺少 {lib}，请先使用文字输入"
        try:
            if importlib.metadata.version(
                "sherpa-onnx-core"
            ) != importlib.metadata.version("sherpa-onnx"):
                return "语音组件版本不一致，请重新同步依赖或使用文字输入"
        except importlib.metadata.PackageNotFoundError:
            return "缺少语音运行库，请重新同步依赖或使用文字输入"
        if not check_model(model_dir(), verify=False):
            return "缺少本地语音模型，请运行 tools/speech_model.py 或使用文字输入"
        return ""

    @property
    def speaking(self) -> bool:
        with self._lock:
            return self._player is not None and self._player.poll() is None

    def start_recording(self) -> None:
        """Call only on push-to-talk press. On release call finish_recording."""
        with self._lock:
            self.stop()
            if self._stream is not None or self._reader is not None:
                raise RuntimeError("正在录音或转写，请稍候")
            if error := self.input_issue():
                raise RuntimeError(error)
            self._generation += 1
            self._buffer = bytearray()
            self._overflow = False
            try:
                import sounddevice as sd

                rate = round(sd.query_devices(kind="input")["default_samplerate"])
                limit = rate * 2 * MAX_SECONDS

                def capture(data, frames, time_info, status):
                    if status.input_overflow:
                        self._overflow = True
                    self._buffer.extend(data[: limit - len(self._buffer)])
                    if len(self._buffer) >= limit:
                        raise sd.CallbackStop

                self._stream = sd.RawInputStream(
                    samplerate=rate, channels=1, dtype="int16", callback=capture
                )
                self._stream.start()
            except Exception as exc:
                self.cancel_recording()
                raise RuntimeError(
                    "无法录音，请检查麦克风权限和默认输入设备，或改用文字"
                ) from exc

    def finish_recording(self) -> str:
        """Close input before recognition. Invoke on a worker thread."""
        with self._lock:
            if self._stream is None:
                return ""
            generation = self._generation
            rate = round(self._stream.samplerate)
            try:
                self._stream.close()
                pcm = bytes(self._buffer)
            finally:
                self._stream = None
                self._buffer.clear()
            if self._overflow:
                raise RuntimeError("录音有丢帧，请重试或用文字输入")
        return self.transcribe(pcm, rate, generation=generation)

    def transcribe(
        self, pcm: bytes, rate: int, *, generation: int | None = None
    ) -> str:
        """Transcribe mono signed 16-bit little-endian PCM via a private pipe."""
        if not pcm:
            return ""
        if (
            not 8000 <= rate <= 192000
            or len(pcm) % 2
            or len(pcm) > 2 * rate * MAX_SECONDS
        ):
            raise ValueError("录音格式或时长超出范围")
        with self._lock:
            if self._closed or self._stream is not None or self._reader is not None:
                return ""
            if generation is not None and generation != self._generation:
                return ""
            if getattr(sys, "frozen", False):
                raise RuntimeError("此打包方式尚未接入离线语音进程")
            args = [
                sys.executable,
                "-I",
                str(Path(__file__).resolve()),
                str(rate),
                str(model_dir()),
            ]
            try:
                self._reader = reader = subprocess.Popen(
                    args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    creationflags=_NO_WINDOW,
                )
            except OSError as exc:
                raise RuntimeError("无法启动离线语音进程，请使用文字输入") from exc
        try:
            output, _ = reader.communicate(pcm, timeout=30)
        except subprocess.TimeoutExpired as exc:
            reader.kill()
            reader.communicate()
            raise RuntimeError("本地转写超时，请重试或用文字输入") from exc
        finally:
            with self._lock:
                cancelled = self._reader is not reader
                if not cancelled:
                    self._reader = None
        if cancelled:
            return ""
        if reader.returncode:
            raise RuntimeError("本地转写失败，请校验语音模型或使用文字输入")
        return output.decode("utf-8").strip()

    def cancel_recording(self):
        """Discard samples and cancel any in-flight recognition."""
        with self._lock:
            self._generation += 1
            if self._stream is not None:
                with suppress(Exception):
                    self._stream.close()
                self._stream = None
            self._buffer.clear()
            if self._reader is not None:
                with suppress(OSError):
                    self._reader.kill()
                self._reader = None

    def speak(self, text: str, volume: int = 70, *, reminder: bool = False) -> bool:
        """Submit one utterance. Never queue or resume an interrupted sentence."""
        with self._lock:
            if self._closed or self._stream is not None or self._reader is not None:
                return False
            if reminder and self.speaking:
                return False
            self.stop()
            if volume <= 0 or not text.strip():
                return False
            self.output_error = ""
            try:
                command, message = _tts(text.strip(), volume)
                self._player = player = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=_NO_WINDOW,
                )
            except OSError:
                self.output_error = "无法启动中文朗读，请查看文字"
                return False
            threading.Thread(
                target=self._play, args=(player, message), daemon=True
            ).start()
            return True

    def _play(self, player, message):
        try:
            player.communicate(message, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            with suppress(OSError):
                player.kill()
                player.wait()
        finally:
            with self._lock:
                if self._player is player:
                    self._player = None
                    if player.returncode:
                        self.output_error = (
                            "朗读失败，请检查本地简体中文语音包及输出设备"
                        )

    def stop(self):
        """Interrupt playback without touching system volume or microphone."""
        with self._lock:
            player, self._player = self._player, None
            if player is not None:
                with suppress(OSError):
                    player.kill()

    def close(self):
        with self._lock:
            self._closed = True
            self.stop()
            self.cancel_recording()


if __name__ == "__main__":
    result = _decode(sys.stdin.buffer.read(), int(sys.argv[1]), Path(sys.argv[2]))
    sys.stdout.buffer.write(result.encode())
