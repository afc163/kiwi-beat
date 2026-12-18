# CLI-Referenz

| Befehl | Zweck | Wichtige Argumente | Ausgabe |
| --- | --- | --- | --- |
| `kiwibeat split` | Bild zerlegen und Anfrage erstellen | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | Ebenen messen und Prompts speichern | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | Bildbeschreibungen per Modell ergänzen | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | DSL per Modell erstellen und prüfen | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | Syntax, Layout, Reihenfolge und Partikel prüfen | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | JSON und Vorschau exportieren | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | Partikelvorgaben auflisten oder exportieren | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` speichert Zwischendateien. Beim letzten Versuch kann `check --final` manche Fehler in Warnungen umwandeln. Lies `warnings`.

Mit `--no-bridge` überspringen `check` und `generate` die Prüfung durch Design Bridge. `convert --formats ge` exportiert nur Galacean Effects. `--no-preview` lässt die HTML-Seite weg.

[Bildebenen](../layers/) · [Erstellen und bearbeiten](../generation/)

## Ebenenbeschreibungen

Nach `prepare` kannst du `kiwibeat enrich --context out/celebration-gift/ctx` ausführen. Der Befehl sendet die Ebenenbilder an ein Bildverständnismodell und aktualisiert Kontext und Prompts vor Ort. `summaries` zählt die Beschreibungen, `failed` enthält die Indizes der fehlgeschlagenen Ebenen.

## Partikelvorgaben

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` zeigt die Einstellungen, `request` erstellt eine Vorlage. Ergänze vor `prepare` mindestens ein Bild in `layer_urls`. `export` kopiert Szene und Texturen zur Bearbeitung.

## Umgebungsvariablen

| Zweck | Variable | Ersatzwert |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| Ebenenbeschreibungen | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| Ebenenbeschreibungen | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| Ebenenbeschreibungen | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| Bildzerlegung (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| Bildzerlegung | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| Zweck | Variable |
| --- | --- |
| Ersatzmodelle | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| Modellanfragen (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| Modellanfragen · Standardwerte | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| Zeitlimits (Sekunden) · Standardwerte | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## Ergebnisse und Exitcodes

Die Befehle schreiben JSON nach stdout. Exitcodes sind `0` bei Erfolg, `1` bei Fehlern und `2` bei falschem Aufruf.

Lies zuerst `error_message`. Falls vorhanden, nennt `bridge.errors` Ebenen-IDs und Feldpfade. `model_feedback` enthält chinesische Hinweise für den nächsten Modellversuch. Werte in Skripten, sofern vorhanden, `error_code`, `error_stage` und `retryable` aus.

Auszüge aus `check` für `title.json`, zuerst unverändert, dann mit dem Ende des letzten Abschnitts bei 3 s.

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

## Fehlerbehebung

| `error_code` | Was zu prüfen ist |
| --- | --- |
| `INVALID_REQUEST` | Prüfe Anfragefelder, Ebenen-IDs und Ausgabepfade. |
| `IMAGE_RESOURCE_FAILED` | Prüfe Pfade relativ zu `request.json` und die Erreichbarkeit externer URLs. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | Prüfe Endpunkt, Schlüssel und Modellnamen. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | Prüfe `retryable` und warte vor dem nächsten Versuch. |
| `MODEL_RESULT_INVALID` | Korrigiere Ebene oder Zeitraum im Entwurf und führe `check` erneut aus. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

Bei `bridge.checked == false` wurde die Prüfung durch Design Bridge übersprungen. Prüfe Node.js und die Pakete in `bridge/`. Setze bei Bedarf `KIWIBEAT_BRIDGE_DIR` auf den absoluten Pfad.

### Galacean Effects

`convert` sucht `context.json` neben der Eingabedatei. Gib andere Speicherorte mit `--context` an.

`particles.bound` zeigt die Zuordnungen, `particles.unbound` die Ebenen ohne Quelle.

Nur Galacean Effects zeigt Partikel. Fehlt eine Zuordnung, erklärt `skipped.ge`, warum der GE-Export ausfiel. Gib eigene Szenen mit `--particle-source` an.

Im Geschenkbeispiel sind vier Partikelebenen zugeordnet. Hier ist der erste Eintrag aus `convert`.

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
