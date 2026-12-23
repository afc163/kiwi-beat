# 快速開始

## 一句話安裝技能並產生動畫

把下面這句話傳給 Codex、Claude Code 或其他能連網並執行本機指令的 Agent。無須準備素材或另設模型金鑰。

```plaintext
請複製 https://github.com/galacean/kiwi-beat 儲存庫並安裝 kiwi-beat 技能、CLI 和轉換橋接工具，執行 examples/neon-drive 範例製作一段 4 秒循環的像素風跑車夜馳動畫，驗證後開啟預覽頁並告訴我檔案路徑。
```

如果預覽頁沒有自動開啟，請用瀏覽器開啟 Agent 提供的 `preview/index.html`。

![像素風霓虹跑車噴出亮藍色尾焰，加速穿越夕陽下的城市，遠近景物以不同速度向後移動](./neon-drive.webp)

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
