"""設定檔載入。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

# provider → 要讀哪個環境變數當金鑰
BRAIN_KEY_ENV = {
    "gemini": "GEMINI_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
}


@dataclass
class Config:
    raw: dict[str, Any] = field(default_factory=dict)
    fish_api_key: str = ""
    brain_api_key: str = ""
    brain_provider: str = "gemini"

    # --- 方便存取的捷徑 ---
    def section(self, name: str) -> dict[str, Any]:
        return self.raw.get(name, {}) or {}

    @property
    def assistant_name(self) -> str:
        return self.section("assistant").get("name", "助理")

    @property
    def persona(self) -> str:
        return self.section("assistant").get("persona", "").strip()

    @property
    def fish(self) -> dict[str, Any]:
        return self.section("fish_audio")

    @property
    def brain(self) -> dict[str, Any]:
        return self.section("brain")

    @property
    def audio(self) -> dict[str, Any]:
        return self.section("audio")

    @property
    def tools(self) -> dict[str, Any]:
        return self.section("tools")


def load_config(path: Path | None = None) -> Config:
    load_dotenv(ROOT / ".env")

    cfg_path = path or ROOT / "config.yaml"
    raw: dict[str, Any] = {}
    if cfg_path.exists():
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}

    provider = str((raw.get("brain") or {}).get("provider", "gemini")).strip().lower()
    if provider not in BRAIN_KEY_ENV:
        raise SystemExit(
            f"config.yaml 的 brain.provider 寫了不認識的值「{provider}」，"
            f"可選：{'、'.join(BRAIN_KEY_ENV)}"
        )

    fish_key = os.getenv("FISH_API_KEY", "").strip()
    brain_env = BRAIN_KEY_ENV[provider]
    brain_key = os.getenv(brain_env, "").strip()

    # GOOGLE_API_KEY 是 Gemini 的另一個慣用名稱，一併接受
    if provider == "gemini" and not brain_key:
        brain_key = os.getenv("GOOGLE_API_KEY", "").strip()

    missing = []
    if not fish_key:
        missing.append("FISH_API_KEY")
    if not brain_key:
        missing.append(brain_env)
    if missing:
        raise SystemExit(
            "缺少環境變數：" + "、".join(missing) + "\n"
            f"（目前 brain.provider = {provider}）\n"
            "請複製 .env.example 成 .env，把金鑰填進去後再執行。"
        )

    DATA_DIR.mkdir(exist_ok=True)
    return Config(
        raw=raw,
        fish_api_key=fish_key,
        brain_api_key=brain_key,
        brain_provider=provider,
    )
