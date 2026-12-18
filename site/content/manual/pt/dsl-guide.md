# Introdução à DSL de animação

O KiwiBeat usa uma linguagem específica de animação (DSL) que pessoas e IA podem editar. O JSON descreve a tela, as camadas e as mudanças ao longo do tempo. Assim, você pode ajustar a queda, a compressão e o rebote separadamente.

## Do pedido à reprodução

`prepare` lê `request.json` e grava as regras em `ctx/system_prompt.md`. `check` valida o rascunho do modelo ou script com o contexto. `convert` exporta pelo Design Bridge.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## Tela e camadas

### meta

Nome, dimensões em pixels, `duration` em segundos, `fps` em quadros por segundo e `loop` para repetir.

### layers[]

Cada camada tem `id` único, nome, tamanho, descrição e `time_range` em segundos. `layer` indica imagem, `text` indica texto e `null` indica grupo.

### parent · children

Inclua as camadas filhas em `children` e informe o ID do grupo em `parent`. Em [`celebration-gift`](../getting-started/), o grupo `cta` redimensiona o botão junto com o texto.

### position · anchor

Posição da âncora no sistema da camada pai. O maior z inicial fica à frente no mesmo grupo. Fixe a âncora em coordenadas locais.

### rotation · scale · opacity

Rotação em graus, `[1, 1, 1]` para tamanho original e opacidade de 0 a 1 por camada filha.

## Ler um segmento de escala

Um valor fixo usa `a: false` e `value`. A âncora fica no centro da borda inferior do presente de 377 × 392 px.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

Uma propriedade animada usa `a: true` e `animation`. Veja o trecho `gift.scale.animation[2]` de `gift` exibido na página inicial.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` indica o tempo em segundos. Em 80 ms a largura passa de 94% a 108% e a altura de 107% a 92%. `easing` define os pontos de controle de uma curva de Bézier cúbica.

## Validar e reutilizar

Una os segmentos sem lacunas. Com a camada visível, `end` deve coincidir com o próximo `start`. Copie as URLs de `ctx/context.json` → `layers[].slot_url`. Mantenha as partículas na raiz e respeite `particle_contract.writable`.

Guarde a DSL validada, `ctx/` e os arquivos originais para edições futuras. Reutilize os validadores abaixo.

## Executar uma DSL completa

Após a instalação em [Primeiros passos](../getting-started/), abra [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json). A única camada de texto sobe 48 pixels quando y em `position.animation` passa de 224 para 176 em um segundo. Ela volta no segundo seguinte.

Execute na raiz do repositório sem imagens nem chave de modelo. Abra `out/title/preview/index.html`. Para subir mais, troque os dois valores `176` por `144` em uma cópia, valide e exporte novamente.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[Especificação da DSL de animação](../motion-dsl/) · [Edite a animação do presente](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
