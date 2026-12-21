"""大腦：把使用者的話送給 LLM，跑完工具呼叫迴圈，回傳要唸出來的文字。

支援兩種 provider，在 config.yaml 的 brain.provider 切換：
  gemini  → Google Gemini（google-genai）
  claude  → Anthropic Claude（anthropic）

兩邊的工具呼叫格式差很多，所以各自實作 ask()，但共用
system prompt 組裝、記憶、ToolBox 與同一份 TOOL_SCHEMAS。
"""
from __future__ import annotations

import sys
from datetime import datetime
from typing import Any

from .memory import Memory
from .tools import TOOL_SCHEMAS, ToolBox

MAX_TOOL_ROUNDS = 8  # 防止工具迴圈打不完

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "claude": "claude-sonnet-5-5",
}


# ---------------------------------------------------------------------------
class BaseBrain:
    """共用的部分：system prompt、記憶、工具執行。"""

    provider = "base"

    def __init__(
        self,
        api_key: str,
        cfg: dict[str, Any],
        persona: str,
        memory: Memory,
        toolbox: ToolBox,
        verbose: bool = True,
    ):
        self.api_key = api_key
        self.cfg = cfg
        self.model = (cfg.get("model") or "").strip() or DEFAULT_MODELS[self.provider]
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

    def _run_tool(self, name: str, args: dict[str, Any]) -> str:
        if self.verbose:
            print(f"  🔧 {name}({_short(args)})")
        return self.toolbox.run(name, args)

    def ask(self, user_text: str) -> str:  # pragma: no cover - 由子類別實作
        raise NotImplementedError


# ---------------------------------------------------------------------------
class GeminiBrain(BaseBrain):
    provider = "gemini"

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        from google import genai  # 延遲載入，沒用到就不需要裝

        self.genai = genai
        from google.genai import types

        self.types = types
        self.client = genai.Client(api_key=self.api_key)

        # 思考強度。Gemini 預設會「思考」，而思考會吃掉 max_output_tokens
        # 的額度，短回覆的語音助理很容易因此拿到空字串，所以壓到最低。
        self._thinking = _parse_thinking(self.cfg)
        self._use_thinking_config = self._thinking is not None

        self._tools = [
            types.Tool(function_declarations=[_to_gemini_decl(t) for t in TOOL_SCHEMAS])
        ]

    def _config(self) -> Any:
        types = self.types
        kwargs: dict[str, Any] = {
            "system_instruction": self._system_prompt(),
            "max_output_tokens": self.max_tokens,
            "tools": self._tools,
            # 我們自己執行工具，不要 SDK 偷偷幫我們呼叫 Python 函式
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(
                disable=True
            ),
        }
        if self._use_thinking_config and self._thinking is not None:
            kwargs["thinking_config"] = types.ThinkingConfig(**self._thinking)
        return types.GenerateContentConfig(**kwargs)

    def _generate(self, contents: list[Any]) -> Any:
        """送出請求；若 thinking_config 不被這個模型接受就拿掉後重試一次。

        thinking_budget 是 Gemini 2.5 系列的寫法，較新的模型改用
        thinking_level，傳錯的那個會被回 400 且不附任何細節。
        """
        try:
            return self.client.models.generate_content(
                model=self.model, contents=contents, config=self._config()
            )
        except Exception as exc:  # noqa: BLE001
            retriable = (
                self._use_thinking_config
                and "400" in str(exc)
                and "invalid" in str(exc).lower()
            )
            if not retriable:
                raise
            self._use_thinking_config = False
            print(
                f"  ⚠️  模型 {self.model} 不接受這個思考設定（{self._thinking}），"
                "已自動停用後重試。\n"
                '     想關掉這個警告，可在 config.yaml 設 thinking: "auto"',
                file=sys.stderr,
            )
            return self.client.models.generate_content(
                model=self.model, contents=contents, config=self._config()
            )

    def ask(self, user_text: str) -> str:
        types = self.types

        # 把共用記憶轉成 Gemini 的 Content（注意 Gemini 用 "model" 而不是 "assistant"）
        contents: list[Any] = [
            types.Content(
                role="model" if t["role"] == "assistant" else "user",
                parts=[types.Part(text=t["text"])],
            )
            for t in self.memory.recent_turns()
        ]
        contents.append(
            types.Content(role="user", parts=[types.Part(text=user_text)])
        )

        self.memory.add_turn("user", user_text)

        for _ in range(MAX_TOOL_ROUNDS):
            response = self._generate(contents)

            calls = list(response.function_calls or [])
            if not calls:
                reply = (response.text or "").strip()
                if not reply:
                    reply = _empty_reply_hint(response)
                self.memory.add_turn("assistant", reply)
                return reply

            # 把模型那一輪（含 function call）放回對話
            candidate = (response.candidates or [None])[0]
            if candidate is not None and candidate.content is not None:
                contents.append(candidate.content)

            # 執行每一個被要求的工具，結果包成 function_response
            result_parts = []
            for call in calls:
                output = self._run_tool(call.name, dict(call.args or {}))
                result_parts.append(
                    types.Part.from_function_response(
                        name=call.name, response={"result": output}
                    )
                )
            contents.append(types.Content(role="user", parts=result_parts))

        return _give_up()


