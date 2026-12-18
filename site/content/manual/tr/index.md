## KiwiBeat

Yapay zekâyla metin, görsel veya katmanlardan düzenlenebilir animasyonlar oluşturun. Bir düğmenin yarım saniye geç görünmesi için yalnızca o düğmenin anahtar karelerini kaydırın. Diğer katmanların zamanlaması değişmez.

> **Hediye kutusunu zıplatın**
>
> Örnekteki `make_raw.py` betiği animasyonu bilgisayarınızda oluşturur. Dört saniyelik döngüde kutunun zıplamasını, yıldızların parlamasını ve konfetilerin düşmesini izleyin.
>
> Python 3.9+ · Node.js 20.19+ · Model API anahtarı gerekmez
>
> [Başlarken](./getting-started/) [Tüm örnekler](./examples/)

## Elinizdeki malzemeyle başlayın

- [Hareketi tarif edin](./generation/) Ajandan başlığı yavaşça yukarı taşımasını ve esneyerek yerine dönmesini isteyin.
- [Afişi katmanlara ayırın](./layers/#ming-gemini) Ming veya Gemini ile arka planı, ürünü ve düğmeyi ayrı katmanlara bölün.
- [Katmanları içe aktarın](./layers/) Görselleri arkadan öne doğru sıralayın. Her birinin konumunu ve boyutunu belirleyin.
- [Bir anahtar kareyi değiştirin](./edit-motion/) Kutunun yere değdiğinde sıkışma oranını %8’den %20’ye çıkarın. Zıplama anı değişmesin.

## İş akışını seçin

| DSL’yi kim yazar? | Adımlar |
| --- | --- |
| Siz, bir ajan veya `make_raw.py` gibi yerel bir betik. CLI için model anahtarı gerekmez. | `prepare` → Taslak yazın → `check` → `convert` |
| CLI’nin çağırdığı model. Uç noktayı, API anahtarını ve model adını ayarlayın. | `generate` → `convert` |

## Kaynak dosyaları saklayın

Örnek çıktıları `out/celebration-gift/` dizinine yazar. Düzenlenebilir hareket kaynağı `final.json` (DSL) ile doğrulama ve parçacık bağlama bağlamını içeren `ctx/` dizinini özgün görsellerle birlikte saklayın.

- [Hareket DSL’sine giriş](./dsl-guide/) Başlığı daha yükseğe çıkarmak için `title.json` içindeki iki değeri değiştirin.
- [Hareket DSL belirtimi](./motion-dsl/) Katman ve anahtar kare alanlarına bakın veya JSON Schema dosyasını indirin.
- [CLI kılavuzu](./cli/) Doğrulama ve dışa aktarma komutlarını bulun, hatanın hangi katmanda veya alanda oluştuğunu öğrenin.

## Önizleme ve dışa aktarma

Çıktı dizinindeki `preview/index.html` dosyasını açın ve animasyonu iki oynatıcıda karşılaştırın.

- **Lottie** zıplayan kutu ve beliren düğme gibi normal katmanları gösterir.
- **Galacean Effects** ayrıca konfeti ve yıldız gibi parçacıkları gösterir.

[Design Bridge](https://galacean.github.io/design-bridge/tr/manual/kiwi-beat/) · [GitHub](https://github.com/galacean/kiwi-beat)
