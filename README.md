# 🐟 個人語音助理

Fish Audio 當耳朵和嘴巴，Gemini 或 Claude 當腦袋。在自己電腦上跑，講話就能對談。

```
麥克風 ──▶ Fish Audio ASR ──▶ 大腦 (+工具) ──▶ Fish Audio TTS ──▶ 喇叭
                                │
                      Gemini 或 Claude，config 一行切換
                      長期記憶 / 計時器 / 天氣
```

## 功能

- **語音對談** — 按 Enter 開始講，停頓一下自動送出，助理用語音回答
- **長期記憶** — 助理會主動記住關於你的事，重開也記得
- **聲音克隆** — 錄一段自己（或任何人）的聲音，讓助理用那個聲音說話
- **工具呼叫** — 查時間、查天氣、設計時器、記事／回想
- **可換大腦** — Gemini 與 Claude 共用同一套工具與記憶，改 `config.yaml` 一行就切換

## 安裝

需要 Python 3.10 以上。

```bash
# 1. 系統音訊函式庫
brew install portaudio          # macOS
# sudo apt install libportaudio2 # Ubuntu/Debian

# 2. Python 套件
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 3. 金鑰
cp .env.example .env
# 用編輯器打開 .env，填入 FISH_API_KEY 與 ANTHROPIC_API_KEY
```

金鑰哪裡拿：

| 變數 | 哪裡拿 | 什麼時候要填 |
|---|---|---|
| `FISH_API_KEY` | <https://fish.audio> → 右上角頭像 → API Keys。**建立時要勾選語音合成（TTS）與語音辨識（ASR）權限**，否則會回 403 | 一定要 |
| `GEMINI_API_KEY` | <https://aistudio.google.com/apikey> | `provider: gemini` 時 |
| `ANTHROPIC_API_KEY` | <https://console.anthropic.com> → API Keys | `provider: claude` 時 |

只需要填大腦那一把，不用兩把都準備。

## 執行

```bash
python run.py
```

然後直接按 **Enter** 開始說話。

| 指令 | 作用 |
|---|---|
| `Enter` | 開始錄音（停頓 1.5 秒自動送出） |
| 直接打字 | 不想說話時用打的 |
| `/voices` | 列出你的 Fish Audio 聲音模型 |
| `/facts` | 看助理記住了什麼 |
| `/clear` | 清掉對話歷史（長期記憶保留） |
| `/mute` | 切換只顯示文字、不發聲 |
| `/devices` | 列出音訊裝置（抓不到麥克風時用） |
| `/quit` | 離開 |

開發／省錢時可以用純文字模式，完全不碰麥克風與 ASR：

```bash
python run.py --text --mute
```

## 換大腦

改 `config.yaml`：

```yaml
brain:
  provider: "gemini"   # 或 "claude"
  model: ""            # 留空用預設
```

對應的金鑰填進 `.env` 就好，兩個 provider 共用同一套工具、同一份記憶，對話歷史也能無縫接續（歷史只存純文字，不存任何 provider 專屬結構）。

### 型號會汰換

Gemini 的型號名稱不保證長期有效，舊型號會停止開放給新使用者（回 404）。不確定現在能用哪些，直接問 API：

```bash
python scripts/list_models.py
```

### Gemini 的 thinking 要注意

Gemini 預設會「思考」，而思考會消耗 `max_tokens` 的額度。語音助理的回覆很短（`max_tokens: 400`），思考若不壓低，很容易整個額度被吃光、回傳空字串。所以預設壓到最低：

```yaml
  thinking: "low"
```

想讓它想久一點再回答，改成 `high`，同時把 `max_tokens` 調大到 1000 以上。

兩種寫法要分清楚：較新的模型用 **`thinking_level`**（`minimal`/`low`/`medium`/`high`/`xhigh`），舊的 Gemini 2.5 系列用 **`thinking_budget`**（token 數）。填錯的那個會被 API 回 `400` 而且**不附任何原因**。這裡填文字會走 level、填數字會走 budget；真的被拒時程式會自動拿掉該設定重試一次，不會整個卡死。

## 聲音克隆

```bash
# 現場錄一段（建議 15~30 秒，安靜環境）
python scripts/clone_voice.py record "我的聲音"

# 或用現成音檔
python scripts/clone_voice.py clone "我的聲音" sample1.wav sample2.wav

# 試聽
python scripts/clone_voice.py test <reference_id> "你好，這是測試"

# 列出所有聲音模型
python scripts/clone_voice.py list
```

克隆完把印出來的 `reference_id` 填進 `config.yaml`：

```yaml
fish_audio:
  reference_id: "你的-reference-id"
```

> ⚠️ 只克隆你自己的聲音，或你已取得對方明確同意的聲音。

## 設定

全部調整都在 `config.yaml`，改完存檔重開即可。

`config.yaml` **不納入版控** —— 它是你的個人設定。版控裡只有範本 `config.example.yaml`，程式第一次啟動時會自動複製一份成 `config.yaml`。所以你怎麼改設定都不會跟 `git pull` 衝突。

> 設定寫了卻沒生效？多半是同一個區塊裡有兩個同名設定（YAML 會讓後面的覆蓋前面的）。程式啟動時會偵測並直接告訴你是第幾行。

