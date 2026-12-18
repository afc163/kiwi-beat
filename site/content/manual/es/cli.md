# Guía de la CLI

| Comando | Finalidad | Argumentos principales | Salida |
| --- | --- | --- | --- |
| `kiwibeat split` | Separar la imagen y crear la solicitud | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | Medir las capas y guardar las instrucciones | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | Describir capas con un modelo de visión | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | Generar y validar la DSL con un modelo | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | Comprobar sintaxis, composición, orden y partículas | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | Exportar JSON y vista previa | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | Listar o exportar ajustes de partículas | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` guarda archivos intermedios. En el último intento, `check --final` puede convertir algunos errores en avisos. Revisa `warnings`.

En `check` y `generate`, `--no-bridge` omite la validación de Design Bridge. `convert --formats ge` exporta solo Galacean Effects. `--no-preview` omite el HTML.

[Capas de imagen](../layers/) · [Generar y editar](../generation/)

## Resúmenes de capas

Tras `prepare` puedes ejecutar `kiwibeat enrich --context out/celebration-gift/ctx`. Envía las imágenes al modelo de visión y actualiza el contexto y las instrucciones en la misma carpeta. `summaries` cuenta los resúmenes y `failed` enumera los índices con errores.

## Efectos de partículas predefinidos

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` muestra la configuración y `request` crea una plantilla. Añade al menos una imagen en `layer_urls` antes de ejecutar `prepare`. `export` copia la escena y las texturas para editarlas.

## Variables de entorno

| Finalidad | Variable | Alternativa |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| Resúmenes de capas | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| Resúmenes de capas | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| Resúmenes de capas | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| Separación de imágenes (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| Separación de imágenes | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| Finalidad | Variable |
| --- | --- |
| Modelos alternativos | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| Solicitudes al modelo (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| Solicitudes al modelo · Valores predeterminados | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| Límites de tiempo (segundos) · Valores predeterminados | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## Resultados y códigos de salida

Los comandos escriben JSON en la salida estándar. El código `0` indica éxito, `1` fallo de ejecución y `2` uso incorrecto de la CLI.

Lee primero `error_message`. Si aparece, `bridge.errors` indica los ID de capa y las rutas de los campos. `model_feedback` contiene instrucciones en chino para el siguiente intento del modelo. En scripts, usa `error_code`, `error_stage` y `retryable` cuando estén disponibles.

Extractos de `check` para `title.json`, primero sin cambios y luego con el final del último tramo en 3 s.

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

## Solución de problemas

| `error_code` | Qué comprobar |
| --- | --- |
| `INVALID_REQUEST` | Comprueba los campos, los ID de capa y las rutas de salida. |
| `IMAGE_RESOURCE_FAILED` | Revisa las rutas relativas a `request.json` y el acceso a las URL remotas. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | Verifica la URL de la API, la clave y el nombre del modelo. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | Consulta `retryable` y espera antes de volver a intentarlo. |
| `MODEL_RESULT_INVALID` | Corrige la capa o el intervalo en el borrador y repite `check`. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` indica que se omitió la validación de Design Bridge. Revisa Node.js y las dependencias de `bridge/`. Si hace falta, asigna la ruta absoluta a `KIWIBEAT_BRIDGE_DIR`.

### Galacean Effects

`convert` busca `context.json` junto al archivo de entrada. Usa `--context` para indicar otra ubicación.

`particles.bound` enumera las asociaciones y `particles.unbound` las capas sin origen.

Solo Galacean Effects reproduce partículas. Si falta una asociación, `skipped.ge` explica por qué se omitió GE. Usa `--particle-source` para escenas propias.

El ejemplo del regalo vincula cuatro capas de partículas. Esta es la primera asociación del resultado de `convert`.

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
