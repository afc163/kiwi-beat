# Primeiros passos

## Sua primeira animação com um único pedido

Envie este pedido ao Codex, ao Claude Code ou a outro agente de programação com acesso à internet e permissão para executar comandos locais. Você não precisa de imagens próprias nem de outra chave de API.

```plaintext
Clone https://github.com/galacean/kiwi-beat e instale o Agent Skill kiwi-beat, a CLI e a ponte de conversão, depois execute o exemplo examples/neon-drive para criar um ciclo de quatro segundos em pixel art com um carro esportivo em alta velocidade à noite, valide a animação, abra a prévia e me informe o caminho do arquivo.
```

Se a prévia não abrir automaticamente, abra no navegador o arquivo `preview/index.html` indicado pelo agente.

![Um carro esportivo em pixel art acelera entre as luzes de neon da cidade ao pôr do sol. Uma chama azul brilhante sai do escapamento e os prédios passam em velocidades diferentes.](./neon-drive.webp)

## Instalação local

Use Python 3.9+ e Node.js 20.19+. Recomendamos um ambiente virtual. Execute os próximos comandos na raiz do repositório.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## Presente

Crie um ciclo de quatro segundos. `prepare` mede as camadas do presente e `make_raw.py` escreve a DSL sem modelo nem chave de API.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

Abra `out/celebration-gift/preview/index.html` e compare o brilho na aterrissagem nos dois reprodutores. Guarde `final.json` e `ctx/`.

[Executar exemplos](../examples/) · [Camadas de imagem](../layers/) · [Gerar e editar](../generation/) · [Edite a animação do presente](../edit-motion/) · [Guia da CLI](../cli/)
