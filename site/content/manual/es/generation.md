# Generar y editar

## Agent Skill

[Instalar el Skill y ver la carrera nocturna con una sola instrucción](../getting-started/)

Copia o enlaza `skills/kiwi-beat` en una de estas rutas. El agente de programación escribe la DSL. La CLI local solo prepara el contexto, valida el borrador y exporta la vista previa, por lo que no necesita otra clave de modelo.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> Anima el regalo con KiwiBeat en un bucle de cuatro segundos. Haz que rebote al aterrizar mientras cae confeti detrás. Muestra el botón al final y exporta una vista previa.

[Capas de imagen](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

Para usar un modelo compatible con OpenAI, configura estas variables de entorno en la terminal. Proporciona la clave solo mediante el entorno. El ejemplo crea un banner a partir de texto.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## Cambiar la imagen y la duración

Ejecuta primero el ejemplo del regalo en [Primeros pasos](../getting-started/). Ambas solicitudes usan `out/celebration-gift/final.json` como `base_dsl`.

`replacement_assets` sustituye la imagen de `gift` y `meta_overrides` fija la duración total en 3 s. Como aquí no hay `edit_instruction`, `prepare` devuelve `code_only: true`. Omite `--input` en `check`.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## Ajustar una capa

`target_layers` limita la edición a `gift`. Según `edit_instruction`, el script ajusta la escala para que la imagen más grande quepa en el espacio original. `meta_overrides` amplía la duración a 5 s.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [Guía de la CLI](../cli/)