# ---------------------------------------------------------------------------
class ClaudeBrain(BaseBrain):
    provider = "claude"

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        from anthropic import Anthropic  # 延遲載入

        self.client = Anthropic(api_key=self.api_key)

    def ask(self, user_text: str) -> str:
        messages: list[dict[str, Any]] = [
            {"role": t["role"], "content": t["text"]}
            for t in self.memory.recent_turns()
        ]
        messages.append({"role": "user", "content": user_text})

        self.memory.add_turn("user", user_text)

        for _ in range(MAX_TOOL_ROUNDS):
            response = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=self._system_prompt(),
                tools=TOOL_SCHEMAS,
                messages=messages,
            )
            messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason != "tool_use":
                reply = "".join(
                    b.text for b in response.content if getattr(b, "type", "") == "text"
                ).strip()
                self.memory.add_turn("assistant", reply)
                return reply

            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                output = self._run_tool(block.name, dict(block.input))
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                    }
                )
            messages.append({"role": "user", "content": results})

        return _give_up()


# ---------------------------------------------------------------------------
BRAINS: dict[str, type[BaseBrain]] = {
    "gemini": GeminiBrain,
    "claude": ClaudeBrain,
}


def make_brain(
    provider: str,
    api_key: str,
    cfg: dict[str, Any],
    persona: str,
    memory: Memory,
    toolbox: ToolBox,
    verbose: bool = True,
) -> BaseBrain:
    cls = BRAINS.get(provider)
    if cls is None:
        raise SystemExit(
            f"config.yaml 的 brain.provider 寫了不認識的值「{provider}」，"
            f"可選：{'、'.join(BRAINS)}"
        )
    return cls(api_key, cfg, persona, memory, toolbox, verbose)


# ---------------------------------------------------------------------------
def _to_gemini_decl(schema: dict[str, Any]) -> dict[str, Any]:
    """把 Claude 格式的工具定義轉成 Gemini 的 function declaration。

    重點：沒有參數的工具必須整個省略 parameters，
    送 {"type": "object", "properties": {}} 會被 Gemini 回 400。
    """
    decl: dict[str, Any] = {
        "name": schema["name"],
        "description": schema["description"],
    }
    params = schema.get("input_schema") or {}
    if params.get("properties"):
        decl["parameters_json_schema"] = params
    return decl


def _empty_reply_hint(response: Any) -> str:
    """模型沒給文字時，盡量講出原因而不是沉默。"""
    reason = ""
    try:
        candidate = (response.candidates or [None])[0]
        reason = str(getattr(candidate, "finish_reason", "") or "")
    except Exception:  # noqa: BLE001
        pass
    if "MAX_TOKENS" in reason.upper():
        return "我的回覆被長度限制截斷了，可以把 config 的 max_tokens 調大一點。"
    if "SAFETY" in reason.upper() or "BLOCK" in reason.upper():
        return "這個問題被安全性設定擋下來了，換個方式問問看。"
    return "抱歉，我這次沒產生出回覆，可以再說一次嗎？"


def friendly_brain_error(exc: Exception, provider: str) -> str:
    """把 LLM 的原始錯誤翻成人話。"""
    msg = str(exc)
    low = msg.lower()
    key_env = "GEMINI_API_KEY" if provider == "gemini" else "ANTHROPIC_API_KEY"

    if "api_key_invalid" in low or "api key not valid" in low or "401" in msg:
        return f"{provider} 金鑰無效，請檢查 .env 裡的 {key_env}（注意不要有多餘空格或引號）。"
    if "permission_denied" in low or "403" in msg:
        return f"{provider} 金鑰沒有權限，可能是沒啟用 API 或金鑰被限制了。"
    if "quota" in low or "resource_exhausted" in low or "429" in msg:
        return _quota_detail(msg, provider)
    if "404" in msg or "not_found" in low or "not found" in low:
        return _model_unavailable(msg)
    if "timeout" in low or "connection" in low or "unavailable" in low:
        return f"連不上 {provider}（網路問題）：{msg[:120]}"
    return f"{provider} 發生錯誤：{msg[:200]}"


