# 생성 및 편집

## Agent Skill

[한 문장으로 스킬을 설치하고 픽셀 아트 스포츠카 애니메이션 미리 보기](../getting-started/)

`skills/kiwi-beat` 를 아래 경로에 복사하거나 연결하세요. 코딩 에이전트가 DSL을 작성합니다. 로컬 CLI는 컨텍스트 준비, 검증, 미리보기 내보내기만 담당하므로 별도의 모델 키가 필요 없습니다.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> KiwiBeat로 선물이 착지 후 튀어 오르는 4초 루프를 만들어 줘. 뒤에서 색종이가 떨어지고 마지막에 버튼이 나타나게 한 뒤 미리보기를 내보내 줘.

[이미지 분리](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

OpenAI 호환 모델을 사용하려면 셸에서 다음 환경 변수를 설정하세요. 키는 환경 변수로만 전달합니다. 아래 예제는 텍스트로 배너를 만듭니다.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## 이미지 교체 및 재생 시간 변경

먼저 [빠른 시작](../getting-started/)의 선물 예제를 실행하세요. 두 요청 모두 `base_dsl`에 `out/celebration-gift/final.json` 경로를 사용합니다.

`replacement_assets`로 `gift` 이미지를 교체하고 `meta_overrides`로 전체 길이를 3초로 바꿉니다. `edit_instruction`이 없어 `prepare`가 `code_only: true`를 반환하므로 `check`에서 `--input`을 생략하세요.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## 지정한 레이어만 조정

`target_layers`로 대상을 `gift`로 제한합니다. 스크립트가 `edit_instruction`에 따라 큰 이미지가 원래 공간에 맞도록 배율을 조정합니다. `meta_overrides`로 전체 길이를 5초로 늘립니다.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [CLI 참조](../cli/)
