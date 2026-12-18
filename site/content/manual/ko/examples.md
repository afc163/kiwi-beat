# 예제 실행

[빠른 시작](../getting-started/)을 마친 뒤 아래 명령의 `example`을 표에서 고른 이름으로 바꾸세요. `out/$example/preview/index.html`을 열고 Galacean Effects를 선택해 파티클을 확인하세요.

| 애니메이션 예제 | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [축하 선물](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [탄산음료](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [깜짝 세일](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [행운의 상자](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## 탄산음료

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[이미지 분리](../layers/) · [CLI 참조](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
