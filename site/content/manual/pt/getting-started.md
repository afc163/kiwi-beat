# Primeiros passos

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
