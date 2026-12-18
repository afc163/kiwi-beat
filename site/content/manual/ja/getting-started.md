# クイックスタート

## ローカルにインストール

Python 3.9 以上と Node.js 20.19 以上が必要です。仮想環境を推奨します。以降のコマンドはリポジトリのルートで実行します。

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## お祝いギフト

付属のギフト画像から 4 秒のループを作ります。`prepare` でレイヤーを測定し、`make_raw.py` がモデルの代わりに DSL を書くので、API キーは不要です。

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

`out/celebration-gift/preview/index.html` を開き、着地時の光をプレイヤー間で比較します。編集用に `final.json` と `ctx/` を残します。

[サンプルを実行](../examples/) · [画像のレイヤー分解](../layers/) · [生成と編集](../generation/) · [ギフトの動きを編集](../edit-motion/) · [CLI リファレンス](../cli/)
