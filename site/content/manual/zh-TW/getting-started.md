# 快速開始

## 本機安裝

請使用 Python 3.9+ 和 Node.js 20.19+。建議使用 Python 虛擬環境。後續範例都在儲存庫根目錄執行。

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## 禮盒慶典

用內附禮盒製作 4 秒循環動畫。`prepare` 測量圖層，`make_raw.py` 代替模型撰寫 DSL 草稿，無須金鑰。

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

開啟 `out/celebration-gift/preview/index.html`，觀察禮盒落地時的星光，切換播放器比較兩種輸出。保留 `final.json` 和 `ctx/` 供後續編輯。

[執行範例](../examples/) · [圖片分層](../layers/) · [產生與編輯動畫](../generation/) · [修改禮盒動效](../edit-motion/) · [CLI 參考](../cli/)
