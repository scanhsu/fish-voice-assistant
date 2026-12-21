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


@dataclass
class Config:
    raw: dict[str, Any] = field(default_factory=dict)
    fish_api_key: str = ""
    anthropic_api_key: str = ""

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

    fish_key = os.getenv("FISH_API_KEY", "").strip()
    anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()

    missing = []
    if not fish_key:
        missing.append("FISH_API_KEY")
    if not anthropic_key:
        missing.append("ANTHROPIC_API_KEY")
    if missing:
        raise SystemExit(
            "缺少環境變數：" + "、".join(missing) + "\n"
            "請複製 .env.example 成 .env，把金鑰填進去後再執行。"
        )

    DATA_DIR.mkdir(exist_ok=True)
    return Config(raw=raw, fish_api_key=fish_key, anthropic_api_key=anthropic_key)
