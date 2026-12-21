# Hareket DSL belirtimi

DSL animasyonun kaynak dosyasını tanımlar. İstek, bağlam ve oynatma biçimleri ayrıdır.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [Hareket DSL’sine giriş](../dsl-guide/) · [Hediye animasyonunu düzenleyin](../edit-motion/)

KiwiBeat 0.1.0 ve `@galacean/dsl-ir` 1.0.0 içindir. Yalnız `?` işaretli alanlar isteğe bağlıdır. `[1..]` boş olmayan dizidir. Sonlu sayılar ve tanımlı alanlar kullanın.

## Kompozisyon · meta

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

Tuval boyutlarını istekle eşleştirin. Zaman saniye cinsindendir, fps kesirli olabilir. Arka plan isteğe bağlı veya null. Renkler #RGB, #RRGGBB veya #RRGGBBAA.

## Katmanlar · Layer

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

Kimlik benzersizdir. Katmanı tek başına ve alt katmanlarıyla açıklayın. Varsayılan aralık tüm süredir. Görsel boyutları pozitiftir. Grup türü `"null"` olur.

Alt katmanları `children` içine, ilgili kimliği `parent` alanına yazın. Döngü ve eksik başvuru kullanmayın.

## Dönüşümler ve opaklık

Sol üstten sağa ve aşağı ölçün. Konum sabit çıpayı üst katmana göre yerleştirir. İlk z değeri en yüksek olan önde görünür.

Dönüş dereceyle, özgün ölçek [1,1,1]. Opaklığı her alt katmanda ayarlayın.

## Özellikler ve segmentler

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

Sabit değer veya animasyon seçin. `0 ≤ t0 < t1 ≤ duration` koşulunu sağlayın. Sınır zamanları ve değerleri eşleşmelidir.

Bézier x değerleri 0 ile 1 arasındadır. Yalnızca konum başlangıçtan `out` ve bitişten `in` uzaklıklarını kabul eder.

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

Sabit opaklık sayıdır. Animasyon uçları tek elemanlı dizilerdir.

## Görseller · Asset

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

Her `ctx/context.json` → `layers[].slot_url` değerini aynen kopyalayın ve en boy oranını koruyun.

Ad alanı, boyutlar ve viewBox içeren sabit SVG kullanın. Betik, dış bağlantı ve animasyon eklemeyin.

## Metin stilleri · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

İlk satırın taban çizgisine hizalayın. `check` düz alanları `text` altında toplar ve `line_height` alanını çıkarır. İki biçimi karıştırmayın.

## Parçacıklar · ParticleLayer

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

`ctx/context.json` içinden köke kopyalayın. Konum merkezdir. `shape` salt okunurdur. `particle_contract.writable` sınırlarına uyun.

0 sabit, 4 rastgele aralıktır ve min ≤ max olmalıdır. Ömür pozitif, hız sıfır veya pozitiftir.

Zaman etkinleşmeden itibaren ölçülür. Bir döngü tek seferdir. Sıfır veya eksikse sona kadar tekrarlar. Tekrarlarda aralık pozitif olmalı ve son yayım bitişten önce gerçekleşmelidir.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

Üç kez 20 parçacık çıkar.

## Tam örnek

`title.json` doğrulama sonucu. Başlık 48 piksel yükselip geri döner.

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

## Doğrulama ve tanılama

Kurulumdan sonra depo kökünde yapıyı yerel olarak doğrulayın.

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

`check` ile kimlikleri, hiyerarşiyi, sürekliliği, kaynakları ve parçacık sınırlarını doğrulayın.

[Hareket DSL’sine giriş](../dsl-guide/) bölümündeki `title.json` komutlarını çalıştırın. `out/title/final.json` ile girdiyi karşılaştırın ve `out/title/preview/index.html` dosyasını açın.

- `position.animation[1].t` için `[1, 3]` şemaya uyar ancak 2 saniyelik süreyi aşar. `check` komutu `MODEL_RESULT_INVALID` döndürür. Değeri `[1, 2]` yapın.
- Yalnızca ikinci bölümün başlangıç y değerini 175 yapmak sıçramaya yol açar. 30 fps’de `check` bir geçiş karesi ekler. Birleşen iki değeri birlikte değiştirin.

[CLI kılavuzu](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
