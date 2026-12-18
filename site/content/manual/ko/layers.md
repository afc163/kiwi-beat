# 이미지 분리

## `request.json`

아래 예제를 `examples/particles/celebration-gift/short.json`로 저장하세요. 이미지 경로는 요청 파일 기준이므로 다른 위치에 저장하면 `layer_urls`를 수정하세요.

```json
{
  "text": "Drop the gift onto the stage and add a sparkle.",
  "canvas_size": [864, 1152],
  "layer_urls": ["layers/00-background.jpg", "layers/01-foreground.png"],
  "layer_positions": [[0, 0, 864, 1152], [243, 365, 377, 392]],
  "preserve_layer_order": true,
  "duration_hint": 4,
  "particle_effects": [{"preset": "sparkle_burst"}]
}
```

```bash
kiwibeat prepare --request examples/particles/celebration-gift/short.json --out out/short/ctx
```

| 필드 | 의미 |
| --- | --- |
| `text` | 동작 설명. 생성할 때 필수입니다. |
| `canvas_size` | 캔버스 [너비, 높이] (px). |
| `layer_urls` | 이미지 경로나 URL을 맨 아래 레이어부터 나열합니다. |
| `layer_positions` | 이미지 순서대로 왼쪽 위를 기준으로 [x, y, 너비, 높이]를 픽셀 단위로 지정합니다. `null`이면 자동 배치합니다. |
| `preserve_layer_order` | 기본값은 입력 순서 유지입니다. URL이 중복되면 순서를 검사하지 않습니다. |
| `particle_effects` | 프리셋 또는 사용자 정의 효과. 캔버스 크기와 이미지 한 장 이상이 필요합니다. |
| `duration_hint` | 권장 재생 시간(초). |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

첫 명령으로 원본 크기의 투명 레이어를 복원합니다. `--from-layers` 로 오프라인에서 잘라 `out/split/request.json` 을 생성합니다.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

단일 이미지는 `kiwibeat split --image poster.png --provider ming --out out/split` 또는 `--provider gemini` 를 사용하세요. `KIWIBEAT_SPLIT_API_KEY` 가 필요하며 제공업체로 이미지가 전송되고 요금이 부과될 수 있습니다.

[CLI 참조](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [생성 및 편집](../generation/)
