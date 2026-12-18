# CLI kılavuzu

| Komut | Amaç | Temel bağımsız değişkenler | Çıktı |
| --- | --- | --- | --- |
| `kiwibeat split` | Görseli ayırıp istek oluşturur | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | Katmanları ölçer ve istemleri kaydeder | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | Görsel modelle özet ekler | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | Modelle DSL üretir ve doğrular | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | Sözdizimi, düzen, sıra ve parçacıkları kontrol eder | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | JSON ve önizlemeyi dışa aktarır | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | Parçacık ön ayarlarını listeler veya dışa aktarır | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` ara dosyaları kaydeder. Son denemede `check --final` bazı hataları uyarıya dönüştürebilir. `warnings` alanını inceleyin.

`check` ve `generate` için `--no-bridge` Design Bridge doğrulamasını atlar. `convert --formats ge` yalnızca Galacean Effects biçimini dışa aktarır. `--no-preview` HTML sayfasını atlar.

[Görsel katmanları](../layers/) · [Oluşturma ve düzenleme](../generation/)

## Katman özetleri

`prepare` sonrasında isteğe bağlı olarak `kiwibeat enrich --context out/celebration-gift/ctx` çalıştırabilirsiniz. Komut görselleri görme modeline gönderir, bağlamı ve istemleri yerinde günceller. `summaries` özet sayısını, `failed` başarısız katmanların dizinlerini verir.

## Parçacık ön ayarları

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` ayarları gösterir, `request` istek şablonu oluşturur. `prepare` öncesinde `layer_urls` alanına en az bir görsel ekleyin. `export` sahneyi ve dokuları düzenlemek için kopyalar.

## Ortam değişkenleri

| Amaç | Değişken | Yedek değer |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| Katman özetleri | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| Katman özetleri | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| Katman özetleri | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| Görseli ayırma (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| Görseli ayırma | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| Amaç | Değişken |
| --- | --- |
| Yedek modeller | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| Model istekleri (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| Model istekleri · Varsayılanlar | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| Zaman sınırları (saniye) · Varsayılanlar | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## Sonuçlar ve çıkış kodları

Komutlar standart çıktıya JSON yazar. Çıkış kodu `0` başarı, `1` işlem hatası, `2` yanlış komut kullanımı anlamına gelir.

Önce `error_message` alanını okuyun. Varsa `bridge.errors` katman kimliklerini ve alan yollarını gösterir. `model_feedback` modelin sonraki denemesi için Çince talimatlar içerir. Betiklerde varsa `error_code`, `error_stage` ve `retryable` alanlarını kullanın.

`title.json` için `check` çıktısından iki kesit. İlkinde dosya özgün hâlinde, ikincisinde son bölüm 3. saniyede bitiyor.

```json
{"ok": true, "pipeline": "text_only", "warnings": [], "bridge": {"checked": true, "warnings": []}}
```

```json
{
  "ok": false,
  "error_code": "MODEL_RESULT_INVALID",
  "error_stage": "result_validation",
  "retryable": true,
  "error_message": "layer title position.animation[1].t=[1, 3] is outside [0,2]",
  "model_feedback": "图层 title 的 position.animation[1].t=[1, 3] 超出 [0,2]"
}
```

## Sorun giderme

| `error_code` | Kontrol edilecekler |
| --- | --- |
| `INVALID_REQUEST` | İstek alanlarını, katman kimliklerini ve çıktı yollarını kontrol edin. |
| `IMAGE_RESOURCE_FAILED` | Yerel yolları `request.json` konumuna göre ve uzak URL’lerin erişilebilirliğini kontrol edin. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | Uç noktayı, anahtarı ve model adını kontrol edin. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | `retryable` değerini kontrol edin ve yeniden denemeden önce bekleyin. |
| `MODEL_RESULT_INVALID` | Taslakta ilgili katmanı veya zaman aralığını düzeltip `check` komutunu yineleyin. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` değeri Design Bridge doğrulamasının atlandığını gösterir. Node.js ve `bridge/` bağımlılıklarını kontrol edin. Gerekirse `KIWIBEAT_BRIDGE_DIR` için mutlak yolu ayarlayın.

### Galacean Effects

`convert` girdi dosyasının yanında `context.json` arar. Başka bir konum için `--context` kullanın.

`particles.bound` eşleşmeleri, `particles.unbound` kaynağı olmayan katmanları listeler.

Parçacıkları yalnızca Galacean Effects oynatır. Bağlanmamış katman varsa `skipped.ge` GE çıktısının neden atlandığını açıklar. Özel sahneleri `--particle-source` ile belirtin.

Hediye örneğinde dört parçacık katmanı bağlanır. Aşağıda `convert` çıktısındaki ilk bağlantı gösterilmiştir.

```json
{
  "ok": true,
  "skipped": {},
  "particles": {
    "bound": [{
      "layer": "kb_confetti_ribbons",
      "source": "preset confetti",
      "origin": "context",
      "ge_item": "kb-confetti-item-ribbons"
    }],
    "unbound": []
  }
}
```

[error-codes.md](https://github.com/galacean/kiwi-beat/blob/main/docs/error-codes.md) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md)
