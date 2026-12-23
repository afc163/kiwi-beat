# Erstellen und bearbeiten

## Agent Skill

[Mit einem Prompt den Skill installieren und die Nachtfahrt im Sportwagen ansehen](../getting-started/)

Kopiere oder verlinke `skills/kiwi-beat` an einem der folgenden Orte. Dein Programmieragent schreibt die DSL. Die lokale CLI bereitet nur den Kontext vor, prüft den Entwurf und exportiert die Vorschau. Sie benötigt daher keinen eigenen Modellschlüssel.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> Animiere das Geschenk mit KiwiBeat in einer viersekündigen Schleife. Lass es beim Landen federn, dahinter Konfetti regnen und zuletzt die Schaltfläche erscheinen. Exportiere eine Vorschau.

[Bildebenen](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

Setze für ein OpenAI-kompatibles Modell folgende Umgebungsvariablen in der Shell. Übergib den Schlüssel nur so. Dieses Beispiel erstellt ein Banner aus Text.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## Bild tauschen und Dauer ändern

Führe zuerst das Geschenkbeispiel unter [Erste Schritte](../getting-started/) aus. Beide Anfragen verweisen mit `base_dsl` auf `out/celebration-gift/final.json`.

`replacement_assets` tauscht das Bild von `gift` aus. `meta_overrides` setzt die Dauer auf 3 s. Ohne `edit_instruction` meldet `prepare` hier `code_only: true`. Lass bei `check` das Argument `--input` weg.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## Eine Ebene anpassen

`target_layers` beschränkt die Bearbeitung auf `gift`. Das Skript skaliert das größere Bild gemäß `edit_instruction` so, dass es in den alten Rahmen passt. `meta_overrides` verlängert die Animation auf 5 s.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [CLI-Referenz](../cli/)
