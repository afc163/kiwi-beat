# 動效 DSL 規範

KiwiBeat 動效 DSL 用 JSON 描述一段動畫的畫布、圖層和變化過程。產生器依照這份協議寫出 `raw.json`，編輯器可以繼續修改 `kiwibeat check` 輸出的 `final.json`。兩份檔案共用下列欄位定義。

`request.json` 記錄創作要求，`ctx/` 儲存素材和限制。匯出時，`convert` 將動效原始檔轉換為 Lottie 和 Galacean Effects 各自的播放格式。

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [動效 DSL 入門](../dsl-guide/) · [修改禮盒動效](../edit-motion/)

本文以 KiwiBeat 0.1.0、`@galacean/dsl-ir` 1.0.0 為基準。欄位後的 `?` 表示可選，其餘必填。`[1..]` 表示非空陣列。數字必須有限，單位為像素、秒和度。Schema 面向新寫入的檔案，拒絕未宣告欄位。相容舊檔案時，CLI 還可能補齊或修正部分資料。不要給動效物件額外新增 `version` 或 `$schema`。

## 合成與畫布 · meta

```text
Composition
  meta            Meta
  layers          (Layer | ParticleLayer)[1..]

Meta
  name            string
  width, height   number > 0  (px)
  duration        number > 0  (s)
  fps             number > 0  (frames/s)
  loop            boolean
  background_color?  Hex | null
```

根物件只含 `meta` 與 `layers`。`width`、`height` 要與請求畫布一致，`fps` 可為正小數。`loop` 控制迴圈。`background_color` 可省略或寫 `null`，表示未指定背景色。`Hex` 接受 `#RGB`、`#RRGGBB`、`#RRGGBBAA`。時間始終用秒，轉換器再按 `fps` 換算影格。

## 一般圖層 · Layer

```text
id                string
name              string
type              "layer" | "text" | "null"
width, height     number >= 0  (px)
description
  self            string
  composite       string
parent?           string | null
children?         Layer[]
time_range?       [start, end]  (s)
position          Property<Vec3>
anchor            Static<Vec3>
rotation          Property<Vec3>
scale             Property<Vec3>
opacity           Property<Unit>

"layer"           + asset: Asset
"text"            + text: TextFields
"null"            —
```

每層用全樹唯一、非空白的 `id` 供引用和定向編輯，`name` 僅供顯示。`description` 是必填物件，`self` 描述自身，`composite` 描述包含子層的整體。`time_range` 表示顯示區間，滿足 `0 ≤ start ≤ end ≤ duration`，省略時覆蓋全片。零時長沒有可見區間。

按 `type` 選擇內容。圖片層 `"layer"` 必須有 `asset`，寬高都大於零。文字層 `"text"` 有 `text` 塊。組 `"null"` 是字串，不是 JSON 空值，組本身不繪製內容。三者都能包含一般子圖層。粒子層的欄位單獨定義。

根層的 `parent` 可省略或為 `null`。新建編組時將子層放入 `children`，同時讓子層的 `parent` 指向組 ID。若兩者都存在，必須一致。引用不能懸空或成環。空子層陣列可以省略。

## 座標、變換與透明度

畫布原點在左上，x 向右、y 向下。`position` 是錨點在父座標系內的位置，根層使用畫布座標。同級初始 z 越大越靠前，組的 z 決定整個子樹與其他組的前後關係。排序時給不同層設定不同的 z，不要靠陣列順序或動畫改變層序。

`anchor` 是圖層內的固定支點。對於未旋轉、原尺寸的圖片，左上角等於 `position.xy − anchor.xy`。例如寬 100、高 80 的圖片，以 `[50, 40, 0]` 為錨點，放到 `[320, 180, 1]` 時左上角是 `(270, 140)`。

