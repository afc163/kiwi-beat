## KiwiBeat

Utilisez l’IA pour créer une animation modifiable à partir de texte, d’une image ou de calques. Pour retarder l’apparition d’un bouton d’une demi-seconde, décalez ses images clés sans toucher au rythme des autres calques.

> **Faites rebondir un cadeau**
>
> Le script fourni `make_raw.py` crée l’animation sur votre ordinateur. Dans la boucle de quatre secondes, le paquet rebondit, les étoiles scintillent et les confettis tombent.
>
> Python 3.9+ · Node.js 20.19+ · Aucune clé de modèle requise
>
> [Démarrer](./getting-started/) [Tous les exemples](./examples/)

## Partez de votre contenu

- [Décrire le mouvement](./generation/) Demandez à votre agent de faire monter le titre lentement, puis de le ramener à sa place avec un rebond.
- [Décomposer une affiche](./layers/#ming-gemini) Avec Ming ou Gemini, séparez le fond, le produit et le bouton en trois calques.
- [Importer des calques](./layers/) Listez les images de l’arrière-plan au premier plan, puis fixez leur position et leur taille.
- [Modifier une image clé](./edit-motion/) Faites passer l’écrasement du paquet à l’impact de 8 % à 20 % sans décaler le rebond.

## Choisir une méthode

| Qui écrit le DSL ? | Étapes |
| --- | --- |
| Vous, un agent ou un script local comme `make_raw.py`. La CLI n’a pas besoin de clé de modèle. | `prepare` → Rédiger le brouillon → `check` → `convert` |
| Le modèle appelé par la CLI. Configurez l’adresse de l’API, la clé et le nom du modèle. | `generate` → `convert` |

## Conserver les fichiers sources

L’exemple écrit dans `out/celebration-gift/`. Conservez avec les images d’origine le fichier source modifiable `final.json` (DSL) et le dossier `ctx/` qui sert à valider l’animation et à associer les particules.

- [Introduction au DSL d’animation](./dsl-guide/) Modifiez deux valeurs de `title.json` pour faire monter le titre plus haut.
- [Spécification du DSL d’animation](./motion-dsl/) Consultez les champs des calques et des images clés et téléchargez le schéma JSON.
- [Guide de la CLI](./cli/) Retrouvez les commandes de validation et d’export et identifiez le calque ou le champ en erreur.

## Aperçu et export

Ouvrez `preview/index.html` dans le dossier de sortie et changez de lecteur pour comparer les rendus.

- **Lottie** affiche les calques ordinaires, dont le cadeau qui rebondit et le bouton qui apparaît.
- **Galacean Effects** affiche aussi les particules, comme les confettis et les étoiles.

[Design Bridge](https://galacean.github.io/design-bridge/fr/manual/kiwi-beat/) · [GitHub](https://github.com/galacean/kiwi-beat)
