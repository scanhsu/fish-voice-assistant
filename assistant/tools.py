"""助理可以呼叫的工具。

新增工具的做法：
  1. 在 TOOL_SCHEMAS 加一個定義（給大腦看的）。
  2. 在 ToolBox 加一個同名的 _tool_xxx method。
"""
from __future__ import annotations

import sys
import threading
from datetime import datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

from .memory import Memory

# ---------------------------------------------------------------------------
# 給 Claude 看的工具定義
# ---------------------------------------------------------------------------
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "get_current_time",
        "description": "取得現在的日期、時間與星期。使用者問「現在幾點」、「今天幾號」、「禮拜幾」時使用。",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_weather",
        "description": (
            "查詢某個地點的天氣，包含現在溫度、體感、降雨機率與未來三天預報。"
            "使用者問天氣、要不要帶傘、會不會冷時使用。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "location": {
                    "type": "string",
                    "description": "地點名稱，例如 Taipei、台中、Tokyo。沒指定就留空。",
                }
            },
        },
    },
    {
        "name": "remember_fact",
        "description": (
            "把一件關於使用者的長期事實記下來，下次對話還會記得。"
            "例如使用者說「我對花生過敏」、「我女兒叫小玉」、「我都七點起床」時使用。"
            "只記真正值得長期保存的事，臨時性的對話內容不要記。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "fact": {"type": "string", "description": "要記住的事實，用一句完整的話描述。"},
                "category": {
                    "type": "string",
                    "description": "分類，例如 偏好、家人、健康、工作、行程。",
                },
            },
            "required": ["fact"],
        },
    },
    {
        "name": "recall_facts",
        "description": "查詢之前記下來關於使用者的事實。使用者問「你記得我…嗎」時使用。",
        "input_schema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "搜尋關鍵字，留空則列出全部。"}
            },
        },
    },
    {
        "name": "forget_fact",
        "description": "刪除之前記下來的某件事。使用者明確說「忘掉…」時才使用。",
        "input_schema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "要忘記的事情的關鍵字。"}
            },
            "required": ["keyword"],
        },
    },
    {
        "name": "set_timer",
        "description": (
            "設定一個計時器或提醒，時間到會用語音通知。"
            "使用者說「十分鐘後叫我」、「幫我設五分鐘計時」時使用。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "minutes": {"type": "number", "description": "幾分鐘後觸發。"},
                "label": {"type": "string", "description": "提醒的內容，例如「麵煮好了」。"},
            },
            "required": ["minutes"],
        },
    },
    {
        "name": "list_timers",
        "description": "列出目前還在倒數中的計時器。",
        "input_schema": {"type": "object", "properties": {}},
    },
]