`rotation` 是三軸角度，平面旋轉用 `[0, 0, angle]`。`scale` 是三軸倍率，`[1, 1, 1]` 表示原尺寸。`opacity` 為 0 時透明，為 1 時不透明。子層繼承父層的位移、縮放和旋轉。需要整組淡出時，為每個可見子層設定透明度。

## 屬性與關鍵影格 · Segment

```text
Unit             number in [0, 1]
Vec3             [number, number, number]
Static<T>        { a: false, value: T }
Property<T>      Static<T> | { a: true, animation: Segment[1..] }

Segment
  t              [startTime, endTime]  (s)
  start, end     Vec3 | [Unit]
  easing         [x1, y1, x2, y2]
  out?, in?      Vec3  (position)
```

`a` 是布林開關。為 `false` 時只給 `value`，為 `true` 時只給非空的 `animation`。同一屬性各段的 `t` 使用合成時間軸，滿足 `0 ≤ t0 < t1 ≤ duration`。後一段的起始時刻和值要等於前一段的結束時刻和值。保持不動也寫一段，讓 `start` 與 `end` 相同。

`easing` 是時間三次貝茲曲線，兩個 x 均在 [0, 1]，y 可超出此範圍。`[0, 0, 1, 1]` 表示線性。只有 `position` 允許空間切向量，`out` 相對起點、`in` 相對終點，二者與 `easing` 作用不同。

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

上例是透明度軌道。0.25 秒從透明變為不透明，保持到第 2 秒。注意靜態透明度的 `value` 是數字，動畫端點必須是單元素陣列。位移、縮放、旋轉的端點都要寫三個數字，`anchor` 只能是靜態值。

## 圖片素材 · Asset

```text
source = "user"
  url             string
  prompt          ""
  format?         ""

source = "llm_svg"
  format          "svg"
  svg             string
  prompt          string
  url?            "" | URL
```

`user` 引用使用者圖片。將 `ctx/context.json` 中的 `layers[].slot_url` 原樣寫入 `url`，每次輸入都對應一層。使用絕對 URL、`file:///` 或 Data URL。`prompt` 為空字串，`format` 省略或為空。保留源圖比例與請求指定的層序。

`llm_svg` 存放內聯靜態圖形。`prompt` 說明畫面內容，`svg` 提供單個完整 SVG，寫明名稱空間、寬高和從 `0 0` 開始的 `viewBox`。建議 `url` 留空，避免轉換器優先採用外部資源。禁止指令碼、事件、外鏈和 SVG 動畫。用 DSL 變換表達運動。

## 文字樣式 · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

`content` 是文字，`font` 是播放裝置上的字型名，`size` 是字號，`letter_spacing` 是額外字距，可為負。`align` 決定第一行基線上哪個點與 `position` 對齊。居中時 x 表示文字中心。

推薦寫入 `layer.text`。CLI 也接受將這組欄位直接寫在圖層上的草稿，`check` 會將其收進 `text`。不要混用兩種寫法。CLI 以已有的巢狀物件為準，移除 `line_height`，Schema 直接拒絕混寫和此欄位。

## 粒子圖層 · ParticleLayer

```text
id, name          string
type              "particle"
width, height     number > 0  (px)
description       { self: string, composite: string }
position          Static<Vec3>
particle.shape    object
particle.options
  maxCount        integer in [1, 16384]
  startLifetime   Expression  (s, > 0)
particle.emission
  rateOverTime    Expression  (/s, >= 0)
  bursts?         Burst[]

Expression        [0, n] | [4, [min, max]]
Burst
  time            number >= 0  (s)
  count           integer >= 0
  cycles?         integer >= 0
  interval?       number >= 0  (s)
```

新建粒子層時，從 `ctx/context.json` 的 `particle_effects[].particle_layers` 整層複製到頂層。`position` 表示粒子框中心與層序。保留寬高比。不要補普通層的 `asset`、`children`、`time_range` 或動畫變換。

