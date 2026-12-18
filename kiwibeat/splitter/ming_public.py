"""Layer splitter on the public ming-image layer model
(``ming-image-0.1-design-layer``) behind the OpenAI image-edits protocol,
written from the providers' public documentation (read 2026-12-15):

- Novita: image layer decoupling API reference
  (docs.novita.ai/api-reference/model-apis-ming-image-layer),
  ``POST https://api.novita.ai/openai/v1/images/edits`` (the default);
- Ant Digital MaaS: model catalog example,
  ``POST https://maas-api.antdigital.com/v1/images/edits`` (set
  ``KIWIBEAT_SPLIT_BASE_URL=https://maas-api.antdigital.com/v1``).

Both take one synchronous ``multipart/form-data`` request with
``Authorization: Bearer <key>``: ``model``, ``prompt`` (required; the layer
plan, or ``DEFAULT_PROMPT``, a front-to-back layer specification), the image as ``image[]``, ``output_format=png``,
``response_format=b64_json`` and, only when ``KIWIBEAT_SPLIT_SIZE`` is set,
``size``. The provider does its own decomposition and prompt handling.

The answer is ``{"data": [{"b64_json": ...} | {"url": ...}, ...], ...}``,
one element per image. Novita documents ``data[0].revised_prompt``: a JSON
string ``{"canvas": [w, h], "regions": [{"category": "Image" |
"BackgroundImage", "bbox": [x1, y1, x2, y2]}, ...]}``. Neither provider
documents the order of ``data`` or whether a layer image is full-canvas, so
this adapter accepts both shapes:

- a layer image the size of the canvas is cropped to its visible pixels;
- a smaller one is placed in its region's box when regions pair with the
  images one to one (or one to one after a leading composite, below);
- otherwise a layer whose aspect matches the canvas is read as a
  full-canvas layer at another resolution; anything else fails.

Without a canvas (no ``revised_prompt``, which is the whole of Ant Digital's
documented answer) nothing says which images are full-canvas, so the canvas
comes from the images: when they all share one size, that size is the
canvas. An image of another size is a cropped layer that cannot be placed
without its box, so the answer fails (as above) rather than having that
image stretched over the reference.

The model's own documentation describes its output as one leading
composite of the whole design, then the layers front-most first with the
background last; Novita's example lists the foreground region before the
background region. So a leading opaque full-canvas image is dropped as the
composite when the regions count one image less, or when another opaque
full-canvas image (the background) follows; the remaining layers are
reversed to bottom-to-top and background layers are moved to the bottom.
The order is still a best guess and only a hint: ``kiwibeat split`` writes
``preserve_layer_order: false``, so the animation model chooses the z
order for these layers.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from . import transport
from .layers import (
    PlacedLayer,
    background_first,
    decode_base64_image,
    is_opaque,
    open_rgba,
    parse_canvas,
    parse_region,
    place_full_canvas,
    place_in_region,
    same_aspect,
    slug,
)
from .public import PublicLayerSplitter, SplitLayers
from .settings import endpoint_url

# Sent when the caller gives no layer plan. It follows the layer model's own plan format (a
# front-to-back list, background last) without fixing the count, so the model picks 4 to 7 layers
# that can move on their own: text glyphs in front, text-free plates under them, the hero intact,
# decorations kept apart by pure transparency, and a clean full-bleed background at the back.
DEFAULT_PROMPT = (
    "Decompose this image into 4 to 7 layers with the following specifications, ordered from "
    "front to back (Layer 1 is the topmost; stacking the layers back to front must reproduce the "
    "design):\n"
    "\n"
    "Layer 1 (and the next layers when needed): the visible text glyphs only, on clean transparent "
    "text-only layers; give each text block its own layer when the blocks sit on different "
    "elements (a headline and a button label).\n"
    "Next layers: each CTA button, offer badge or ribbon that overlaps another element or should "
    "move on its own, as its own layer, with a clean text-free surface reconstructed under its label.\n"
    "Next layer: the main hero product or subject, complete and intact on its own layer, separate "
    "from overlapping badges and buttons and from the background.\n"
    "Next layers: other decorative items; disconnected items on the same plane are separated by "
    "pure transparency, with no invented semi-transparent haze, vignette bridge or shared backing "
    "tint connecting independent objects.\n"
    "Last layer: a clean full-bleed background holding only continuous backdrop gradients, studio "
    "environment, textures and ambient lighting, with no movable foreground objects."
)
_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
_ROLES = {"backgroundimage": "background", "image": "foreground"}


class ImageEditsLayerSplitter(PublicLayerSplitter):
    """``ming`` provider (see the module docstring)."""

    provider = "ming"
    preserves_source_order = False
    needs_text_transcription = True

    def endpoint(self) -> str:
        return endpoint_url(self.settings.base_url, "/images/edits")

    def prompt(self) -> str:
        return self.layers_description or DEFAULT_PROMPT

    def form(self) -> Dict[str, str]:
        fields = {
            "model": self.settings.model,
            "prompt": self.prompt(),
            "output_format": "png",
            "response_format": "b64_json",
        }
        if self.settings.size:
            fields["size"] = self.settings.size
        return fields

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.settings.api_key}"}

    def _decompose(self, upload: bytes, mime: str, source: Tuple[int, int]) -> SplitLayers:
        files = [("image[]", (f"reference.{_EXTENSIONS.get(mime, 'png')}", upload, mime))]
        body = transport.post(
            self.endpoint(), provider=self.provider, secrets=self.settings.secrets(),
            headers=self.headers(), timeout_seconds=self.settings.timeout_seconds,
            data=self.form(), files=files,
        )
        items = body.get("data") if isinstance(body, dict) else None
        if not isinstance(items, list) or not items:
            raise self._error("the answer has no data[] images")
        notes: List[str] = []
        canvas, regions = self._layout(items, notes)
        images = [self._image(index, item) for index, item in enumerate(items)]
        indexes = list(range(len(images)))
        if canvas is None:
            canvas = self._shared_size(images)
        image_canvas = self._image_canvas(images, canvas, regions)
        if not same_aspect(canvas, source):
            notes.append(f"the answer canvas is {canvas[0]}x{canvas[1]} for a {source[0]}x{source[1]} "
                         "reference: layer boxes were scaled per axis")

        # A leading composite of the whole design (see the module docstring).
        if len(images) >= 2 and is_opaque(images[0]) and self._full(images[0], image_canvas):
            paired_after_composite = bool(regions) and len(regions) == len(images) - 1
            background_follows = len(images) >= 3 and any(
                is_opaque(image) and self._full(image, image_canvas) for image in images[1:])
            if paired_after_composite or background_follows:
                notes.append("image 0 is a composite of the whole design and was skipped")
                images, indexes = images[1:], indexes[1:]
        if regions and len(regions) != len(images):
            notes.append(f"the answer describes {len(regions)} regions for {len(images)} layer images; "
                         "regions were not used")
            regions = []
        elif regions and not self._regions_pair_with_images(images, regions, image_canvas):
            notes.append("the answer regions do not match the layer images; regions were not used")
            regions = []

        layers: List[PlacedLayer] = []
        for position, (index, image) in enumerate(zip(indexes, images)):
            region = regions[position] if regions else None
            category = region.get("category") if region else None
            placed = self._place(index, image, region, canvas, image_canvas, source)
            if placed is None:
                notes.append(f"layer {index} is empty and was dropped")
                continue
            crop, box = placed
            role = self._role(category, image, image_canvas)
            layers.append(PlacedLayer(image=crop, box=box, role=role, provider_index=index,
                                      category=category if isinstance(category, str) else None))
        # Front-most first in the answer -> bottom to top; backgrounds at the bottom.
        layers = background_first(list(reversed(layers)))
        return SplitLayers(canvas_size=source, layers=layers, order_documented=False, notes=notes)

    # --- answer parts ---------------------------------------------------------------

    def _layout(self, items: List[Any], notes: List[str]) -> Tuple[Optional[Tuple[int, int]], List[dict]]:
        """``(canvas, regions)`` from ``data[0].revised_prompt`` (None / [] when absent or unreadable)."""
        raw = items[0].get("revised_prompt") if isinstance(items[0], dict) else None
        if raw is None:
            return None, []
        try:
            layout = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            notes.append("data[0].revised_prompt is not JSON; layer boxes come from the images")
            return None, []
        if not isinstance(layout, dict):
            return None, []
        canvas = parse_canvas(layout.get("canvas"))
        regions = []
        for row in layout.get("regions") or []:
            if isinstance(row, dict):
                regions.append({"category": row.get("category"), "box": parse_region(row.get("bbox"))})
        if canvas is None and regions:
            notes.append("the regions come without a canvas size; layer boxes come from the images")
            regions = []
        return canvas, regions

    def _image(self, index: int, item: Any) -> Any:
        if not isinstance(item, dict):
            raise self._error(f"data[{index}] is not an object")
        try:
            if isinstance(item.get("b64_json"), str) and item["b64_json"]:
                return open_rgba(decode_base64_image(item["b64_json"]))
            if isinstance(item.get("url"), str) and item["url"]:
                raw = transport.download(item["url"], provider=self.provider, secrets=self.settings.secrets())
                return open_rgba(raw)
        except ValueError as exc:
            raise self._error(f"data[{index}] is not a readable image: {exc}") from None
        raise self._error(f"data[{index}] has neither b64_json nor url")

    def _shared_size(self, images: List[Any]) -> Tuple[int, int]:
        """The canvas of an answer that gives none: the size every layer image
        shares. Every layer fits in the canvas, so only the largest image can
        be full-canvas; a smaller one is a cropped layer with no box."""
        sizes = [tuple(image.size) for image in images]
        canvas = max(sizes, key=lambda size: size[0] * size[1])
        for index, size in enumerate(sizes):
            if size != canvas:
                raise self._error(
                    f"layer {index} is {size[0]}x{size[1]}, the largest layer image is {canvas[0]}x{canvas[1]} "
                    "and the answer gives no canvas or box to place it")
        return canvas

    @staticmethod
    def _image_canvas(images: List[Any], canvas: Tuple[int, int], regions: List[dict]) -> Tuple[int, int]:
        """Full-canvas pixel size of the returned images. Live ``ming`` endpoints
        report the input reference size in ``revised_prompt.canvas`` (e.g.
        ``864x1152``) while returning every layer as a full-canvas PNG on the
        model's diffusion grid (e.g. ``896x1194``, same aspect)."""
        sizes = {tuple(image.size) for image in images}
        if len(sizes) == 1:
            only = next(iter(sizes))
            if only == tuple(canvas):
                return only
            if same_aspect(only, canvas) and (len(images) >= 2 or not regions):
                return only
        return canvas

    @classmethod
    def _regions_pair_with_images(cls, images: List[Any], regions: List[dict],
                                  image_canvas: Tuple[int, int]) -> bool:
        """False when a full-canvas image's opacity contradicts the paired
        region's category (for example when the planner listed ``BackgroundImage``
        first while ``data[]`` returned front-most layers first and the opaque
        background last)."""
        for image, region in zip(images, regions):
            if not cls._full(image, image_canvas):
                continue
            raw = region.get("category")
            if not isinstance(raw, str) or not raw.strip():
                continue
            is_bg_cat = _ROLES.get(raw.strip().lower()) == "background"
            if is_bg_cat != is_opaque(image):
                return False
        return True

    @staticmethod
    def _full(image: Any, image_canvas: Tuple[int, int]) -> bool:
        """Covers the whole canvas."""
        return tuple(image.size) == tuple(image_canvas)

    def _place(self, index: int, image: Any, region: Optional[dict], canvas: Tuple[int, int],
               image_canvas: Tuple[int, int], source: Tuple[int, int]):
        size = tuple(image.size)
        if size == tuple(image_canvas):
            return place_full_canvas(image, canvas=image_canvas, source=source)
        if region and region.get("box"):
            return place_in_region(image, region["box"], canvas=canvas, source=source)
        if same_aspect(size, canvas):
            # The same canvas at another resolution.
            return place_full_canvas(image, canvas=size, source=source)
        raise self._error(
            f"layer {index} is {size[0]}x{size[1]}, the canvas is {canvas[0]}x{canvas[1]} and the "
            "answer gives no box for it")

    @classmethod
    def _role(cls, category: Any, image: Any, image_canvas: Tuple[int, int]) -> str:
        if cls._full(image, image_canvas) and is_opaque(image):
            return "background"
        if isinstance(category, str) and category.strip():
            role = _ROLES.get(category.strip().lower(), slug(category, "foreground"))
            if role == "background" and cls._full(image, image_canvas) and not is_opaque(image):
                return "foreground"
            return role
        return "foreground"
