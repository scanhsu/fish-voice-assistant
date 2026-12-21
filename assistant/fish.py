"""Fish Audio 封裝：語音轉文字（ASR）、文字轉語音（TTS）、聲音克隆。"""
from __future__ import annotations

import sys
from typing import Any

from fish_audio_sdk import ASRRequest, Session, TTSRequest


class FishAudio:
    def __init__(self, api_key: str, cfg: dict[str, Any]):
        self.session = Session(api_key)
        self.tts_model: str = cfg.get("tts_model", "s1") or "s1"
        self.reference_id: str = (cfg.get("reference_id") or "").strip()
        self.asr_language: str = cfg.get("asr_language", "zh") or "zh"
        self.audio_format: str = cfg.get("audio_format", "wav") or "wav"

    # ---------------- 語音轉文字 ----------------
    def transcribe(self, wav_bytes: bytes) -> str:
        """把 WAV bytes 丟給 Fish Audio ASR，回傳辨識出的文字。"""
        resp = self.session.asr(
            ASRRequest(audio=wav_bytes, language=self.asr_language)
        )
        return (getattr(resp, "text", "") or "").strip()

    # ---------------- 文字轉語音 ----------------
    def synthesize(self, text: str) -> bytes:
        """把文字轉成音訊 bytes。"""
        text = (text or "").strip()
        if not text:
            return b""

        kwargs: dict[str, Any] = {
            "text": text,
            "format": self.audio_format,
            "normalize": True,
            "latency": "normal",
        }
        if self.reference_id:
            kwargs["reference_id"] = self.reference_id

        request = TTSRequest(**kwargs)

        chunks: list[bytes] = []
        try:
            stream = self.session.tts(request, backend=self.tts_model)
        except TypeError:
            # 舊版 SDK 沒有 backend 參數
            stream = self.session.tts(request)

        for chunk in stream:
            chunks.append(chunk)
        return b"".join(chunks)

    # ---------------- 聲音克隆 ----------------
    def clone_voice(
        self,
        title: str,
        voice_files: list[bytes],
        texts: list[str] | None = None,
        description: str = "",
    ) -> str:
        """用參考音檔建立一個聲音模型，回傳 reference_id。"""
        model = self.session.create_model(
            title=title,
            description=description or f"{title}（由個人語音助理建立）",
            voices=voice_files,
            texts=texts or [],
            visibility="private",
            type="tts",
            train_mode="fast",
            enhance_audio_quality=True,
        )
        return getattr(model, "id", None) or getattr(model, "_id", "")

    def list_voices(self, page_size: int = 20) -> list[tuple[str, str]]:
        """列出自己帳號底下的聲音模型，回傳 [(id, title), ...]。"""
        result = self.session.list_models(page_size=page_size, self_only=True)
        items = getattr(result, "items", None) or getattr(result, "data", []) or []
        out: list[tuple[str, str]] = []
        for item in items:
            mid = getattr(item, "id", None) or getattr(item, "_id", "")
            out.append((str(mid), getattr(item, "title", "(無標題)")))
        return out


def friendly_error(exc: Exception) -> str:
    """把 Fish Audio 的錯誤翻成人話。

    注意：TTS 是串流回應，SDK 取錯誤訊息時讀不到串流的 body，
    只能退回 "Forbidden" 這類通用字眼，真正的原因拿不到。
    要看真正的原因得用 scripts/diagnose_fish.py 以非串流方式重送。
    """
    msg = str(exc)
    low = msg.lower()
    if "401" in msg or "unauthorized" in low:
        return "Fish Audio 金鑰無效或過期，請確認 .env 裡的 FISH_API_KEY。"
    if "402" in msg or "insufficient" in low or "credit" in low:
        return "Fish Audio 餘額不足，請到 fish.audio 儲值。"
    if "scope" in low:
        return (
            "Fish Audio 金鑰的權限範圍（scope）不含這個功能。\n"
            "     金鑰本身有效，但建立時沒有勾選語音合成／語音辨識的權限。\n"
            "     請到 fish.audio 的 API Keys 頁面重新建立一把、勾選所需權限，"
            "再更新 .env 的 FISH_API_KEY。"
        )
    if "403" in msg or "forbidden" in low:
        return (
            "Fish Audio 回 403（沒有權限）。\n"
            "     最常見的是金鑰的權限範圍（scope）不足；"
            "也可能是餘額不足或方案到期。\n"
            "     跑 python scripts/diagnose_fish.py 可以問出真正的原因"
        )
    if "429" in msg:
        return "Fish Audio 呼叫太頻繁，稍等一下再試。"
    if "timeout" in low or "connection" in low:
        return f"連不上 Fish Audio（網路問題）：{msg}"
    return f"Fish Audio 發生錯誤：{msg}"


def warn(text: str) -> None:
    print(f"  ⚠️  {text}", file=sys.stderr)