`particle.shape` 是由源場景提供的唯讀物件，內部結構由發射器決定。Schema 只檢查它是物件。`id`、`name`、`type`、`description` 和 `shape` 保持原值。以本次 `particle_contract.writable` 及其上下界為準。

`maxCount` 是同時存活的粒子上限，實際預算可能低於播放器上限。`startLifetime` 是生命週期，`rateOverTime` 是每秒發射量。`[0, n]` 表示常量，`[4, [min, max]]` 表示隨機範圍，要求 `min ≤ max`。壽命必須為正，發射率允許為零。

`time` 從粒子層啟用起算，`count` 是每輪數量。`cycles` 為 1 時只發射一次，省略或為 0 時重複至圖層結束。重複時必須給出正的 `interval`。有限輪次的最後一次發射需滿足 `time + (cycles − 1) × interval < 圖層時長`。

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

上例只展示 `emission`。在 0.45、0.95 和 1.45 秒各發射 20 個粒子。

## 完整範例

下面是儲存庫中 [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json) 經 `check` 規範化後的完整檔案。一秒上移 48 像素，一秒返回。可以直接儲存為 JSON。

```json
{
  "meta": {
    "name": "Floating title", "width": 640, "height": 360,
    "duration": 2, "fps": 30, "loop": true
  },
  "layers": [{
    "id": "title", "name": "KiwiBeat", "type": "text",
    "parent": null, "children": [],
    "width": 320, "height": 80, "time_range": [0, 2],
    "description": {
      "self": "Green KiwiBeat title",
      "composite": "Green KiwiBeat title"
    },
    "text": {
      "content": "KiwiBeat", "font": "AlibabaPuHuiTi", "size": 64,
      "color": "#609321", "align": "center"
    },
    "anchor": { "a": false, "value": [0, 0, 0] },
    "position": {
      "a": true,
      "animation": [
        {
          "t": [0, 1], "start": [320, 224, 0], "end": [320, 176, 0],
          "easing": [0.45, 0, 0.55, 1]
        },
        {
          "t": [1, 2], "start": [320, 176, 0], "end": [320, 224, 0],
          "easing": [0.45, 0, 0.55, 1]
        }
      ]
    },
    "rotation": { "a": false, "value": [0, 0, 0] },
    "scale": { "a": false, "value": [1, 1, 1] },
    "opacity": { "a": false, "value": 1 }
  }]
}
```

## 驗證檔案與定位錯誤

安裝專案後，在儲存庫根目錄執行以下命令。第一步只驗證檔案結構，可離線使用本地 Schema。成功時沒有輸出。若看到 `ValidationError`，根據報錯路徑檢查欄位型別、陣列長度及分支。

```bash
python -m pip install "jsonschema>=4.18"
python - <<'PY'
import json
from pathlib import Path
from jsonschema import Draft202012Validator

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

schema = read("site/public/schemas/motion-dsl.schema.json")
Draft202012Validator(schema).validate(read("examples/motion-dsl/title.json"))
PY
```

第二步執行 KiwiBeat。`check` 負責跨欄位和上下文約束，例如 ID 唯一性、時間連續性、資源對應、圖層關係、畫布尺寸以及粒子預算。生成流程還要求至少有一條動畫軌道或一個粒子層。編輯已有檔案時，`target_layers` 和可編輯範圍由請求及上下文限定。

依照[動效 DSL 入門](../dsl-guide/)中的指令執行 `title.json`，將 `out/title/final.json` 與輸入比對，再開啟 `out/title/preview/index.html` 預覽。

- 將 `position.animation[1].t` 改為 `[1, 3]` 能通過結構驗證，但超過 2 秒總時長。`check` 會傳回 `MODEL_RESULT_INVALID`。請改回 `[1, 2]`。
- 只將第二段起點的 y 改為 175 會造成跳動。此例為 30 fps，`check` 會插入一個影格作為過渡。請同時修改前段終點與後段起點以保持連貫。

[CLI 參考](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