# Gemini 接受的思考強度（SDK 的 ThinkingLevel）
THINKING_LEVELS = {"minimal", "low", "medium", "high", "xhigh"}


def _parse_thinking(cfg: dict[str, Any]) -> dict[str, Any] | None:
    """把 config 的 thinking 設定轉成 ThinkingConfig 的參數。

    可填：
      "low" / "minimal" / "medium" / "high" / "xhigh" → thinking_level
      數字（例如 0）                                   → thinking_budget（舊的 2.5 系列用）
      "auto" 或留空                                    → 不送這個設定，交給模型自己決定
    """
    if "thinking" not in cfg and "thinking_budget" in cfg:
        print(
            "  ⚠️  config.yaml 的 thinking_budget 已不適用於較新的 Gemini 模型"
            "（會被回 400）。\n"
            '     請把那一行改成 thinking: "low"。這次先以 low 執行。',
            file=sys.stderr,
        )
        return {"thinking_level": "low"}

    value = cfg.get("thinking", "low")

    if value is None or (isinstance(value, str) and value.strip().lower() in ("", "auto")):
        return None

    if isinstance(value, bool):  # YAML 的 true/false
        return {"thinking_level": "high"} if value else {"thinking_level": "minimal"}

    if isinstance(value, int):
        return {"thinking_budget": value}

    text = str(value).strip().lower()
    if text in THINKING_LEVELS:
        return {"thinking_level": text}
    if text.lstrip("-").isdigit():
        return {"thinking_budget": int(text)}

    print(
        f'  ⚠️  config.yaml 的 thinking: "{value}" 不是可用的值，'
        f"改用 low。可填：{'、'.join(sorted(THINKING_LEVELS))}、auto 或數字。",
        file=sys.stderr,
    )
    return {"thinking_level": "low"}


def _model_unavailable(msg: str) -> str:
    """模型不存在或已停止開放。Google 通常會在訊息裡建議替代型號，撈出來。"""
    import re

    lines = ["這個模型用不了（可能打錯名稱，或已經停止開放給新使用者）。"]

    # 訊息長這樣：... use models/gemini-3.5-flash-lite for the latest ...
    suggested = re.findall(r"models/([A-Za-z0-9.\-]+)", msg)
    current = suggested[0] if suggested else ""
    alternatives = [m for m in suggested[1:] if m != current]
    if alternatives:
        lines.append(f"Google 建議改用：{alternatives[0]}")
        lines.append(
            f'請把 config.yaml 改成 model: "{alternatives[0]}" 後重新執行。'
        )
    else:
        lines.append(
            "執行 python scripts/list_models.py 可以列出你的金鑰實際能用哪些模型。"
        )

    lines.append(f"原始訊息：{msg[:300]}")
    return "\n     ".join(lines)


def _quota_detail(msg: str, provider: str) -> str:
    """額度問題的原因差很多，把伺服器講的細節帶出來而不是只說「額度用完」。"""
    lines = [f"{provider} 回報額度不足或呼叫太頻繁。"]

    low = msg.lower()
    if "perday" in low or "per day" in low or "requests_per_day" in low:
        lines.append("看起來是「每日」上限，今天大概要等到隔天才會重置。")
    elif "perminute" in low or "per minute" in low or "requests_per_minute" in low:
        lines.append("看起來是「每分鐘」上限，等一分鐘再試通常就好了。")
    elif "free_tier" in low or "freetier" in low:
        lines.append("訊息裡提到 free tier，可能是免費額度的限制。")

    delay = _find(msg, "retryDelay")
    if delay:
        lines.append(f"伺服器建議 {delay} 後再試。")

    metric = _find(msg, "quotaId") or _find(msg, "quotaMetric")
    if metric:
        lines.append(f"受限的額度項目：{metric}")

    lines.append(f"原始訊息：{msg[:300]}")
    return "\n     ".join(lines)


def _find(msg: str, key: str) -> str:
    """從錯誤字串裡撈出 'key': 'value' 的值（錯誤內容是 dict 的字串化結果）。"""
    import re

    m = re.search(rf"['\"]{key}['\"]\s*:\s*['\"]([^'\"]+)['\"]", msg)
    return m.group(1) if m else ""


def _give_up() -> str:
    return "抱歉，我想太久繞不出來了，可以換個方式問嗎？"


def _short(obj: Any, limit: int = 60) -> str:
    text = str(obj)
    return text if len(text) <= limit else text[: limit - 1] + "…"
