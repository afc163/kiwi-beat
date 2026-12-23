# Başlarken

## Tek istemle beceriyi kurun ve ilk animasyonunuzu oluşturun

Aşağıdaki istemi Codex, Claude Code veya internete bağlanıp yerel komutları çalıştırabilen başka bir kodlama ajanına gönderin. Görsel hazırlamanız veya ayrı bir API anahtarı edinmeniz gerekmez.

```plaintext
https://github.com/galacean/kiwi-beat deposunu klonlayıp kiwi-beat becerisini, CLI’yi ve dönüştürme köprüsünü kur, ardından examples/neon-drive örneğini çalıştırarak bir spor otomobilin gece hızla yol aldığı, piksel sanatı tarzında dört saniyelik bir animasyon döngüsü oluştur, sonucu doğrula, önizlemeyi aç ve dosya yolunu bana bildir.
```

Önizleme otomatik olarak açılmazsa ajanın belirttiği konumdaki `preview/index.html` dosyasını tarayıcıda açın.

![Piksel sanatıyla çizilmiş neon ışıklı spor otomobil gün batımında şehirde hızlanırken egzozundan parlak mavi alevler çıkıyor, yakındaki ve uzaktaki binalar farklı hızlarda geride kalıyor](./neon-drive.webp)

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
