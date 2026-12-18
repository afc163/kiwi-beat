# Introduction au DSL d’animation

KiwiBeat utilise un langage dédié à l’animation (DSL) que l’IA et les artistes peuvent modifier. Le fichier JSON décrit le canevas, les calques et leurs variations. On peut ainsi régler séparément la chute, la compression et le rebond.

## De la demande à la lecture

`prepare` lit `request.json` et écrit les règles dans `ctx/system_prompt.md`. `check` valide le brouillon du modèle ou du script selon le contexte. `convert` exporte via Design Bridge.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## Canevas et calques

### meta

Nom, dimensions en pixels, `duration` en secondes, `fps` en images par seconde et `loop` pour la répétition.

### layers[]

Identifiant `id` unique, nom, dimensions, description et `time_range` en secondes. `layer` désigne une image, `text` un texte et `null` un groupe.

### parent · children

Placez chaque enfant dans `children` et indiquez l’identifiant du groupe dans `parent`. Dans [`celebration-gift`](../getting-started/), le groupe `cta` redimensionne le bouton et son texte ensemble.

### position · anchor

Position du point d’ancrage dans le repère du parent. À parent égal, un z initial plus élevé passe devant. Fixez l’ancrage en coordonnées locales.

### rotation · scale · opacity

Rotation en degrés, `[1, 1, 1]` pour la taille d’origine et opacité de 0 à 1 par enfant.

## Lire un segment de mise à l’échelle

Une propriété fixe utilise `a: false` et `value`. L’ancrage est au milieu du bord inférieur du cadeau de 377 × 392 px.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

Une propriété animée utilise `a: true` et `animation`. Voici le segment `gift.scale.animation[2]` du calque `gift` présenté en accueil.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` indique les temps en secondes. En 80 ms, la largeur passe de 94 à 108 % et la hauteur de 107 à 92 %. `easing` définit les points de contrôle d’une courbe de Bézier cubique.

## Validation et réutilisation

Enchaînez les segments sans trou. Si le calque est visible, `end` doit correspondre au `start` suivant. Reprenez les URL de `ctx/context.json` → `layers[].slot_url`. Gardez les particules au premier niveau et respectez `particle_contract.writable`.

Conservez le DSL validé, `ctx/` et les ressources pour les retouches. Vous pouvez réutiliser les outils ci-dessous.

## Exécuter un fichier DSL complet

Après l’installation décrite dans [Démarrer](../getting-started/), ouvrez [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json). Son unique calque de texte monte de 48 pixels quand y passe de 224 à 176 en une seconde dans `position.animation`. Il redescend la seconde suivante.

Exécutez ces commandes à la racine sans image ni clé de modèle. Ouvrez `out/title/preview/index.html`. Pour monter plus haut, remplacez les deux `176` par `144` dans une copie, validez et exportez à nouveau.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[Spécification du DSL d’animation](../motion-dsl/) · [Modifier l’animation du cadeau](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
