# 선물 상자 애니메이션 편집

착지 시 압축 정도만 바꾸고 타이밍, 버튼, 파티클을 유지합니다. 모델 키는 필요 없습니다.

[빠른 시작](../getting-started/)의 선물 예제를 실행하세요. 저장소 루트에서 `out/celebration-gift/raw.json` 파일을 읽고 복사본을 만듭니다.

## 공유 키프레임 수정

0.45초에 착지하고 0.53초에 눌렸다가 0.63초에 튀어 오릅니다. 0.53초의 `end`와 다음 `start`를 모두 `[1.20, 0.80, 1]`로 설정합니다. 아래 그림은 크기 변화만 보여 줍니다. 점선은 원본 크기, 마름모는 앵커입니다.

![0.53초에 바닥 중앙을 고정하고 압축률을 8%에서 20%로 변경](./gift-scale.webp)

```bash
python - <<'PY'
import json
from pathlib import Path

out = Path("out/celebration-gift")
dsl = json.loads((out / "raw.json").read_text(encoding="utf-8"))
gift = next(layer for layer in dsl["layers"] if layer["id"] == "gift")
segments = gift["scale"]["animation"]
landing, rebound = segments[2:4]
assert landing["t"][1] == rebound["t"][0] == 0.53
landing["end"] = rebound["start"] = [1.20, 0.80, 1]
(out / "squash.json").write_text(json.dumps(dsl, indent=2), encoding="utf-8")
PY
```

## 검증 및 내보내기

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

`ok`와 `bridge.checked`가 모두 `true`인지 확인하세요. 실패하면 공유 키프레임 양쪽의 시간과 배율을 비교하세요. 자세한 내용은 [CLI 참조](../cli/)를 참고하세요.

## 미리보기 비교

`out/celebration-gift/preview/index.html` 파일과 `out/celebration-gift/edited-preview/index.html` 파일을 비교합니다. 더 납작해진 상자가 0.63초에 원본과 같은 크기로 돌아옵니다. 전체 길이는 4초입니다.

[모션 DSL 명세](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
