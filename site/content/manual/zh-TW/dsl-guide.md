# 動效 DSL 入門

KiwiBeat 用動效 DSL（領域專用語言）讓 AI 和人共同編輯一份原始檔。JSON 描述畫布、圖層和屬性隨時間的變化。例如「讓禮盒落地時彈一下」，就能拆成下落、擠壓和回彈三段，分別修改與驗證。

## 從需求到播放

`request.json` 記錄需求和素材路徑。`prepare` 將本次任務的規則寫入 `ctx/system_prompt.md`。模型、Agent 或指令碼依規則產生草稿，`check` 根據任務資料驗證，`convert` 透過 Design Bridge 匯出。

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## 畫布與圖層

### meta

`name` 是名稱。`width` 和 `height` 為畫布像素尺寸，`duration` 以秒計，`fps` 為每秒影格數，`loop` 控制循環。

### layers[]

每層有唯一的 `id`、`name`、`type`、寬高、`description` 和以秒計的 `time_range`。`layer` 透過 `asset` 引用圖片，`text` 儲存文字和樣式，`null` 用於群組。

### parent · children

將子圖層放入群組的 `children`，並將子圖層的 `parent` 設為群組 ID。在 [`celebration-gift`](../getting-started/) 範例中，`cta` 群組讓按鈕底板和標籤一起縮放。

### position · anchor

`position` 是錨點在父層座標系的位置。初始 z 越大，同層級中越靠前。`anchor` 使用局部座標，保持固定。

### rotation · scale · opacity

z 軸旋轉以度計。`scale` 的 `[1, 1, 1]` 表示原始大小。`opacity` 為 0 到 1，每個子圖層需單獨設定。

## 讀懂一段縮放

靜態屬性用 `a: false` 和 `value`。禮盒為 377 × 392 像素，錨點設在底邊中點，擠壓時底部保持固定。

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

動畫屬性使用 `a: true` 和 `animation` 陣列。以下節錄自首頁禮盒 `gift` 的第三段縮放 `gift.scale.animation[2]`。

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` 為起訖秒數。80 毫秒內，禮盒從寬 94%、高 107% 變為寬 108%、高 92%。`easing` 以三次貝茲曲線的兩個控制點決定變化速度。

## 驗證與重用

片段時間應連續，可見時前段的 `end` 要等於後段的 `start`。起訖值相同即可停留。圖片網址沿用 `ctx/context.json` → `layers[].slot_url`，粒子圖層放在最外層，只修改 `particle_contract.writable` 允許的欄位。

保留驗證後的 DSL、`ctx/` 和原始素材，方便日後換圖和局部修改。可將下方的檢查表與驗證器整合到自己的流程。

## 執行完整的 DSL

完成[快速開始](../getting-started/)的安裝即可。打開 [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json)，它只有一個文字圖層。`position.animation` 的 y 座標第一秒從 224 降至 176，標題上移 48 像素，第二秒回到原處。

在儲存庫根目錄執行下列指令，無需圖片或模型金鑰。開啟 `out/title/preview/index.html` 查看兩秒循環。將副本中的兩個 `176` 都改成 `144`，重新驗證與匯出，標題會升得更高。

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[動效 DSL 規範](../motion-dsl/) · [修改禮盒動效](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
