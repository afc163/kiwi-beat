# Démarrer

## Installation locale

Utilisez Python 3.9+ et Node.js 20.19+. Un environnement virtuel est recommandé. Exécutez les commandes suivantes à la racine du dépôt.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## Cadeau de fête

Créez une boucle de quatre secondes. `prepare` mesure les calques du cadeau et `make_raw.py` écrit le DSL sans modèle ni clé API.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

Ouvrez `out/celebration-gift/preview/index.html` et comparez l’éclair à l’atterrissage dans les deux lecteurs. Gardez `final.json` et `ctx/`.

[Lancer les exemples](../examples/) · [Calques d’image](../layers/) · [Créer et modifier](../generation/) · [Modifier l’animation du cadeau](../edit-motion/) · [Guide de la CLI](../cli/)
