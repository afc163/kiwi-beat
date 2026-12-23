# Créer et modifier

## Agent Skill

[Installer le Skill et voir la course de nuit en une seule demande](../getting-started/)

Copiez ou liez `skills/kiwi-beat` à l’un des emplacements suivants. L’agent de programmation écrit le DSL. La CLI locale se charge uniquement de préparer le contexte, de valider le brouillon et d’exporter l’aperçu. Elle n’a donc pas besoin d’une autre clé de modèle.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> Anime le cadeau avec KiwiBeat en boucle sur quatre secondes. Fais-le rebondir à l’atterrissage avec des confettis derrière lui. Affiche le bouton en dernier et exporte un aperçu.

[Calques d’image](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

Pour un modèle compatible avec OpenAI, définissez ces variables d’environnement dans le terminal. Transmettez la clé uniquement par ce moyen. Cet exemple crée une bannière à partir de texte.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## Changer l’image et la durée

Lancez d’abord l’exemple du cadeau dans [Démarrer](../getting-started/). Les deux requêtes utilisent `out/celebration-gift/final.json` comme `base_dsl`.

`replacement_assets` remplace l’image de `gift` et `meta_overrides` fixe la durée totale à 3 s. En l’absence de `edit_instruction`, `prepare` renvoie ici `code_only: true`. Omettez `--input` dans `check`.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## Ajuster un seul calque

`target_layers` limite la modification à `gift`. Le script suit `edit_instruction` et ajuste l’échelle pour que la nouvelle image, plus grande, tienne dans l’espace initial. `meta_overrides` porte la durée à 5 s.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [Guide de la CLI](../cli/)
