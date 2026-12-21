"""兩層記憶：
  1. 對話歷史（conversation.json）— 下次啟動還記得剛才聊到哪。
  2. 長期事實（facts.json）— 助理用 remember_fact 工具主動記下來的東西。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import DATA_DIR


class Memory:
    def __init__(self, history_turns: int = 12, data_dir: Path | None = None):
        self.dir = data_dir or DATA_DIR
        self.dir.mkdir(exist_ok=True)
        self.history_path = self.dir / "conversation.json"
        self.facts_path = self.dir / "facts.json"
        self.history_turns = history_turns

        self.history: list[dict[str, Any]] = _load_json(self.history_path, [])
        self.facts: list[dict[str, Any]] = _load_json(self.facts_path, [])

    # ---------------- 對話歷史 ----------------
    def recent_messages(self) -> list[dict[str, Any]]:
        """回傳要送進 Claude 的訊息（只取最近 N 輪）。"""
        limit = self.history_turns * 2
        return self.history[-limit:] if limit > 0 else []

    def add(self, role: str, content: Any) -> None:
        self.history.append({"role": role, "content": content})

    def save_history(self) -> None:
        # 只存純文字的輪次，避免 tool_use 區塊讓下次啟動時 context 殘缺
        clean = [m for m in self.history if isinstance(m.get("content"), str)]
        _save_json(self.history_path, clean[-200:])

    def clear_history(self) -> None:
        self.history = []
        _save_json(self.history_path, [])

    # ---------------- 長期事實 ----------------
    def remember(self, fact: str, category: str = "一般") -> str:
        entry = {
            "fact": fact.strip(),
            "category": category,
            "at": datetime.now().isoformat(timespec="seconds"),
        }
        # 避免重複記同一件事
        for existing in self.facts:
            if existing["fact"] == entry["fact"]:
                return "這件事我已經記著了。"
        self.facts.append(entry)
        _save_json(self.facts_path, self.facts)
        return f"好，我記住了：{fact}"

    def recall(self, keyword: str = "") -> str:
        if not self.facts:
            return "目前沒有記住任何事情。"
        keyword = keyword.strip()
        hits = (
            [f for f in self.facts if keyword in f["fact"] or keyword in f["category"]]
            if keyword
            else self.facts
        )
        if not hits:
            return f"沒有找到跟「{keyword}」有關的記憶。"
        return "；".join(f["fact"] for f in hits[-20:])

    def forget(self, keyword: str) -> str:
        keyword = keyword.strip()
        if not keyword:
            return "要忘記什麼？請說清楚一點。"
        before = len(self.facts)
        removed = [f["fact"] for f in self.facts if keyword in f["fact"]]
        self.facts = [f for f in self.facts if keyword not in f["fact"]]
        if len(self.facts) == before:
            return f"沒有找到跟「{keyword}」有關的記憶。"
        _save_json(self.facts_path, self.facts)
        return "已經忘記：" + "；".join(removed)

    def facts_summary(self) -> str:
        """塞進 system prompt 的長期記憶摘要。"""
        if not self.facts:
            return ""
        lines = [f"- {f['fact']}" for f in self.facts[-40:]]
        return "你記得關於使用者的這些事情：\n" + "\n".join(lines)


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def _save_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
    )
