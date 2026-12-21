"""大腦：Claude + tool use 迴圈。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from anthropic import Anthropic

from .memory import Memory
from .tools import TOOL_SCHEMAS, ToolBox


class Brain:
    def __init__(
        self,
        api_key: str,
        cfg: dict[str, Any],
        persona: str,
        memory: Memory,
        toolbox: ToolBox,
        verbose: bool = True,
    ):
        self.client = Anthropic(api_key=api_key)
        self.model = cfg.get("model", "claude-sonnet-5-5")
        self.max_tokens = int(cfg.get("max_tokens", 400))
        self.persona = persona
        self.memory = memory
        self.toolbox = toolbox
        self.verbose = verbose

    def _system_prompt(self) -> str:
        parts = [self.persona]
        facts = self.memory.facts_summary()
        if facts:
            parts.append(facts)
        parts.append(
            f"目前時間：{datetime.now().strftime('%Y-%m-%d %H:%M')}（本機時間）。"
        )
        return "\n\n".join(p for p in parts if p)

    def ask(self, user_text: str) -> str:
        """送出一句話，跑完 tool use 迴圈，回傳最終要唸出來的文字。"""
        self.memory.add("user", user_text)

        for _ in range(8):  # 防無限迴圈
            response = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=self._system_prompt(),
                tools=TOOL_SCHEMAS,
                messages=self.memory.recent_messages(),
            )

            self.memory.add("assistant", list(response.content))

            if response.stop_reason != "tool_use":
                return _text_of(response.content)

            # 執行所有被要求的工具
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                if self.verbose:
                    print(f"  🔧 {block.name}({_short(block.input)})")
                output = self.toolbox.run(block.name, dict(block.input))
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                    }
                )
            self.memory.add("user", results)

        return "抱歉，我想太久繞不出來了，可以換個方式問嗎？"


def _text_of(blocks: list[Any]) -> str:
    return "".join(b.text for b in blocks if getattr(b, "type", "") == "text").strip()


def _short(obj: Any, limit: int = 60) -> str:
    text = str(obj)
    return text if len(text) <= limit else text[: limit - 1] + "…"
