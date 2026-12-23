# 生成と編集

## Agent Skill

[ひとことでスキルをインストールしてドット絵のスポーツカーの動きをプレビューする](../getting-started/)

`skills/kiwi-beat` を以下の場所にコピーするかリンクします。DSL はコーディングエージェントが書きます。ローカルの CLI はコンテキストの準備、検証、プレビューの出力だけを行うので、別途モデルのキーは不要です。

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> KiwiBeat でギフトを 4 秒のループにしてください。着地後に弾ませ、背後に紙吹雪を降らせ、最後にボタンを表示してプレビューを書き出してください。

[画像のレイヤー分解](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

OpenAI 互換モデルを使う場合、次の環境変数をシェルで設定します。キーは環境変数からのみ渡します。以下の例では文章からバナーを作成します。

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## 画像と再生時間を変更する

まず[クイックスタート](../getting-started/)のギフト例を実行します。どちらのリクエストも `base_dsl` で `out/celebration-gift/final.json` を参照します。

`replacement_assets` で `gift` の画像を差し替え、`meta_overrides` で全体を 3 秒にします。`edit_instruction` がなく、`prepare` が `code_only: true` を返すため、`check` の `--input` は省略します。

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## 指定したレイヤーを調整する

`target_layers` で対象を `gift` に絞ります。スクリプトは `edit_instruction` に従い、大きな画像が元の枠に収まるように倍率を調整します。`meta_overrides` で全体を 5 秒にします。

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [CLI リファレンス](../cli/)
