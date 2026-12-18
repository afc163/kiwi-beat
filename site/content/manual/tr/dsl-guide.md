# Hareket DSL’sine giriş

KiwiBeat’te insanlar ve yapay zekâ aynı alana özgü dilde (DSL) yazılmış kaynak dosyayı düzenler. JSON, tuvali, katmanları ve zaman içindeki değişimleri tanımlar. Düşüşü, sıkışmayı ve sekmeyi ayrı ayrı ayarlayabilirsiniz.

## İstekten oynatmaya

`prepare`, `request.json` dosyasını okur ve kuralları `ctx/system_prompt.md` içine yazar. `check` model veya betik taslağını bağlama göre doğrular. `convert`, Design Bridge ile dışa aktarır.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## Tuval ve katmanlar

### meta

Ad, piksel boyutları, saniye cinsinden `duration`, saniyedeki kare sayısı `fps` ve tekrar için `loop`.

### layers[]

Benzersiz `id`, ad, boyut, açıklama ve saniye cinsinden `time_range`. `layer` görsel, `text` metin, `null` grup belirtir.

### parent · children

Alt katmanı `children` içine ekleyin ve `parent` alanına grup kimliğini yazın. [`celebration-gift`](../getting-started/) örneğinde `cta` grubu düğmeyi ve etiketini birlikte ölçekler.

### position · anchor

Çıpa konumu üst katmana göredir. Aynı grupta başlangıç z değeri yüksek olan öne gelir. Çıpayı yerel koordinatlarda sabitleyin.

### rotation · scale · opacity

Dönüş dereceyle ölçülür. `[1, 1, 1]` özgün boyuttur. Her alt katmanda opaklığı 0 ile 1 arasında ayarlayın.

## Ölçek aralığını okuma

Sabit değerler `a: false` ve `value` kullanır. 377 × 392 px kutunun alt kenarının ortası sabittir.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

Animasyon `a: true` ve `animation` dizisini kullanır. Ana sayfadaki `gift` katmanından `gift.scale.animation[2]` kesiti aşağıdadır.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` saniye cinsinden zamanları gösterir. 80 ms içinde genişlik %94’ten %108’e, yükseklik %107’den %92’ye gelir. `easing` kübik Bézier eğrisinin kontrol noktalarını belirler.

## Doğrulama ve yeniden kullanım

Aralıkları boşluksuz birleştirin. Katman görünürken `end` sonraki `start` ile eşleşmelidir. Adresleri `ctx/context.json` → `layers[].slot_url` içinden alın. Parçacıkları en üst düzeyde tutun ve `particle_contract.writable` kurallarına uyun.

Değişiklikler için DSL, `ctx/` ve kaynakları saklayın. Aşağıdaki doğrulayıcıları yeniden kullanabilirsiniz.

## Tam bir DSL dosyası çalıştırma

[Başlarken](../getting-started/) bölümündeki kurulumdan sonra [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json) dosyasını açın. `position.animation` içindeki y bir saniyede 224’ten 176’ya iner. Tek metin katmanı 48 piksel yükselir ve sonraki saniyede geri döner.

Görsel veya model anahtarı olmadan depo kökünde çalıştırıp `out/title/preview/index.html` dosyasını açın. Daha yüksek hareket için kopyadaki iki `176` değerini `144` yapıp yeniden doğrulayın ve dışa aktarın.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[Hareket DSL belirtimi](../motion-dsl/) · [Hediye animasyonunu düzenleyin](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