常用的：

| 設定 | 說明 |
|---|---|
| `assistant.persona` | 助理的個性與講話風格 |
| `fish_audio.reference_id` | 用哪個聲音說話 |
| `fish_audio.tts_model` | `s1`（最好）/ `speech-1.6` / `speech-1.5` |
| `brain.provider` | `gemini`（預設）或 `claude` |
| `brain.model` | 留空 = 用該 provider 的預設（Gemini 為 `gemini-3.5-flash-lite`）。不確定能用哪些就跑 `python scripts/list_models.py` |
| `brain.thinking` | 只對 Gemini 有效。`minimal`／`low`（預設）／`medium`／`high`／`xhigh`，或 `auto` 不指定 |
| `audio.silence_threshold` | 環境吵就調高（0.02~0.05） |
| `audio.silence_stop_seconds` | 設成 `0` 改成按 Enter 手動結束錄音 |
| `tools.default_location` | 沒講地點時查哪裡的天氣 |

## 檔案結構

```
config.example.yaml  設定範本（版控）
config.yaml          你的實際設定（首次啟動自動產生，不進版控）
assistant/
  config.py    設定載入
  audio_io.py  麥克風錄音 / 喇叭播放
  fish.py      Fish Audio：ASR、TTS、聲音克隆
  brain.py     大腦：GeminiBrain / ClaudeBrain，共用工具迴圈
  memory.py    對話歷史 + 長期事實
  tools.py     工具定義與實作
  cli.py       主迴圈
scripts/
  clone_voice.py  聲音克隆
  list_models.py  列出你的金鑰能用哪些 Gemini 模型
  diagnose.py     逐項測試 Gemini 請求設定，找出 400 是哪一項造成的
  diagnose_fish.py 讀出 Fish Audio 被 SDK 吞掉的真正錯誤訊息
data/            記憶檔（已加入 .gitignore）
```

## 加新工具

兩個地方：

1. `assistant/tools.py` 的 `TOOL_SCHEMAS` 加一筆定義（給 Claude 看的說明）
2. 同一個檔案的 `ToolBox` 加一個 `_tool_<名字>` method

例如加「查股價」：

```python
# TOOL_SCHEMAS 裡
{
    "name": "get_stock_price",
    "description": "查詢股票現在的價格。",
    "input_schema": {
        "type": "object",
        "properties": {"symbol": {"type": "string", "description": "股票代號，例如 2330.TW"}},
        "required": ["symbol"],
    },
}

# ToolBox 裡
def _tool_get_stock_price(self, symbol: str) -> str:
    ...
    return f"{symbol} 現在 {price} 元。"
```

## 疑難排解

| 症狀 | 處理 |
|---|---|
| `無法載入音訊後端` | 裝 portaudio（見上面安裝步驟） |
| 抓不到麥克風 | `python run.py --devices` 看裝置清單；macOS 要到「系統設定 → 隱私權 → 麥克風」允許終端機 |
| 一直說「沒聽到聲音」 | `config.yaml` 的 `silence_threshold` 調低（0.005） |
| 還沒講完就送出 | `silence_stop_seconds` 調大（2.5），或設 0 改手動按 Enter |
| 播放失敗、無法解碼 | `audio_format` 設成 `wav` |
| Fish Audio 回 `403` / `required scope` | 金鑰的權限範圍不含 TTS／ASR。到 fish.audio 的 API Keys 頁面重新建立一把並勾選這些權限 |
| Fish Audio 回 `403` 原因不明 | 跑 `python scripts/diagnose_fish.py`。TTS 是串流回應，SDK 讀不到真正的錯誤內容，這支腳本用非串流方式重送、測試各模型並直接給結論 |
| `401` / `API key not valid` | 檢查 `.env` 的金鑰有沒有多空白或引號，以及填的是不是 `provider` 對應的那一把 |
| Gemini 回空白或「沒產生出回覆」 | `thinking_budget` 設 `0`，或把 `max_tokens` 調大 |
| `404 ... no longer available to new users` | 型號已汰換。跑 `python scripts/list_models.py` 看能用哪些，填進 `brain.model` |
| `400 INVALID_ARGUMENT` 且沒有細節 | 跑 `python scripts/diagnose.py`，它會從最小請求開始逐項加回設定，指出是哪一項被拒 |
| `缺少環境變數` | 訊息會直接告訴你缺哪一個、目前 provider 是誰 |
| 改了設定卻沒效果 | 檢查有沒有重複的設定名稱；啟動時會報出行號 |
| `No module named 'tzdata'` / `No time zone found` | `pip install tzdata`（Windows 沒有內建時區資料庫） |
| 回答太長、唸很久 | 調小 `brain.max_tokens`，或在 `persona` 強調「一次只講兩句」 |

## 之後可以加的

- **串流 TTS**：Claude 邊吐字邊切句送 TTS，延遲從 3~5 秒降到 1 秒內
- **喚醒詞**：加 `openwakeword`，不用按 Enter，喊「嘿小魚」就醒
- **常駐服務**：包成 launchd / systemd，開機自動跑
- **更多工具**：行事曆、Gmail、智慧家電、查股價
