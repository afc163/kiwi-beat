# 빠른 시작

## 로컬 설치

Python 3.9 이상과 Node.js 20.19 이상이 필요합니다. 가상 환경을 권장합니다. 이후 명령은 저장소 루트에서 실행하세요.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## 축하 선물

기본 선물 이미지로 4초 반복 영상을 만듭니다. `prepare` 가 레이어를 측정하고 `make_raw.py` 가 모델 대신 DSL을 작성하므로 API 키가 필요 없습니다.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

`out/celebration-gift/preview/index.html` 을 열고 두 플레이어에서 착지 순간의 빛을 비교하세요. 편집용으로 `final.json` 과 `ctx/` 를 보관하세요.

[예제 실행](../examples/) · [이미지 분리](../layers/) · [생성 및 편집](../generation/) · [선물 상자 애니메이션 편집](../edit-motion/) · [CLI 참조](../cli/)
