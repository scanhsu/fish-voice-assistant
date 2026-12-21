"""設定檔載入。"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CONFIG_PATH = ROOT / "config.yaml"
CONFIG_TEMPLATE = ROOT / "config.example.yaml"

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

    cfg_path = path or CONFIG_PATH
    _ensure_config(cfg_path)
    raw = _read_yaml(cfg_path)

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


# ---------------------------------------------------------------------------
def _ensure_config(cfg_path: Path) -> None:
    """設定檔不存在就從範本複製一份。

    config.yaml 不納入版控（它是你的個人設定），版控裡只有
    config.example.yaml。這樣改設定不會跟 git pull 撞在一起。
    """
    if cfg_path.exists():
        return
    if not CONFIG_TEMPLATE.exists():
        raise SystemExit(
            f"找不到設定檔 {cfg_path.name}，也找不到範本 {CONFIG_TEMPLATE.name}。\n"
            "請確認是在專案根目錄執行。"
        )
    shutil.copy(CONFIG_TEMPLATE, cfg_path)
    print(
        f"  📄 已從 {CONFIG_TEMPLATE.name} 建立 {cfg_path.name}，"
        "可以直接編輯它來調整設定。"
    )


class _StrictLoader(yaml.SafeLoader):
    """重複的鍵會報錯的 YAML 載入器。

    PyYAML 預設遇到重複的鍵不會抱怨，而是讓後面的覆蓋前面的，
    於是設定「明明寫了卻沒生效」，非常難查。這裡直接擋下來。
    """


def _no_duplicate_keys(loader: Any, node: Any, deep: bool = False) -> dict[str, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            line = key_node.start_mark.line + 1
            raise SystemExit(
                f"設定檔第 {line} 行有重複的設定「{key}」。\n"
                "YAML 會讓後面的覆蓋前面的，所以其中一個不會生效。\n"
                "請刪掉多餘的那一行，只留一個。"
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicate_keys
)


def _read_yaml(cfg_path: Path) -> dict[str, Any]:
    try:
        loaded = yaml.load(cfg_path.read_text(encoding="utf-8"), Loader=_StrictLoader)
    except yaml.YAMLError as exc:
        raise SystemExit(
            f"{cfg_path.name} 格式有誤，無法解析：\n{exc}\n"
            "常見原因：縮排用了 tab（YAML 只能用空格）、冒號後面少了空格。"
        ) from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise SystemExit(f"{cfg_path.name} 的最外層必須是設定項目，不是單一的值。")
    return loaded