# ---------------------------------------------------------------------------
class ToolBox:
    def __init__(
        self,
        memory: Memory,
        cfg: dict[str, Any],
        notify: Callable[[str], None] | None = None,
    ):
        self.memory = memory
        self.default_location = cfg.get("default_location", "Taipei")
        self.tz = _load_timezone(cfg.get("timezone", "Asia/Taipei"))
        self.notify = notify or (lambda text: print(f"\n⏰ {text}"))
        self.timers: list[dict[str, Any]] = []

    def run(self, name: str, args: dict[str, Any]) -> str:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return f"錯誤：沒有名為 {name} 的工具。"
        try:
            return handler(**args)
        except TypeError as exc:
            return f"錯誤：工具 {name} 的參數不對（{exc}）。"
        except Exception as exc:  # noqa: BLE001
            return f"錯誤：執行 {name} 時失敗（{exc}）。"

    # ---------------- 時間 ----------------
    def _tool_get_current_time(self) -> str:
        now = datetime.now(self.tz)
        weekdays = ["一", "二", "三", "四", "五", "六", "日"]
        return (
            f"現在是 {now.year} 年 {now.month} 月 {now.day} 日，"
            f"星期{weekdays[now.weekday()]}，{now.hour} 點 {now.minute} 分。"
        )

    # ---------------- 天氣 ----------------
    def _tool_get_weather(self, location: str = "") -> str:
        place = (location or self.default_location).strip()

        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": place, "count": 1, "language": "zh"},
            timeout=10,
        ).json()
        results = geo.get("results") or []
        if not results:
            return f"找不到「{place}」這個地點。"
        spot = results[0]
        lat, lon = spot["latitude"], spot["longitude"]
        pretty = spot.get("name", place)

        data = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,apparent_temperature,precipitation,weather_code",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
                "timezone": "auto",
                "forecast_days": 3,
            },
            timeout=10,
        ).json()

        cur = data.get("current", {})
        daily = data.get("daily", {})
        lines = [
            f"{pretty} 現在 {round(cur.get('temperature_2m', 0))} 度，"
            f"體感 {round(cur.get('apparent_temperature', 0))} 度，"
            f"天氣 {_weather_text(cur.get('weather_code'))}。"
        ]
        for i, day in enumerate(daily.get("time", [])[:3]):
            label = ["今天", "明天", "後天"][i]
            lines.append(
                f"{label}（{day}）最高 {round(daily['temperature_2m_max'][i])} 度、"
                f"最低 {round(daily['temperature_2m_min'][i])} 度，"
                f"降雨機率 {daily['precipitation_probability_max'][i]}%，"
                f"{_weather_text(daily['weather_code'][i])}。"
            )
        return "\n".join(lines)

    # ---------------- 記憶 ----------------
    def _tool_remember_fact(self, fact: str, category: str = "一般") -> str:
        return self.memory.remember(fact, category)

    def _tool_recall_facts(self, keyword: str = "") -> str:
        return self.memory.recall(keyword)

    def _tool_forget_fact(self, keyword: str) -> str:
        return self.memory.forget(keyword)

    # ---------------- 計時器 ----------------
    def _tool_set_timer(self, minutes: float, label: str = "") -> str:
        if minutes <= 0:
            return "時間要大於零分鐘。"
        if minutes > 24 * 60:
            return "計時器最長只能設一天。"

        label = label.strip() or "時間到了"
        fire_at = datetime.now(self.tz) + timedelta(minutes=minutes)
        entry = {"label": label, "fire_at": fire_at}

        def fire() -> None:
            if entry in self.timers:
                self.timers.remove(entry)
            self.notify(label)

        timer = threading.Timer(minutes * 60, fire)
        timer.daemon = True
        entry["timer"] = timer
        self.timers.append(entry)
        timer.start()

        return f"已設定 {minutes} 分鐘後提醒：{label}（{fire_at.strftime('%H:%M')}）。"

    def _tool_list_timers(self) -> str:
        if not self.timers:
            return "目前沒有計時器在倒數。"
        now = datetime.now(self.tz)
        parts = []
        for t in self.timers:
            left = (t["fire_at"] - now).total_seconds() / 60
            parts.append(f"{t['label']}（還有 {max(0, round(left))} 分鐘）")
        return "；".join(parts)

    def cancel_all_timers(self) -> None:
        for t in self.timers:
            t["timer"].cancel()
        self.timers.clear()


def _load_timezone(name: str) -> ZoneInfo | None:
    """載入時區；失敗就回 None，讓程式退回系統本機時間而不是整個掛掉。

    Windows 沒有內建時區資料庫，少了 tzdata 套件就會丟 ZoneInfoNotFoundError。
    """
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError) as exc:
        print(
            f"  ⚠️  讀不到時區「{name}」（{exc}），改用系統本機時間。\n"
            f"     想修正請執行：pip install tzdata",
            file=sys.stderr,
        )
        return None


# WMO weather code → 中文
_WMO = {
    0: "晴朗", 1: "大致晴朗", 2: "多雲時晴", 3: "陰天",
    45: "有霧", 48: "凍霧",
    51: "毛毛雨", 53: "小雨", 55: "中雨",
    56: "凍毛毛雨", 57: "凍雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "凍雨", 67: "強凍雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "霰",
    80: "陣雨", 81: "較大陣雨", 82: "強陣雨",
    85: "陣雪", 86: "強陣雪",
    95: "雷雨", 96: "雷雨伴冰雹", 99: "強雷雨伴冰雹",
}


def _weather_text(code: Any) -> str:
    try:
        return _WMO.get(int(code), "狀況不明")
    except (TypeError, ValueError):
        return "狀況不明"
