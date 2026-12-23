# 產生與編輯動畫

## Agent Skill

[一句話安裝技能並預覽像素跑車動畫](../getting-started/)

將 `skills/kiwi-beat` 複製或連結到下列位置。程式設計 Agent 負責撰寫 DSL，本機 CLI 只準備上下文、驗證草稿和匯出預覽，因此無須另設模型金鑰。

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> 用 KiwiBeat 將禮盒做成 4 秒循環。落地後輕彈，彩紙在背後飄落，最後顯示按鈕。驗證並匯出預覽。

[圖片分層](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

使用相容 OpenAI 的模型時，在終端設定下列環境變數。金鑰只透過環境變數提供。以下指令會從文字建立橫幅。

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## 更換圖片並修改時長

先執行[快速開始](../getting-started/)的禮盒範例。以下兩個請求的 `base_dsl` 都指向 `out/celebration-gift/final.json`。

`replacement_assets` 替換 `gift` 圖片，`meta_overrides` 將總時長改為 3 秒。此請求沒有 `edit_instruction`，`prepare` 會回傳 `code_only: true`，執行 `check` 時省略 `--input`。

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## 只調整指定圖層

`target_layers` 將修改範圍限定為 `gift`。指令碼依照 `edit_instruction` 調整縮放，讓較大的新圖放進原有空間。`meta_overrides` 將總時長改為 5 秒。

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [CLI 參考](../cli/)
