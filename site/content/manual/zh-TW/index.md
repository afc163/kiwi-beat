## KiwiBeat

用 AI 將文字、圖片或分層素材製成可編輯的動畫。想讓按鈕晚半秒出現？只要移動按鈕圖層的關鍵影格，其他圖層的節奏就能維持不變。

> **讓禮盒落地回彈**
>
> 範例指令碼 `make_raw.py` 在本機產生 4 秒循環動畫。開啟預覽，查看禮盒回彈、星光綻放和彩紙飄落的效果。
>
> Python 3.9+ · Node.js 20.19+ · 無需模型金鑰
>
> [快速開始](./getting-started/) [查看所有範例](./examples/)

## 從手邊的素材開始

- [用文字產生動畫](./generation/) 告訴 Agent 你想要的動作，例如「讓標題緩緩上移，再彈回原位」。
- [拆分一張海報](./layers/#ming-gemini) 用 Ming 或 Gemini 將背景、商品和按鈕拆成獨立圖層。
- [匯入現有圖層](./layers/) 由下至上列出圖片，指定每一層在畫布上的位置和尺寸。
- [只改一個關鍵影格](./edit-motion/) 將禮盒落地時的壓縮量從 8% 調到 20%，保持回彈時間不變。

## 選擇工作流程

| 誰來撰寫 DSL？ | 步驟 |
| --- | --- |
| 自行撰寫，或交給 Agent 或本機指令碼（如 `make_raw.py`）。CLI 無須模型金鑰。 | `prepare` → 撰寫草稿 → `check` → `convert` |
| 由 CLI 呼叫模型撰寫。需設定端點、金鑰與模型名稱。 | `generate` → `convert` |

## 保留原始檔，繼續編輯

禮盒範例會將結果寫入 `out/celebration-gift/`。`final.json` 是可編輯的動畫原始檔（DSL），`ctx/` 保存驗證及綁定粒子所需的資訊。請將兩者和原始素材一起保存。

- [動效 DSL 入門](./dsl-guide/) 修改 `title.json` 中的兩個數值，讓標題升得更高。
- [動效 DSL 規範](./motion-dsl/) 查詢圖層和關鍵影格的欄位定義，下載 JSON Schema。
- [CLI 參考](./cli/) 查詢驗證與匯出指令，找出發生錯誤的圖層和欄位。

## 預覽與匯出

開啟輸出目錄中的 `preview/index.html`，切換播放器來比較同一段動畫。

- **Lottie** 播放一般圖層，可看到禮盒回彈和按鈕出現。
- **Galacean Effects** 還能播放粒子，可看到彩紙和星光。

[Design Bridge](https://galacean.github.io/design-bridge/zh-TW/manual/kiwi-beat/) · [GitHub](https://github.com/galacean/kiwi-beat)
