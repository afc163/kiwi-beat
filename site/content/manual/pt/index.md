## KiwiBeat

Use a IA para transformar texto, imagens ou camadas em animações editáveis. Para que um botão apareça meio segundo depois, mova os quadros-chave dele sem alterar o ritmo das outras camadas.

> **Faça uma caixa de presente quicar**
>
> O script `make_raw.py` do exemplo cria a animação localmente. Na prévia de quatro segundos em loop, a caixa quica, as estrelas brilham e os confetes caem.
>
> Python 3.9+ · Node.js 20.19+ · Sem chave de API
>
> [Primeiros passos](./getting-started/) [Ver todos os exemplos](./examples/)

## Comece com o que você tem

- [Descreva o movimento](./generation/) Peça ao agente que faça o título subir devagar e voltar ao lugar com um efeito de mola.
- [Separe um cartaz em camadas](./layers/#ming-gemini) Use Ming ou Gemini para separar o fundo, o produto e o botão.
- [Importe suas camadas](./layers/) Liste as imagens do fundo para a frente e defina a posição e o tamanho de cada uma na tela.
- [Edite um quadro-chave](./edit-motion/) Aumente a compressão da caixa ao cair de 8% para 20% sem mudar o instante do rebote.

## Escolha o fluxo

| Quem escreve a DSL? | Etapas |
| --- | --- |
| Você, um agente ou um script local como `make_raw.py`. A CLI dispensa a chave do modelo. | `prepare` → Criar rascunho → `check` → `convert` |
| O modelo chamado pela CLI. Configure o endereço da API, a chave e o nome do modelo. | `generate` → `convert` |

## Guarde os arquivos de origem

O exemplo grava os resultados em `out/celebration-gift/`. Guarde o arquivo editável `final.json` (DSL) e a pasta `ctx/` junto com as imagens originais. A pasta contém o contexto para validar a animação e vincular as partículas.

- [Introdução à DSL de animação](./dsl-guide/) Altere dois valores em `title.json` para o título subir mais.
- [Especificação da DSL de animação](./motion-dsl/) Consulte os campos das camadas e dos quadros-chave ou baixe o JSON Schema.
- [Guia da CLI](./cli/) Encontre os comandos de validação e exportação e identifique a camada ou o campo com erro.

## Prévia e exportação

Abra `preview/index.html` na pasta de saída e alterne entre os reprodutores para comparar a animação.

- **Lottie** exibe as camadas comuns, como a caixa que quica e o botão que aparece.
- **Galacean Effects** também exibe as partículas de confete e de estrelas.

[Design Bridge](https://galacean.github.io/design-bridge/pt/manual/kiwi-beat/) · [GitHub](https://github.com/galacean/kiwi-beat)
