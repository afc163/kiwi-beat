# Démarrer

## Votre première animation en une seule demande

Envoyez cette demande à Codex, à Claude Code ou à un autre agent de programmation ayant accès à Internet et autorisé à exécuter des commandes en local. Vous n’avez besoin ni de vos propres images ni d’une clé API supplémentaire.

```plaintext
Clone https://github.com/galacean/kiwi-beat et installe l’Agent Skill kiwi-beat, la CLI et la passerelle de conversion, puis exécute l’exemple examples/neon-drive pour créer une boucle de quatre secondes en pixel art où une voiture de sport file dans la nuit, valide l’animation, ouvre l’aperçu et indique-moi le chemin du fichier.
```

Si l’aperçu ne s’ouvre pas automatiquement, ouvrez dans votre navigateur le fichier `preview/index.html` indiqué par l’agent.

![Au soleil couchant, une voiture de sport en pixel art accélère dans une ville éclairée au néon. Une flamme bleu vif jaillit du pot d’échappement et les immeubles défilent à différentes vitesses.](./neon-drive.webp)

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
