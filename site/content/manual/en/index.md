## KiwiBeat

Use AI to turn a prompt, an image or a set of layers into an animation you can edit. Want a button to appear half a second later? Shift its keyframes without changing the timing of other layers.

> **Make a gift box bounce**
>
> The included `make_raw.py` script writes the animation locally. Preview a four-second loop of the box bouncing, stars bursting and confetti falling.
>
> Python 3.9+ · Node.js 20.19+ · No model API key needed
>
> [Get started](./getting-started/) [Browse all examples](./examples/)

## Start with what you have

- [Describe the motion](./generation/) Ask your agent to move a title slowly upward, then bounce it back into place.
- [Split a poster](./layers/#ming-gemini) Use Ming or Gemini to separate the background, product and button into layers.
- [Import layers](./layers/) List images from back to front. Set the position and size of each one on the canvas.
- [Edit one keyframe](./edit-motion/) Increase the box’s squash on landing from 8% to 20% without changing when it rebounds.

## Choose a workflow

| Who writes the DSL? | Steps |
| --- | --- |
| You, your coding agent or a local script such as `make_raw.py`. The CLI needs no model key. | `prepare` → Write a draft → `check` → `convert` |
| The model configured in the CLI. Set its endpoint, API key and model name. | `generate` → `convert` |

## Keep the source files

The gift example writes to `out/celebration-gift/`. Keep `final.json`, the editable motion source (DSL), and `ctx/`, the context for validation and particle binding, alongside the original artwork.

- [Motion DSL basics](./dsl-guide/) Change two values in `title.json` to make the title rise higher.
- [Motion DSL specification](./motion-dsl/) Look up layer and keyframe fields or download the JSON Schema.
- [CLI reference](./cli/) Find commands for validation and export, and trace errors to a layer or field.

## Preview and export

Open `preview/index.html` in the output folder and switch between players to compare the same animation.

- **Lottie** shows ordinary layers, including the bouncing box and the button.
- **Galacean Effects** also plays particles, including confetti and stars.

[Design Bridge](https://galacean.github.io/design-bridge/en/manual/kiwi-beat/) · [GitHub](https://github.com/galacean/kiwi-beat)
