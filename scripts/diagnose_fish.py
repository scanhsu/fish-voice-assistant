#!/usr/bin/env python3
"""Fish Audio 診斷：讀出被 SDK 吞掉的真正錯誤訊息。

用法：
  python scripts/diagnose_fish.py

TTS 是串流回應，SDK 取錯誤訊息時讀不到串流的 body，只能退回通用的
"Forbidden" 之類的字眼，真正的原因（方案不足、餘額不夠、模型沒權限）
都在 body 裡。這支腳本用非串流的方式重送同樣的請求，把 body 印出來，
並逐一測試各個 TTS 模型，找出哪些你的帳號可以用。
"""
from __future__ import annotations

import sys
from pathlib import Path

import httpx
import ormsgpack

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant.config import load_config  # noqa: E402

BASE = "https://api.fish.audio"
BACKENDS = ["s1", "s1-mini", "speech-1.6", "speech-1.5", "s2-pro", "agent-x0"]


def main() -> int:
    cfg = load_config()
    headers = {"Authorization": f"Bearer {cfg.fish_api_key}"}
    ref_id = (cfg.fish.get("reference_id") or "").strip()

    print(f"金鑰尾碼：…{cfg.fish_api_key[-4:]}（只顯示末四碼）")
    print(f"reference_id：{ref_id or '（未設定，用預設聲音）'}\n")

    findings: list[str] = []
    with httpx.Client(base_url=BASE, headers=headers, timeout=60) as client:
        _check_auth(client, findings)
        _check_credit(client, findings)
        _check_backends(client, ref_id, findings)
        _check_asr(client, findings)

    print("\n" + "=" * 56)
    _conclude(findings)
    return 0


def _conclude(findings: list[str]) -> None:
    """把觀察到的結果直接講成結論，不要只丟一堆原始輸出。"""
    if "auth_ok" not in findings:
        print("結論：金鑰無法通過驗證。請確認 .env 的 FISH_API_KEY 正確無誤。")
        return

    if "scope" in findings:
        print(
            "結論：金鑰有效，但權限範圍（scope）不含語音合成／語音辨識。\n"
            "\n"
            "處理方式：到 fish.audio 的 API Keys 頁面，重新建立一把金鑰，\n"
            "建立時把語音合成（TTS）與語音辨識（ASR）的權限一併勾選，\n"
            "再把新金鑰填回 .env 的 FISH_API_KEY。\n"
            "\n"
            "（這不是餘額或方案的問題 —— 同一把金鑰讀模型清單是正常的。）"
        )
        return

    if "tts_ok" in findings:
        print(
            "結論：Fish Audio 一切正常。\n"
            "\n"
            "上面標 ✅ 的 TTS 模型都可以用，填進 config.yaml 的 tts_model 即可\n"
            "（預設的 s1 品質最好；s1-mini 比較便宜快）。\n"
            "標 ➖ 的 billing 權限助理用不到，可以忽略。"
        )
        return

    print("結論：TTS 全數失敗，但不是 scope 問題。把上面的輸出貼回對話。")


ID_KEYS = (
    "_id",
    "id",
    "user_id",
    "team_id",
    "account_id",
    "nickname",
    "email",
)


def _redact(text: str) -> str:
    """把回應裡的身分資訊遮掉，讓輸出可以安全貼給別人看。

    診斷輸出常常要貼給人看，而餘額／帳號端點的回應會帶使用者與團隊 ID。
    """
    import re

    for key in ID_KEYS:
        text = re.sub(
            rf'("{key}"\s*:\s*)"[^"]*"',
            r'\1"<已遮蔽>"',
            text,
        )
    return text


def _show(label: str, resp: httpx.Response) -> None:
    ok = "✅" if resp.is_success else "❌"
    body = _redact(resp.text.strip())
    if len(body) > 300:
        body = body[:300] + "…"
    print(f"{ok} {label} → HTTP {resp.status_code}")
    if not resp.is_success and body:
        print(f"      {body}")


def _check_auth(client: httpx.Client, findings: list[str]) -> None:
    print("--- 1. 金鑰是否有效 ---")
    try:
        resp = client.get("/model", params={"page_size": 1, "self": True})
        _show("GET /model（列出自己的聲音模型）", resp)
        if resp.is_success:
            findings.append("auth_ok")
        elif "scope" in resp.text.lower():
            findings.append("scope")
    except Exception as exc:  # noqa: BLE001
        print(f"❌ 連線失敗：{type(exc).__name__}: {exc}")


def _check_credit(client: httpx.Client, findings: list[str]) -> None:
    print("\n--- 2. 餘額 / 方案（助理不需要這個權限，純參考）---")
    for path in ("/wallet/self/api-credit", "/wallet/self/package"):
        try:
            resp = client.get(path)
            if resp.is_success:
                print(f"✅ GET {path} → HTTP {resp.status_code}")
                print(f"      {_redact(resp.text.strip())[:200]}")
            elif "billing:read" in resp.text:
                # 這把金鑰沒有 billing 權限。助理用不到，不算問題。
                print(f"➖ GET {path} → 金鑰沒有 billing:read 權限（不影響助理運作）")
            else:
                _show(f"GET {path}", resp)
        except Exception as exc:  # noqa: BLE001
            print(f"❌ {path} 連線失敗：{exc}")


def _check_backends(client: httpx.Client, ref_id: str, findings: list[str]) -> None:
    print("\n--- 3. 哪些 TTS 模型可以用 ---")
    payload: dict[str, object] = {
        "text": "測試",
        "format": "wav",
        "normalize": True,
        "latency": "normal",
    }
    if ref_id:
        payload["reference_id"] = ref_id

    for backend in BACKENDS:
        try:
            # 非串流送出，這樣錯誤時 body 讀得到
            resp = client.post(
                "/v1/tts",
                headers={"Content-Type": "application/msgpack", "model": backend},
                content=ormsgpack.packb(payload),
            )
            label = f"model: {backend}"
            if resp.is_success:
                print(f"✅ {label} → HTTP 200，收到 {len(resp.content)} bytes 音訊")
                findings.append("tts_ok")
            else:
                _show(label, resp)
                if "scope" in resp.text.lower():
                    findings.append("scope")
        except Exception as exc:  # noqa: BLE001
            print(f"❌ model: {backend} → {type(exc).__name__}: {exc}")


def _check_asr(client: httpx.Client, findings: list[str]) -> None:
    print("\n--- 4. ASR（語音辨識）---")
    # 0.2 秒的無聲 WAV，只為了確認端點權限，不是真的要辨識內容
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 3200)

    try:
        resp = client.post(
            "/v1/asr",
            headers={"Content-Type": "application/msgpack"},
            content=ormsgpack.packb({"audio": buf.getvalue(), "language": "zh"}),
        )
        _show("POST /v1/asr", resp)
        if "scope" in resp.text.lower():
            findings.append("scope")
        if resp.is_success:
            print(f"      {resp.text.strip()[:200]}")
    except Exception as exc:  # noqa: BLE001
        print(f"❌ ASR 連線失敗：{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
