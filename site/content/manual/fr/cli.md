# Guide de la CLI

| Commande | Rôle | Arguments principaux | Sortie |
| --- | --- | --- | --- |
| `kiwibeat split` | Décomposer l’image et créer la requête | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | Mesurer les calques et enregistrer les consignes | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | Décrire les calques par un modèle de vision | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | Générer et valider le DSL avec un modèle | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | Vérifier syntaxe, disposition, ordre et particules | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | Exporter le JSON et l’aperçu | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | Lister ou exporter les préréglages de particules | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` enregistre les fichiers intermédiaires. Au dernier essai, `check --final` peut transformer certaines erreurs en avertissements. Consultez `warnings`.

Avec `check` et `generate`, `--no-bridge` désactive la validation par Design Bridge. `convert --formats ge` exporte uniquement Galacean Effects. `--no-preview` omet la page HTML.

[Calques d’image](../layers/) · [Créer et modifier](../generation/)

## Résumés des calques

Après `prepare`, vous pouvez lancer `kiwibeat enrich --context out/celebration-gift/ctx`. La commande envoie les images au modèle de vision et met à jour le contexte et les consignes sur place. `summaries` indique le nombre de résumés et `failed` les indices des calques en échec.

## Préréglages de particules

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` affiche les réglages et `request` crée un modèle de requête. Ajoutez au moins une image à `layer_urls` avant de lancer `prepare`. `export` copie la scène et les textures pour les modifier.

## Variables d’environnement

| Rôle | Variable | Valeur de repli |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| Résumés des calques | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| Résumés des calques | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| Résumés des calques | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| Découpage d’image (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| Découpage d’image | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| Rôle | Variable |
| --- | --- |
| Modèles de secours | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| Requêtes au modèle (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| Requêtes au modèle · Valeurs par défaut | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| Délais (secondes) · Valeurs par défaut | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## Résultats et codes de sortie

Les commandes écrivent du JSON sur la sortie standard. Le code `0` indique un succès, `1` un échec et `2` une erreur de syntaxe de la commande.

Lisez d’abord `error_message`. Si disponible, `bridge.errors` indique les identifiants des calques et les chemins des champs. `model_feedback` contient des consignes en chinois pour le prochain essai du modèle. Dans un script, utilisez `error_code`, `error_stage` et `retryable` s’ils sont présents.

Extraits de `check` sur `title.json`, d’abord sans modification, puis avec la fin du dernier segment à 3 s.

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

## Dépannage

| `error_code` | Points à vérifier |
| --- | --- |
| `INVALID_REQUEST` | Vérifiez les champs, les identifiants des calques et les chemins de sortie. |
| `IMAGE_RESOURCE_FAILED` | Vérifiez les chemins relatifs à `request.json` et l’accès aux URL distantes. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | Vérifiez l’adresse de l’API, la clé et le nom du modèle. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | Consultez `retryable` et attendez avant de réessayer. |
| `MODEL_RESULT_INVALID` | Corrigez le calque ou l’intervalle dans le brouillon et relancez `check`. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` indique que la validation par Design Bridge a été ignorée. Vérifiez Node.js et les dépendances de `bridge/`. Au besoin, indiquez son chemin absolu dans `KIWIBEAT_BRIDGE_DIR`.

### Galacean Effects

`convert` cherche `context.json` à côté du fichier d’entrée. Utilisez `--context` pour un autre emplacement.

`particles.bound` liste les associations et `particles.unbound` les calques sans source.

Seul Galacean Effects affiche les particules. Si une association manque, `skipped.ge` explique pourquoi GE a été omis. Indiquez les scènes personnalisées avec `--particle-source`.

L’exemple du cadeau associe quatre calques de particules. Voici la première association renvoyée par `convert`.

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
