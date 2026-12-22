# 모션 DSL 명세

KiwiBeat 애니메이션 원본의 구조입니다. 요청, 컨텍스트, 재생 파일은 별도 형식입니다.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [모션 DSL 기초](../dsl-guide/) · [선물 상자 애니메이션 편집](../edit-motion/)

KiwiBeat 0.1.0 및 `@galacean/dsl-ir` 1.0.0 기준입니다. `?`는 선택, 나머지는 필수입니다. `[1..]`는 비어 있지 않은 배열입니다. 유한한 수와 선언된 필드만 사용하세요.

## 컴포지션 · meta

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

요청과 같은 캔버스 크기를 사용합니다. 시간 단위는 초이며 소수 fps를 허용합니다. 배경은 생략하거나 null로 지정하고 색상은 #RGB, #RRGGBB, #RRGGBBAA를 씁니다.

## 레이어 · Layer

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

ID는 전체에서 고유해야 합니다. 자체 설명과 하위 항목을 합친 설명이 필요합니다. 기본 범위는 전체 시간입니다. 이미지는 크기가 양수이고 그룹은 문자열 `"null"`입니다.

자식을 `children`에 넣고 `parent`를 부모 ID에 맞추세요. 순환이나 없는 ID는 허용하지 않습니다.

## 좌표, 변형 및 불투명도

왼쪽 위에서 오른쪽과 아래로 좌표가 증가합니다. 부모 좌표에서 고정 앵커 위치를 정합니다. 초기 z가 클수록 앞에 옵니다.

회전은 도 단위이고 [1,1,1]은 원본 크기입니다. 자식마다 불투명도를 설정합니다.

## 속성과 키프레임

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

고정값과 애니메이션 중 하나만 사용합니다. `0 ≤ t0 < t1 ≤ duration`을 지키고 이전 구간과 시간 및 값을 맞추세요.

베지어 곡선의 x는 0에서 1 사이입니다. 위치만 시작점 기준 `out`과 끝점 기준 `in`을 허용합니다.

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

고정 불투명도는 숫자, 애니메이션의 양 끝값은 원소가 하나인 배열입니다.

## 이미지 · Asset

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

입력마다 `ctx/context.json` → `layers[].slot_url`을 그대로 복사하고 비율을 유지합니다.

정적 SVG에 네임스페이스, 크기, viewBox를 지정합니다. 스크립트와 외부 참조, 자체 애니메이션을 제외하세요.

## 텍스트 스타일 · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

첫 줄의 기준선에 정렬합니다. `check`는 평면 필드를 `text`로 묶고 `line_height`를 제거합니다. 두 형식을 혼용하지 마세요.

## 파티클 · ParticleLayer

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

`ctx/context.json`에서 최상위로 복사합니다. 위치는 중앙입니다. `shape`는 읽기 전용이며 `particle_contract.writable`을 따르세요.

0은 상수, 4는 임의 범위입니다. min ≤ max이며 수명은 양수, 발생률은 0 이상입니다.

활성화 이후 시간입니다. cycles가 1이면 한 번, 0이거나 생략하면 끝까지 반복합니다. 반복 간격은 양수이며 마지막 발생은 종료 전입니다.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

20개씩 세 번 발생합니다.

## 전체 예제

`title.json`의 검증 결과입니다. 1초에 48픽셀 올라가고 다음 1초에 돌아옵니다.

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

## 검증 및 진단

설치 후 저장소 루트에서 로컬 Schema로 구조를 확인합니다.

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

`check`로 ID, 계층, 시간 연속성, 자산, 파티클 제한을 검사합니다.

[모션 DSL 기초](../dsl-guide/)의 명령으로 `title.json`을 실행하세요. `out/title/final.json`을 입력과 비교하고 `out/title/preview/index.html`을 여세요.

- `position.animation[1].t`를 `[1, 3]`으로 바꾸면 스키마를 통과해도 전체 길이인 2초를 넘으므로 `check`가 `MODEL_RESULT_INVALID`를 반환합니다. `[1, 2]`로 되돌리세요.
- 두 번째 구간의 시작 y만 175로 바꾸면 위치가 튑니다. 이 30 fps 예제에서는 `check`가 한 프레임의 전환을 삽입합니다. 앞 구간의 끝과 다음 구간의 시작을 함께 수정하세요.

[CLI 참조](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
