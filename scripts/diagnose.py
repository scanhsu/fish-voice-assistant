#!/usr/bin/env python3
"""Gemini 請求診斷：逐項加上設定，找出是哪一項讓 API 回 400。

用法：
  python scripts/diagnose.py

400 INVALID_ARGUMENT 常常不附任何細節，與其猜，不如從最小的請求
開始、一項一項加回去，看哪一項開始失敗。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant.config import load_config  # noqa: E402


def main() -> int:
    cfg = load_config()
    if cfg.brain_provider != "gemini":
        print(f"brain.provider 目前是「{cfg.brain_provider}」，這支腳本只診斷 gemini。")
        return 1

    from google import genai
    from google.genai import types

    from assistant.brain import DEFAULT_MODELS, _to_gemini_decl
    from assistant.tools import TOOL_SCHEMAS

    model = (cfg.brain.get("model") or "").strip() or DEFAULT_MODELS["gemini"]
    client = genai.Client(api_key=cfg.brain_api_key)
    tools = [
        types.Tool(function_declarations=[_to_gemini_decl(t) for t in TOOL_SCHEMAS])
    ]

    print(f"模型：{model}\n")

    cases: list[tuple[str, dict[str, Any]]] = [
        ("最小請求（只有文字）", {}),
        ("+ system_instruction", {"system_instruction": "你是個簡短回答的助理。"}),
        ("+ max_output_tokens", {"max_output_tokens": 400}),
        (
            "+ thinking_config(thinking_budget=0)",
            {"thinking_config": types.ThinkingConfig(thinking_budget=0)},
        ),
        (
            "+ thinking_config(thinking_level='low')",
            {"thinking_config": types.ThinkingConfig(thinking_level="low")},
        ),
        ("+ tools（7 個工具）", {"tools": tools}),
        (
            "+ automatic_function_calling(disable=True)",
            {
                "tools": tools,
                "automatic_function_calling": types.AutomaticFunctionCallingConfig(
                    disable=True
                ),
            },
        ),
    ]

    accumulated: dict[str, Any] = {}
    results: list[tuple[str, bool, str]] = []

    for label, extra in cases:
        # thinking 的兩種寫法是互斥的替代方案，不要累加
        if "thinking_config" in extra:
            trial = {**accumulated, **extra}
        else:
            accumulated.update(extra)
            trial = dict(accumulated)

        ok, note = _try(client, model, types, trial)
        results.append((label, ok, note))
        mark = "✅" if ok else "❌"
        print(f"{mark} {label}")
        if not ok:
            print(f"      {note}")
            # thinking 失敗不要中斷，後面還要測另一種寫法
            if "thinking_config" not in extra:
                print("\n↑ 問題出在這一項。")
                break
        elif "thinking_config" in extra:
            # 這種寫法可用，把它納入後續測試
            accumulated.update(extra)

    print("\n" + "=" * 50)
    bad = [label for label, ok, _ in results if not ok]
    if not bad:
        print("全部通過 — 請求設定沒問題，問題可能在別處。")
    else:
        print("失敗的項目：")
        for label in bad:
            print(f"  - {label}")
        print("\n把這份輸出整個貼回對話，我依此修正程式。")
    return 0


def _try(client: Any, model: str, types: Any, cfg_kwargs: dict[str, Any]) -> tuple[bool, str]:
    try:
        resp = client.models.generate_content(
            model=model,
            contents=[types.Content(role="user", parts=[types.Part(text="說「好」")])],
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        text = (resp.text or "").strip()
        return True, f"回覆：{text[:40]!r}" if text else "回覆為空（但請求被接受）"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {str(exc)[:220]}"


if __name__ == "__main__":
    sys.exit(main())
