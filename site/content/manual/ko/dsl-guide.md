# 모션 DSL 기초

KiwiBeat의 모션 DSL(도메인 특화 언어)은 AI와 사람이 함께 편집하는 JSON 원본입니다. 캔버스, 레이어, 시간에 따른 변화를 기록해 낙하, 압축, 반동을 따로 조정할 수 있습니다.

## 요청에서 재생까지

`prepare`는 `request.json`에 따라 규칙을 `ctx/system_prompt.md`에 씁니다. 모델이나 스크립트가 만든 초안을 `check`로 검증하고 `convert`로 Design Bridge를 통해 내보냅니다.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## 캔버스와 레이어

### meta

이름, 너비와 높이(px), `duration`(초), `fps`(초당 프레임), `loop`(반복)를 지정합니다.

### layers[]

고유 `id`, 이름, 크기, 설명, `time_range`(초)가 필요합니다. `layer`는 이미지, `text`는 글자, `null`은 그룹입니다.

### parent · children

그룹의 `children`에 자식을 넣고 자식의 `parent`에 그룹 ID를 적습니다. [`celebration-gift`](../getting-started/) 예제에서 `cta` 그룹은 버튼과 레이블의 크기를 함께 조절합니다.

### position · anchor

부모 좌표계에서 앵커 위치를 정합니다. 초기 z가 클수록 같은 그룹 안에서 앞에 표시됩니다. 앵커는 로컬 좌표로 고정합니다.

### rotation · scale · opacity

회전 단위는 도이며 `[1, 1, 1]`은 원본 크기입니다. 불투명도는 자식마다 0에서 1 사이로 지정합니다.

## 크기 변환 구간 읽기

고정 속성은 `a: false`와 `value`를 사용합니다. 377 × 392 px 상자의 아래쪽 중앙을 고정합니다.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

움직이는 속성은 `a: true`와 `animation` 배열을 사용합니다. 홈페이지의 `gift`에서 `gift.scale.animation[2]`를 발췌했습니다.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t`는 시작과 끝을 초로 표시합니다. 80 ms 동안 너비는 94%에서 108%, 높이는 107%에서 92%로 바뀝니다. `easing`은 3차 베지어 곡선의 제어점입니다.

## 검증 및 재사용

구간을 연속으로 배치하고 보이는 동안 앞 구간의 `end`와 다음 `start`를 맞추세요. 이미지 URL은 `ctx/context.json` → `layers[].slot_url`에서 복사하고 최상위 파티클은 `particle_contract.writable` 범위에서 수정하세요.

후속 작업을 위해 검증된 DSL과 `ctx/`, 원본을 보관하세요. 아래 검사기를 작업 과정에 통합할 수 있습니다.

## 완전한 DSL 파일 실행

[빠른 시작](../getting-started/)의 설치를 마친 뒤 텍스트 레이어 하나로 된 [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json)을 여세요. `position.animation`의 y가 224에서 176으로 바뀌며 1초 동안 48픽셀 올라갔다가 다음 1초에 돌아옵니다.

이미지나 모델 키 없이 저장소 루트에서 실행하고 `out/title/preview/index.html`를 여세요. 복사본에서 두 `176`을 모두 `144`로 바꿔 검증하고 내보내면 더 높이 올라갑니다.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[모션 DSL 명세](../motion-dsl/) · [선물 상자 애니메이션 편집](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
