# モーション DSL 入門

KiwiBeat では人と AI が同じモーション DSL（ドメイン固有言語）を編集します。キャンバス、レイヤー、時間変化を JSON で表し、落下、つぶれ、跳ね返りを個別に調整できます。

## 依頼から再生まで

`prepare` は `request.json` からルールを `ctx/system_prompt.md` に書き出します。モデルやスクリプトが作成した案を `check` で検証し、`convert` で Design Bridge 経由で書き出します。

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## キャンバスとレイヤー

### meta

名前、幅と高さ（px）、`duration`（秒）、`fps`（フレーム毎秒）、`loop`（繰り返し）。

### layers[]

一意の `id`、名前、寸法、説明、`time_range`（秒）を指定。`layer` は画像、`text` は文字、`null` はグループです。

### parent · children

子を `children` に入れ、`parent` に親 ID を指定。[`celebration-gift`](../getting-started/) では `cta` グループがボタンとラベルをまとめて拡縮します。

### position · anchor

親座標でアンカーの位置を指定。兄弟間では初期 z が大きいほど手前です。アンカーはローカル座標で固定します。

### rotation · scale · opacity

回転は度、`[1, 1, 1]` は原寸。不透明度は子ごとに 0〜1 で設定します。

## 拡縮の区間を読む

固定値は `a: false` と `value` で指定。377 × 392 px の箱の底辺中央を固定します。

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

アニメーションには `a: true` と `animation` 配列を使います。ホームの `gift` から `gift.scale.animation[2]` を抜粋します。

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` は開始・終了秒です。80 ms で幅は 94% から 108%、高さは 107% から 92% に変化します。`easing` は三次ベジェ曲線の制御点です。

## 検証と再利用

区間を連続させ、表示中は前の `end` と次の `start` を合わせます。画像 URL は `ctx/context.json` → `layers[].slot_url` からコピーし、最上位のパーティクルは `particle_contract.writable` の範囲で編集します。

差し替え用に検証済み DSL、`ctx/`、素材を保存します。次の検証ツールも再利用できます。

## 完全な DSL を実行する

[クイックスタート](../getting-started/)でインストール後、文字レイヤーだけの [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json) を開きます。`position.animation` の y が 224 から 176 に変わり、1 秒で 48 px 上がり、次の 1 秒で戻ります。

画像やモデルのキーは不要です。ルートで実行し、`out/title/preview/index.html` を開きます。コピー内の `176` を 2 か所とも `144` に変え、再検証して書き出すと高く上がります。

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[モーション DSL 仕様](../motion-dsl/) · [ギフトの動きを編集](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
