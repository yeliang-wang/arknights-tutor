"""Silent local round trip. Never use the microphone or default playback device."""

import os
import subprocess
import sys
import time
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from battle_coach.speech import Speech, _tts


def synthesize(target: Path):
    command, data = _tts("请问这两个技能有什么区别？", 70)
    env = os.environ.copy()
    if sys.platform == "darwin":
        command += [
            "--file-format=WAVE",
            "--data-format=LEI16@16000",
            "-o",
            str(target),
        ]
    elif sys.platform == "win32":
        env["SPEECH_PROBE_FILE"] = str(target)
        if command[-1].count("$voice.SetOutputToDefaultAudioDevice()") != 1:
            raise RuntimeError("不能确认无声输出，已取消验证")
        command[-1] = command[-1].replace(
            "$voice.SetOutputToDefaultAudioDevice()",
            "$voice.SetOutputToWaveFile($env:SPEECH_PROBE_FILE)",
        )
    else:
        raise RuntimeError("当前系统未支持无声合成")
    subprocess.run(command, input=data, env=env, check=True, timeout=20)


def main():
    speech = Speech()
    if issue := speech.input_issue():
        raise SystemExit(issue)
    with TemporaryDirectory() as temp:
        file = Path(temp) / "sample.wav"
        synthesize(file)
        with wave.open(str(file)) as audio:
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
                raise SystemExit("合成结果不是单声道 16 位 PCM")
            rate = audio.getframerate()
            pcm = audio.readframes(audio.getnframes())
    start = time.monotonic()
    result = speech.transcribe(pcm, rate)
    elapsed = time.monotonic() - start
    speech.close()
    print(
        f"合成音频 {len(pcm) / (2 * rate):.2f} 秒，转写耗时 {elapsed:.2f} 秒，结果「{result}」"
    )
    if not all(word in result for word in ("技能", "区别")):
        raise SystemExit("未同时识别出“技能”和“区别”，请核对结果")


if __name__ == "__main__":
    main()
