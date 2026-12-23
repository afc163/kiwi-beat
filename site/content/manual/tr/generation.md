# Oluşturma ve düzenleme

## Agent Skill

[Tek istemle beceriyi kurun ve piksel sanatı tarzındaki spor otomobil animasyonunu önizleyin](../getting-started/)

`skills/kiwi-beat` klasörünü aşağıdaki konumlardan birine kopyalayın veya bağlayın. Kodlama ajanı DSL’yi yazar. Yerel CLI yalnızca bağlamı hazırlar, taslağı doğrular ve önizlemeyi dışa aktarır. Bu yüzden ayrı bir model anahtarı gerekmez.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> KiwiBeat ile hediyeyi dört saniyelik bir döngüde canlandır. İnişte kutu zıplasın, arkasında konfeti yağsın. Düğmeyi en son göster ve önizlemeyi dışa aktar.

[Görsel katmanları](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

OpenAI uyumlu bir model için terminalde şu ortam değişkenlerini ayarlayın. Anahtarı yalnızca ortam üzerinden iletin. Örnek, metinden bir reklam görseli oluşturur.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## Görseli ve süreyi değiştirin

Önce [Başlarken](../getting-started/) bölümündeki hediye örneğini çalıştırın. Her iki istekte de `base_dsl` alanı `out/celebration-gift/final.json` dosyasını gösterir.

`replacement_assets` ile `gift` görseli değişir ve `meta_overrides` toplam süreyi 3 saniyeye ayarlar. Bu istekte `edit_instruction` olmadığı için `prepare` komutu `code_only: true` döndürür. `check` komutunda `--input` kullanmayın.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## Tek katmanı ayarlayın

`target_layers` düzenlemeyi `gift` ile sınırlar. Betik, `edit_instruction` doğrultusunda büyük görseli eski alana sığacak şekilde ölçekler. `meta_overrides` süreyi 5 saniyeye uzatır.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [CLI kılavuzu](../cli/)
