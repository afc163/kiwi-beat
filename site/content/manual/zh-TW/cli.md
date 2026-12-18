# CLI 參考

| 指令 | 用途 | 主要參數 | 輸出 |
| --- | --- | --- | --- |
| `kiwibeat split` | 分解圖片並建立請求 | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | 測量圖層並儲存提示 | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | 用視覺模型補充摘要 | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | 呼叫模型生成並驗證 DSL | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | 檢查語法、版面、層序和粒子 | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | 匯出 JSON 和預覽 | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | 列出或匯出粒子預設 | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` 儲存中間檔案。最後一次驗證時，`check --final` 會將部分錯誤降為警告，請檢查 `warnings`。

`check` 和 `generate` 可用 `--no-bridge` 略過 Design Bridge 驗證。`convert --formats ge` 只匯出 Galacean Effects，`--no-preview` 省略 HTML 預覽頁。

[圖片分層](../layers/) · [產生與編輯動畫](../generation/)

## 圖層摘要

執行 `prepare` 後，可選用 `kiwibeat enrich --context out/celebration-gift/ctx`。此指令將圖層圖片傳給視覺模型，直接更新上下文與提示詞。`summaries` 是成功數量，`failed` 列出失敗的圖層索引。

## 粒子預設

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` 顯示設定，`request` 建立請求範本。請先在 `layer_urls` 加入至少一張圖片再執行 `prepare`。`export` 複製場景與紋理以供編輯。

## 環境變數

| 用途 | 變數 | 未設定時使用 |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| 圖層摘要 | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| 圖層摘要 | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| 圖層摘要 | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| 圖片分層 (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| 圖片分層 | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| 用途 | 變數 |
| --- | --- |
| 備用模型 | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| 模型請求 (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| 模型請求 · 預設值 | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| 逾時設定（秒） · 預設值 | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## 結果與結束代碼

指令將 JSON 寫入標準輸出。結束代碼 `0` 表示成功，`1` 表示執行失敗，`2` 表示指令用法有誤。

先看 `error_message`。若有 `bridge.errors`，依圖層 ID 和欄位路徑定位。`model_feedback` 是供模型重試的中文提示。指令碼可依傳回的 `error_code`、`error_stage` 和 `retryable` 判斷如何處理。

以下節錄 `check` 驗證 `title.json` 的兩次結果。第一次使用原檔，第二次將最後一段的結束時間改為 3 秒。

```json
{"ok": true, "pipeline": "text_only", "warnings": [], "bridge": {"checked": true, "warnings": []}}
```

```json
{
  "ok": false,
  "error_code": "MODEL_RESULT_INVALID",
  "error_stage": "result_validation",
  "retryable": true,
  "error_message": "layer title position.animation[1].t=[1, 3] is outside [0,2]",
  "model_feedback": "图层 title 的 position.animation[1].t=[1, 3] 超出 [0,2]"
}
```

## 疑難排解

| `error_code` | 檢查項目 |
| --- | --- |
| `INVALID_REQUEST` | 檢查請求欄位、圖層 ID 和輸出路徑。 |
| `IMAGE_RESOURCE_FAILED` | 以 `request.json` 所在目錄為準核對本機路徑，確認遠端網址可存取。 |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | 核對端點、金鑰和模型名稱。 |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | 查看 `retryable`，稍後再試。 |
| `MODEL_RESULT_INVALID` | 在草稿中修正出錯的圖層或時間區段，重新執行 `check`。 |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` 表示略過 Design Bridge 驗證。檢查 Node.js 和 `bridge/` 的依賴，必要時將 `KIWIBEAT_BRIDGE_DIR` 設為該目錄的絕對路徑。

### Galacean Effects

`convert` 預設讀取輸入檔同目錄的 `context.json`。若上下文位於其他目錄，請用 `--context` 指定。

`particles.bound` 列出已繫結的粒子圖層，`particles.unbound` 列出缺少來源的圖層。

只有 Galacean Effects 能播放粒子。有圖層未繫結時，`skipped.ge` 會說明略過匯出的原因。自訂場景用 `--particle-source` 指定。

禮盒範例繫結了 4 個粒子圖層。以下節錄 `convert` 傳回的第一筆繫結紀錄。

```json
{
  "ok": true,
  "skipped": {},
  "particles": {
    "bound": [{
      "layer": "kb_confetti_ribbons",
      "source": "preset confetti",
      "origin": "context",
      "ge_item": "kb-confetti-item-ribbons"
    }],
    "unbound": []
  }
}
```

[error-codes.md](https://github.com/galacean/kiwi-beat/blob/main/docs/error-codes.md) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md)
