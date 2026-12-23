# 빠른 시작

## 한 문장으로 스킬 설치부터 애니메이션 제작까지

Codex나 Claude Code처럼 인터넷에 접속하고 로컬 명령을 실행할 수 있는 코딩 에이전트에게 아래 문장을 보내세요. 이미지나 별도의 API 키를 준비할 필요가 없습니다.

```plaintext
https://github.com/galacean/kiwi-beat 저장소를 복제해서 kiwi-beat 스킬과 CLI, 변환 브리지를 설치하고, examples/neon-drive 예제를 실행해 픽셀 아트 스포츠카가 밤거리를 질주하는 4초짜리 반복 애니메이션을 만든 뒤 검증하고 미리보기를 열어 파일 경로를 알려 줘.
```

미리보기가 자동으로 열리지 않으면 에이전트가 알려 준 경로의 `preview/index.html`을 브라우저에서 여세요.

![네온빛 픽셀 아트 스포츠카가 밝은 푸른 불꽃을 내뿜으며 노을 진 도시를 가속해 달리고, 가까운 풍경과 먼 풍경이 서로 다른 속도로 뒤로 흐르는 모습](./neon-drive.webp)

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
