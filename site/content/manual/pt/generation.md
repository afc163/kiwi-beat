# Gerar e editar

## Agent Skill

[Instalar o Skill e ver a corrida noturna com um único pedido](../getting-started/)

Copie ou vincule `skills/kiwi-beat` a um dos caminhos abaixo. O agente de programação escreve a DSL. A CLI local só prepara o contexto, valida o rascunho e exporta a prévia, por isso dispensa uma chave de modelo adicional.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> Use o KiwiBeat para animar o presente num ciclo de quatro segundos. Faça a caixa quicar ao pousar, com confete atrás dela. Mostre o botão por último e exporte a prévia.

[Camadas de imagem](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

Para usar um modelo compatível com OpenAI, configure estas variáveis de ambiente no terminal. Forneça a chave apenas pelo ambiente. O exemplo cria um banner a partir de texto.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## Trocar a imagem e alterar a duração

Execute primeiro o exemplo do presente em [Primeiros passos](../getting-started/). As duas solicitações usam `out/celebration-gift/final.json` como `base_dsl`.

`replacement_assets` troca a imagem de `gift` e `meta_overrides` define a duração total em 3 s. Sem `edit_instruction`, `prepare` retorna `code_only: true` neste caso. Omita `--input` em `check`.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## Ajustar uma camada

`target_layers` restringe a edição a `gift`. Seguindo `edit_instruction`, o script ajusta a escala para a imagem maior caber no espaço original. `meta_overrides` estende a animação para 5 s.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [Guia da CLI](../cli/)
