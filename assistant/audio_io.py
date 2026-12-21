"""麥克風錄音與喇叭播放。

錄音有兩種模式：
  1. 自動停止（預設）：按 Enter 開始講，偵測到連續靜音就自動送出。
  2. 手動停止：config 把 silence_stop_seconds 設成 0，改成按 Enter 結束。
"""
from __future__ import annotations

import io
import queue
import sys
import threading
import wave
from typing import Any

import numpy as np

sd: Any = None
sf: Any = None


def _backend() -> None:
    """延遲載入音訊後端，讓純文字模式不需要 portaudio。"""
    global sd, sf
    if sd is not None:
        return
    try:
        import sounddevice as _sd
        import soundfile as _sf
    except OSError as exc:  # PortAudio 沒裝好時給人看得懂的訊息
        raise SystemExit(
            f"無法載入音訊後端（{exc}）。\n"
            "macOS 請執行：brew install portaudio\n"
            "Ubuntu 請執行：sudo apt install libportaudio2\n"
            "不想用麥克風的話，可以跑：python run.py --text --mute"
        ) from exc
    sd, sf = _sd, _sf


class Recorder:
    def __init__(self, cfg: dict[str, Any]):
        _backend()
        self.sample_rate = int(cfg.get("sample_rate", 44100))
        self.channels = int(cfg.get("channels", 1))
        self.silence_stop = float(cfg.get("silence_stop_seconds", 1.5))
        self.threshold = float(cfg.get("silence_threshold", 0.01))
        self.max_seconds = float(cfg.get("max_record_seconds", 30))

    def record(self) -> bytes | None:
        """錄一段音，回傳 WAV bytes。沒錄到東西回傳 None。"""
        if self.silence_stop > 0:
            frames = self._record_until_silence()
        else:
            frames = self._record_until_enter()

        if not frames:
            return None

        audio = np.concatenate(frames, axis=0)
        # 太短（< 0.3 秒）或整段都很小聲，視為沒講話
        if len(audio) < self.sample_rate * 0.3:
            return None
        if float(np.abs(audio).max()) < self.threshold:
            return None

        return _to_wav_bytes(audio, self.sample_rate, self.channels)

    # ------------------------------------------------------------------
    def _record_until_silence(self) -> list[np.ndarray]:
        q: queue.Queue[np.ndarray] = queue.Queue()
        blocksize = int(self.sample_rate * 0.05)  # 50ms 一塊

        def callback(indata, _frames, _time, status):
            if status:
                print(f"[音訊警告] {status}", file=sys.stderr)
            q.put(indata.copy())

        frames: list[np.ndarray] = []
        silent_blocks = 0
        spoke = False
        needed_silent = int(self.silence_stop / 0.05)
        max_blocks = int(self.max_seconds / 0.05)

        with sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="float32",
            blocksize=blocksize,
            callback=callback,
        ):
            for _ in range(max_blocks):
                block = q.get()
                frames.append(block)
                level = float(np.abs(block).max())

                if level >= self.threshold:
                    spoke = True
                    silent_blocks = 0
                    _draw_meter(level)
                elif spoke:
                    silent_blocks += 1
                    if silent_blocks >= needed_silent:
                        break
                # 還沒開口講話前的靜音不計數，讓使用者有時間反應

        _clear_meter()
        return frames if spoke else []

    def _record_until_enter(self) -> list[np.ndarray]:
        frames: list[np.ndarray] = []
        stop = threading.Event()

        def callback(indata, _frames, _time, status):
            if status:
                print(f"[音訊警告] {status}", file=sys.stderr)
            frames.append(indata.copy())

        def wait_enter():
            input()
            stop.set()

        threading.Thread(target=wait_enter, daemon=True).start()
        print("  錄音中… 講完後按 Enter 送出")

        with sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="float32",
            callback=callback,
        ):
            stop.wait(timeout=self.max_seconds)

        return frames


def _to_wav_bytes(audio: np.ndarray, sample_rate: int, channels: int) -> bytes:
    pcm16 = np.clip(audio, -1.0, 1.0)
    pcm16 = (pcm16 * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def play(audio_bytes: bytes) -> None:
    """播放 TTS 回傳的音訊（wav / mp3 / flac 皆可，由 soundfile 判斷）。"""
    if not audio_bytes:
        return
    _backend()
    try:
        data, sample_rate = sf.read(io.BytesIO(audio_bytes), dtype="float32")
    except Exception as exc:  # noqa: BLE001
        print(f"[播放失敗] 無法解碼音訊：{exc}", file=sys.stderr)
        print("  提示：config.yaml 的 audio_format 建議設成 wav。", file=sys.stderr)
        return
    sd.play(data, sample_rate)
    sd.wait()


_METER_ON = False


def _draw_meter(level: float) -> None:
    global _METER_ON
    bars = min(int(level * 60), 24)
    sys.stdout.write("\r  🎤 " + "█" * bars + "·" * (24 - bars))
    sys.stdout.flush()
    _METER_ON = True


def _clear_meter() -> None:
    global _METER_ON
    if _METER_ON:
        sys.stdout.write("\r" + " " * 40 + "\r")
        sys.stdout.flush()
        _METER_ON = False


def list_devices() -> str:
    _backend()
    return str(sd.query_devices())
