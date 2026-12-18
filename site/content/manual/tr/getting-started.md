# Başlarken

## Yerel kurulum

Python 3.9+ ve Node.js 20.19+ kullanın. Sanal ortam önerilir. Sonraki komutları deponun kökünde çalıştırın.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## Kutlama hediyesi

Dört saniyelik bir döngü oluşturun. `prepare` hediye katmanlarını ölçer. `make_raw.py` model ve API anahtarı olmadan DSL yazar.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

`out/celebration-gift/preview/index.html` dosyasını açıp inişteki parlamayı iki oynatıcıda karşılaştırın. `final.json` ile `ctx/` dizinini saklayın.

[Örnekleri çalıştır](../examples/) · [Görsel katmanları](../layers/) · [Oluşturma ve düzenleme](../generation/) · [Hediye animasyonunu düzenleyin](../edit-motion/) · [CLI kılavuzu](../cli/)
