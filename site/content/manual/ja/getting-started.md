# クイックスタート

## ひとことでスキルをインストールしてアニメーションを作る

Codex や Claude Code など、ネットワークに接続してローカルでコマンドを実行できるエージェントに、次の一文を送ってください。素材や追加の API キーは不要です。

```plaintext
https://github.com/galacean/kiwi-beat をクローンして kiwi-beat スキルと CLI、変換ブリッジをインストールし、examples/neon-drive を実行してドット絵のスポーツカーが夜の街を駆け抜ける 4 秒のループアニメーションを作成し、検証後にプレビューを開いてファイルのパスを教えてください。
```

プレビューが自動で開かない場合は、エージェントが示した `preview/index.html` をブラウザーで開いてください。

![ネオンに輝くドット絵のスポーツカーが鮮やかな青い炎を噴いて夕暮れの街を加速し、遠くのビルと手前の景色が異なる速さで流れる](./neon-drive.webp)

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
