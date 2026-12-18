# Guia da CLI

| Comando | Finalidade | Principais argumentos | Saída |
| --- | --- | --- | --- |
| `kiwibeat split` | Separar a imagem e criar a solicitação | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | Medir camadas e salvar instruções | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | Descrever camadas com um modelo de visão | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | Gerar e validar a DSL com um modelo | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | Verificar sintaxe, layout, ordem e partículas | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | Exportar JSON e prévia | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | Listar ou exportar predefinições de partículas | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` salva arquivos intermediários. Na última tentativa, `check --final` pode converter alguns erros em avisos. Confira `warnings`.

Em `check` e `generate`, `--no-bridge` pula a validação do Design Bridge. `convert --formats ge` exporta apenas Galacean Effects. `--no-preview` omite o HTML.

[Camadas de imagem](../layers/) · [Gerar e editar](../generation/)

## Resumos das camadas

Após `prepare`, você pode executar `kiwibeat enrich --context out/celebration-gift/ctx`. O comando envia as imagens ao modelo de visão e atualiza o contexto e os prompts no mesmo local. `summaries` conta os resumos e `failed` lista os índices com falha.

## Predefinições de partículas

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` exibe as configurações e `request` cria um modelo de solicitação. Adicione ao menos uma imagem em `layer_urls` antes de executar `prepare`. `export` copia a cena e as texturas para edição.

## Variáveis de ambiente

| Finalidade | Variável | Alternativa |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| Resumos das camadas | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| Resumos das camadas | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| Resumos das camadas | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| Separação de imagens (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| Separação de imagens | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| Finalidade | Variável |
| --- | --- |
| Modelos alternativos | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| Solicitações ao modelo (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| Solicitações ao modelo · Valores padrão | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| Limites de tempo (segundos) · Valores padrão | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## Resultados e códigos de saída

Os comandos escrevem JSON na saída padrão. O código `0` indica sucesso, `1` falha na execução e `2` uso incorreto da CLI.

Leia primeiro `error_message`. Quando presente, `bridge.errors` indica IDs de camadas e caminhos dos campos. `model_feedback` traz instruções em chinês para a próxima tentativa do modelo. Em scripts, use `error_code`, `error_stage` e `retryable` quando disponíveis.

Trechos de `check` para `title.json`, primeiro sem alterações e depois com o fim do último trecho em 3 s.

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

## Solução de problemas

| `error_code` | O que verificar |
| --- | --- |
| `INVALID_REQUEST` | Confira os campos, IDs das camadas e caminhos de saída. |
| `IMAGE_RESOURCE_FAILED` | Confira os caminhos relativos a `request.json` e o acesso às URLs remotas. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | Confira o endereço da API, a chave e o nome do modelo. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | Confira `retryable` e aguarde antes de tentar novamente. |
| `MODEL_RESULT_INVALID` | Corrija a camada ou o intervalo no rascunho e execute `check` de novo. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` indica que a validação pelo Design Bridge foi ignorada. Verifique o Node.js e as dependências em `bridge/`. Se necessário, defina `KIWIBEAT_BRIDGE_DIR` com o caminho absoluto.

### Galacean Effects

`convert` procura `context.json` na pasta da entrada. Use `--context` para outro local.

`particles.bound` lista as associações e `particles.unbound` as camadas sem origem.

Só Galacean Effects exibe partículas. Se faltar uma associação, `skipped.ge` explica por que o formato GE foi omitido. Use `--particle-source` para cenas próprias.

O exemplo do presente associa quatro camadas de partículas. Veja a primeira associação na saída de `convert`.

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
