# CLI リファレンス

| コマンド | 用途 | 主な引数 | 出力 |
| --- | --- | --- | --- |
| `kiwibeat split` | 画像を分解しリクエストを作成 | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | レイヤーを測定しプロンプトを保存 | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | 画像認識モデルで説明を追加 | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | モデルで DSL を生成し検証 | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | 構文、配置、重なり順、粒子を確認 | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | JSON とプレビューを書き出す | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | プリセットの一覧表示と書き出し | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` で中間ファイルを保存します。最終試行の `check --final` は一部のエラーを警告に変えるため、`warnings` を確認します。

`check` と `generate` は `--no-bridge` で Design Bridge の検証を省略します。`convert --formats ge` で Galacean Effects のみを出力し、`--no-preview` で HTML を省略できます。

[画像のレイヤー分解](../layers/) · [生成と編集](../generation/)

## レイヤーの要約

`prepare` の後で必要に応じて `kiwibeat enrich --context out/celebration-gift/ctx` を実行します。各画像を視覚モデルに送り、コンテキストとプロンプトを上書きします。`summaries` は成功数、`failed` は失敗したレイヤーのインデックスです。

## パーティクルのプリセット

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` は設定を表示し、`request` はひな形を作成します。`layer_urls` に画像を 1 枚以上追加してから `prepare` を実行します。`export` は編集用にシーンとテクスチャをコピーします。

## 環境変数

| 用途 | 変数 | 未設定時の参照先 |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| レイヤーの要約 | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| レイヤーの要約 | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| レイヤーの要約 | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| 画像の分解 (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| 画像の分解 | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| 用途 | 変数 |
| --- | --- |
| 代替モデル | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| モデルへのリクエスト (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| モデルへのリクエスト · 既定値 | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| 制限時間（秒） · 既定値 | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## 結果と終了コード

結果は標準出力に JSON で出ます。終了コードは成功が `0`、実行失敗が `1`、引数の誤りが `2` です。

まず `error_message` を読みます。`bridge.errors` があればレイヤー ID とフィールドのパスを確認します。`model_feedback` はモデルの再試行用の中国語の指示です。スクリプトでは利用できる場合に `error_code`、`error_stage`、`retryable` を使います。

`title.json` に対する `check` の出力例です。最初は元のファイル、次は最終区間の終了を 3 秒にした場合の抜粋です。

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

## トラブルシューティング

| `error_code` | 確認事項 |
| --- | --- |
| `INVALID_REQUEST` | リクエスト、レイヤー ID、出力先を確認します。 |
| `IMAGE_RESOURCE_FAILED` | `request.json` からの相対パスとリモート URL への接続を確認します。 |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | エンドポイント、キー、モデル名を確認します。 |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | `retryable` を確認し、時間を置いて再試行します。 |
| `MODEL_RESULT_INVALID` | 下書きの該当レイヤーや時間範囲を直し、`check` を再実行します。 |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` は Design Bridge の検証を省略したことを示します。Node.js と `bridge/` の依存関係を確認し、必要なら `KIWIBEAT_BRIDGE_DIR` に絶対パスを指定します。

### Galacean Effects

`convert` は入力と同じフォルダーの `context.json` を探します。別の場所にある場合は `--context` で指定します。

`particles.bound` は割り当て済みのレイヤー、`particles.unbound` はソースがないレイヤーです。

パーティクルを再生できるのは Galacean Effects のみです。未割り当てのレイヤーがあると `skipped.ge` に出力を省略した理由が出ます。独自のシーンは `--particle-source` で指定します。

ギフト例では 4 つのパーティクルレイヤーが割り当てられます。以下は `convert` の出力の最初の 1 件です。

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
