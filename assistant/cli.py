"""主迴圈：聽 → 想 → 說。"""
from __future__ import annotations

import argparse
import sys
import time

from . import audio_io
from .brain import friendly_brain_error, make_brain
from .config import load_config
from .fish import FishAudio, friendly_error, warn
from .memory import Memory
from .tools import ToolBox

BANNER = """
╭──────────────────────────────────────────╮
│  🐟  個人語音助理                         │
│      Fish Audio (耳朵+嘴巴) + Claude (腦) │
╰──────────────────────────────────────────╯
"""

HELP = """
指令：
  Enter      開始說話
  /text 文字  用打字的代替說話（測試用，省 ASR 費用）
  /voices    列出你的 Fish Audio 聲音模型
  /devices   列出音訊裝置
  /facts     看助理記住了什麼
  /clear     清掉對話歷史（長期記憶保留）
  /mute      切換「只顯示文字、不發聲」
  /help      這份說明
  /quit      離開
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Fish Audio 個人語音助理")
    parser.add_argument("--text", action="store_true", help="純文字模式，不用麥克風")
    parser.add_argument("--mute", action="store_true", help="不播放語音，只顯示文字")
    parser.add_argument("--devices", action="store_true", help="列出音訊裝置後離開")
    args = parser.parse_args()

    if args.devices:
        print(audio_io.list_devices())
        return 0

    cfg = load_config()
    fish = FishAudio(cfg.fish_api_key, cfg.fish)
    memory = Memory(history_turns=int(cfg.brain.get("history_turns", 12)))
    muted = args.mute
    text_mode = args.text
    # 純文字模式不碰麥克風，所以不需要 portaudio
    recorder = None if text_mode else audio_io.Recorder(cfg.audio)

    def speak(text: str) -> None:
        """唸出來。失敗就退回純文字，不讓助理整個掛掉。"""
        if muted or not text:
            return
        try:
            audio = fish.synthesize(text)
        except Exception as exc:  # noqa: BLE001
            warn(friendly_error(exc) + "（這次只顯示文字）")
            return
        audio_io.play(audio)

    def notify(text: str) -> None:
        print(f"\n⏰ {text}")
        speak(text)

    toolbox = ToolBox(memory, cfg.tools, notify=notify)
    brain = make_brain(
        cfg.brain_provider,
        cfg.brain_api_key,
        cfg.brain,
        cfg.persona,
        memory,
        toolbox,
    )

    print(BANNER)
    print(f"  聲音：{cfg.fish.get('reference_id') or 'Fish Audio 預設'}")
    print(f"  大腦：{cfg.brain_provider} / {brain.model}")
    print(f"  記憶：{len(memory.facts)} 件長期事實、{len(memory.history)} 則歷史訊息")
    if text_mode:
        print("  模式：純文字（不使用麥克風）")
    if muted:
        print("  模式：靜音（不發聲）")
    print(HELP)

    try:
        while True:
            try:
                raw = input("你 ▸ ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            # ---------------- 指令 ----------------
            if raw.startswith("/"):
                cmd, _, rest = raw.partition(" ")
                cmd = cmd.lower()
                if cmd in ("/quit", "/exit", "/q"):
                    break
                if cmd == "/help":
                    print(HELP)
                    continue
                if cmd == "/devices":
                    print(audio_io.list_devices())
                    continue
                if cmd == "/voices":
                    try:
                        voices = fish.list_voices()
                    except Exception as exc:  # noqa: BLE001
                        warn(friendly_error(exc))
                        continue
                    if not voices:
                        print("  （你的帳號目前沒有自建的聲音模型）")
                    for vid, title in voices:
                        print(f"  {title}\n    reference_id: {vid}")
                    continue
                if cmd == "/facts":
                    print("  " + memory.recall())
                    continue
                if cmd == "/clear":
                    memory.clear_history()
                    print("  對話歷史已清空。")
                    continue
                if cmd == "/mute":
                    muted = not muted
                    print(f"  靜音：{'開' if muted else '關'}")
                    continue
                if cmd == "/text":
                    user_text = rest.strip()
                    if not user_text:
                        print("  用法：/text 你想說的話")
                        continue
                else:
                    print(f"  不認識的指令 {cmd}，輸入 /help 看說明。")
                    continue

            # ---------------- 取得使用者輸入 ----------------
            elif text_mode:
                user_text = raw
                if not user_text:
                    continue
            else:
                if raw:
                    # 直接打字也接受
                    user_text = raw
                else:
                    print("  🎤 請開始說話…（停頓一下會自動送出）")
                    wav = recorder.record()
                    if wav is None:
                        print("  （沒聽到聲音，再試一次）")
                        continue
                    t0 = time.time()
                    try:
                        user_text = fish.transcribe(wav)
                    except Exception as exc:  # noqa: BLE001
                        warn(friendly_error(exc))
                        continue
                    if not user_text:
                        print("  （聽不清楚，再說一次）")
                        continue
                    print(f"  你說：「{user_text}」  ({time.time() - t0:.1f}s)")

            # ---------------- 想 + 說 ----------------
            try:
                reply = brain.ask(user_text)
            except Exception as exc:  # noqa: BLE001
                warn(friendly_brain_error(exc, cfg.brain_provider))
                continue

            print(f"{cfg.assistant_name} ▸ {reply}\n")
            speak(reply)
            memory.save_history()

    finally:
        toolbox.cancel_all_timers()
        memory.save_history()
        print("掰掰 👋")

    return 0


if __name__ == "__main__":
    sys.exit(main())
