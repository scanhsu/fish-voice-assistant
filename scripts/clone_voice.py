#!/usr/bin/env python3
"""聲音克隆小工具。

用法：
  # 用現有音檔克隆（建議 10~30 秒乾淨人聲，可給多個檔）
  python scripts/clone_voice.py clone "我的聲音" sample1.wav sample2.wav

  # 現場錄一段來克隆
  python scripts/clone_voice.py record "我的聲音"

  # 列出帳號裡所有聲音模型
  python scripts/clone_voice.py list

  # 試聽某個聲音
  python scripts/clone_voice.py test <reference_id> "這是測試，你好嗎"

克隆完會印出 reference_id，把它填到 config.yaml 的 fish_audio.reference_id 就會生效。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant import audio_io  # noqa: E402
from assistant.config import load_config  # noqa: E402
from assistant.fish import FishAudio, friendly_error  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1

    cfg = load_config()
    fish = FishAudio(cfg.fish_api_key, cfg.fish)
    action = sys.argv[1].lower()

    try:
        if action == "list":
            voices = fish.list_voices()
            if not voices:
                print("（沒有自建的聲音模型）")
            for vid, title in voices:
                print(f"{title}\n  reference_id: {vid}\n")
            return 0

        if action == "clone":
            if len(sys.argv) < 4:
                print("用法：clone <標題> <音檔1> [音檔2 ...]")
                return 1
            title = sys.argv[2]
            paths = [Path(p) for p in sys.argv[3:]]
            for p in paths:
                if not p.exists():
                    print(f"找不到檔案：{p}")
                    return 1
            voices = [p.read_bytes() for p in paths]
            print(f"上傳 {len(voices)} 個音檔，訓練中…")
            ref_id = fish.clone_voice(title, voices)
            _done(ref_id)
            return 0

        if action == "record":
            title = sys.argv[2] if len(sys.argv) > 2 else "我的聲音"
            print(
                "請用正常語速唸一段話（建議 15~30 秒，內容隨意，環境盡量安靜）。\n"
                "按 Enter 開始錄音。"
            )
            input()
            rec = audio_io.Recorder({**cfg.audio, "max_record_seconds": 60,
                                     "silence_stop_seconds": 2.5})
            wav = rec.record()
            if not wav:
                print("沒錄到聲音。")
                return 1
            out = Path("data") / "voice_sample.wav"
            out.parent.mkdir(exist_ok=True)
            out.write_bytes(wav)
            print(f"錄音存到 {out}（{len(wav) / 1024:.0f} KB），上傳訓練中…")
            ref_id = fish.clone_voice(title, [wav])
            _done(ref_id)
            return 0

        if action == "test":
            if len(sys.argv) < 3:
                print("用法：test <reference_id> [要唸的文字]")
                return 1
            fish.reference_id = sys.argv[2]
            text = sys.argv[3] if len(sys.argv) > 3 else "你好，這是聲音測試，一二三四五。"
            print(f"合成中：{text}")
            audio_io.play(fish.synthesize(text))
            return 0

        print(__doc__)
        return 1

    except Exception as exc:  # noqa: BLE001
        print(friendly_error(exc))
        return 1


def _done(ref_id: str) -> None:
    print("\n✅ 克隆完成")
    print(f"   reference_id: {ref_id}")
    print("\n把下面這行貼到 config.yaml 的 fish_audio 區塊：")
    print(f'   reference_id: "{ref_id}"')
    print(f"\n想先試聽：python scripts/clone_voice.py test {ref_id}")


if __name__ == "__main__":
    sys.exit(main())
