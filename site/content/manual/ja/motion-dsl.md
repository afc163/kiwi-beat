# モーション DSL 仕様

KiwiBeat の動きの元データを定義します。依頼、コンテキスト、再生形式は別のファイルです。

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [モーション DSL 入門](../dsl-guide/) · [ギフトの動きを編集](../edit-motion/)

KiwiBeat 0.1.0、`@galacean/dsl-ir` 1.0.0 が対象です。`?` は任意、他は必須。`[1..]` は空でない配列です。有限数を使い、未定義の項目は追加しません。

## コンポジション · meta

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

画面サイズを依頼に合わせます。時間は秒、fps は小数も可。背景は省略または null。色は #RGB、#RRGGBB、#RRGGBBAA です。

## レイヤー · Layer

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

ID は全体で一意。説明は自身と子を含む全体の両方が必要です。表示範囲の既定は全編です。画像の幅と高さは正、グループは文字列 `"null"` です。

子を `children` に入れ、`parent` を親 ID に合わせます。循環や未定義の参照は禁止です。

## 座標、変形、不透明度

左上原点、右と下が正。位置は親座標での固定アンカーの位置です。初期 z が大きいほど手前です。

回転は度、原寸は [1,1,1]。不透明度は子ごとに設定します。

## プロパティとキーフレーム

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

静止値とアニメーションは排他です。`0 ≤ t0 < t1 ≤ duration` とし、前後の時間と値を一致させます。

ベジェ曲線の x は 0〜1。位置のみ `out` を始点、`in` を終点からの差分で指定できます。

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

不透明度の固定値は数値、アニメーションの端点は要素数 1 の配列です。

## 画像素材 · Asset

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

入力ごとに `ctx/context.json` → `layers[].slot_url` をそのままコピーし、縦横比を保ちます。

静的 SVG には名前空間、寸法、viewBox を指定します。スクリプト、外部参照、動画は禁止です。

## テキスト · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

文字の位置は先頭行のベースライン上の揃え位置です。`check` は平坦な項目を `text` にまとめ `line_height` を削除します。両形式を混ぜません。

## パーティクル · ParticleLayer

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

`ctx/context.json` から最上位へコピーします。位置は中心です。`shape` は読み取り専用で `particle_contract.writable` に従います。

0 は固定値、4 は乱数範囲で min ≤ max。寿命は正、発生率は 0 以上です。

開始からの秒数を指定します。cycles が 1 なら単発、0 または省略で終了まで繰り返します。繰り返し間隔は正で、最後の発生は終了前です。

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

上の例は 20 個ずつ 3 回放出します。

## 完全な例

`title.json` の検証結果です。1 秒で 48 px 上がり、次の 1 秒で戻ります。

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

## 検証と診断

インストール後、リポジトリのルートからローカルの Schema で構造を検証します。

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

次に `check` で ID、親子関係、時間の連続性、素材、粒子の制限を確認します。

[モーション DSL 入門](../dsl-guide/)の手順で `title.json` を実行し、入力と `out/title/final.json` を比較します。`out/title/preview/index.html` で再生します。

- `position.animation[1].t` を `[1, 3]` にすると構造上は有効ですが、全長の 2 秒を超えるため `check` は `MODEL_RESULT_INVALID` を返します。`[1, 2]` に戻してください。
- 後半の始点の y だけを 175 にすると位置が飛びます。30 fps のこの例では `check` が 1 フレームの補間を挿入します。前半の終点と後半の始点を一緒に変えてください。

[CLI リファレンス](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
