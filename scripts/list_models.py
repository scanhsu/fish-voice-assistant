#!/usr/bin/env python3
"""列出你的金鑰實際可以用哪些 Gemini 模型。

用法：
  python scripts/list_models.py

模型會隨時間汰換（舊型號會停止開放給新使用者），
與其猜型號名稱，不如直接問 API。
把印出來的名稱填進 config.yaml 的 brain.model 即可。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant.config import load_config  # noqa: E402


def main() -> int:
    cfg = load_config()
    if cfg.brain_provider != "gemini":
        print(
            f"目前 config.yaml 的 brain.provider 是「{cfg.brain_provider}」。\n"
            "這個腳本只列 Gemini 的模型，請先改成 gemini 再執行。"
        )
        return 1

    from google import genai

    client = genai.Client(api_key=cfg.brain_api_key)

    try:
        models = list(client.models.list())
    except Exception as exc:  # noqa: BLE001
        from assistant.brain import friendly_brain_error

        print(friendly_brain_error(exc, "gemini"))
        return 1

    usable = [
        m
        for m in models
        if "generateContent" in (m.supported_actions or [])
    ]
    if not usable:
        print("這把金鑰沒有任何可用於對話的模型。")
        return 1

    print(f"可用於對話的模型（共 {len(usable)} 個）：\n")
    for m in sorted(usable, key=lambda x: x.name or ""):
        short = (m.name or "").removeprefix("models/")
        out_limit = m.output_token_limit or "?"
        print(f"  {short}")
        print(f"      {m.display_name or ''}  (輸出上限 {out_limit} tokens)")

    print("\n把上面其中一個名稱填進 config.yaml：")
    print('    brain:\n      model: "你選的名稱"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
