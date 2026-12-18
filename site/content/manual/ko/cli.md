# CLI 참조

| 명령 | 용도 | 주요 인수 | 출력 |
| --- | --- | --- | --- |
| `kiwibeat split` | 이미지 분리 및 요청 생성 | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | 레이어 측정 및 프롬프트 저장 | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | 비전 모델로 레이어 요약 추가 | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | 모델로 DSL 생성 및 검증 | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | 구문, 배치, 레이어 순서와 파티클 확인 | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | JSON 및 미리보기 내보내기 | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | 파티클 프리셋 조회 및 내보내기 | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug`는 중간 파일을 저장합니다. 마지막 시도에서 `check --final`은 일부 오류를 경고로 바꾸므로 `warnings`를 확인하세요.

`check`와 `generate`에서 `--no-bridge`로 Design Bridge 검증을 건너뜁니다. `convert --formats ge`는 Galacean Effects만 내보내고 `--no-preview`는 HTML을 생략합니다.

[이미지 분리](../layers/) · [생성 및 편집](../generation/)

## 레이어 요약

`prepare` 다음에 필요하면 `kiwibeat enrich --context out/celebration-gift/ctx`를 실행하세요. 레이어 이미지를 비전 모델에 보내고 기존 컨텍스트와 프롬프트를 갱신합니다. `summaries`는 성공 건수, `failed`는 실패한 레이어의 인덱스입니다.

## 파티클 프리셋

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show`는 설정을 표시하고 `request`는 요청 템플릿을 만듭니다. `layer_urls`에 이미지를 한 장 이상 추가한 뒤 `prepare`를 실행하세요. `export`는 편집용 장면과 텍스처를 복사합니다.

## 환경 변수

| 용도 | 변수 | 미설정 시 사용 |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| 레이어 요약 | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| 레이어 요약 | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| 레이어 요약 | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| 이미지 분리 (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| 이미지 분리 | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| 용도 | 변수 |
| --- | --- |
| 대체 모델 | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| 모델 요청 (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| 모델 요청 · 기본값 | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| 시간 제한(초) · 기본값 | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## 결과 및 종료 코드

결과는 표준 출력에 JSON으로 표시됩니다. 종료 코드 `0`은 성공, `1`은 실행 실패, `2`는 명령 사용 오류입니다.

먼저 `error_message`를 읽고 `bridge.errors`가 있으면 레이어 ID와 필드 경로를 확인하세요. `model_feedback`은 모델 재시도용 중국어 안내입니다. 스크립트에서는 응답에 포함된 `error_code`, `error_stage`, `retryable`을 사용하세요.

`title.json`의 원본과 마지막 구간의 종료 시점을 3초로 바꾼 파일에 대해 `check`를 실행한 결과의 일부입니다.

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

## 문제 해결

| `error_code` | 확인 사항 |
| --- | --- |
| `INVALID_REQUEST` | 요청 필드, 레이어 ID, 출력 경로를 확인하세요. |
| `IMAGE_RESOURCE_FAILED` | `request.json` 기준의 상대 경로와 원격 URL 접근 여부를 확인하세요. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | 엔드포인트, 키, 모델 이름을 확인하세요. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | `retryable`을 확인하고 잠시 뒤 재시도하세요. |
| `MODEL_RESULT_INVALID` | 초안에서 문제가 된 레이어나 시간 범위를 고친 뒤 `check`를 다시 실행하세요. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false`는 Design Bridge 검증을 건너뛴 상태입니다. Node.js와 `bridge/` 의 의존성을 확인하고 필요하면 `KIWIBEAT_BRIDGE_DIR` 에 절대 경로를 지정하세요.

### Galacean Effects

`convert`는 입력과 같은 폴더의 `context.json`을 찾습니다. 다른 위치는 `--context`로 지정하세요.

`particles.bound`는 연결된 레이어, `particles.unbound`는 소스가 없는 레이어 목록입니다.

파티클은 Galacean Effects에서만 재생됩니다. 연결되지 않은 레이어가 있으면 `skipped.ge`에 내보내기를 건너뛴 이유가 표시됩니다. 사용자 정의 장면은 `--particle-source`로 지정하세요.

선물 예제는 파티클 레이어 4개를 연결합니다. 아래는 `convert` 결과의 첫 항목입니다.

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
