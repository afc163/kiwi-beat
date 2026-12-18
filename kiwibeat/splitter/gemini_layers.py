"""Layer splitter on the Gemini API image model "Nano Banana 3"
(``gemini-nano-banana-3``), written from Google's public documentation
(Gemini API image generation guide, "Layer decomposition"; Interactions API
reference; read 2026-12-15).

The call (one synchronous ``POST <base>/interactions``, header
``x-goog-api-key``; ``Api-Revision`` as in the guide's examples)::

    {"model": "gemini-nano-banana-3",
     "input": [{"type": "image", "mime_type": "image/png", "data": "<base64>"},
               {"type": "text", "text": "<decomposition prompt>"}],
     "generation_config": {"thinking_level": "high"},
     "response_format": {"type": "image", "mime_type": "image/png",
                         "aspect_ratio": "<closest to the reference>", "image_size": "1K" | "2K"}}

Layer decomposition is prompt-driven. The guide documents the answer as
3 to 6 full-canvas registered PNG layers, background first ("Layer 0 ... the
inpainted background"; stack layer 0 at the bottom and layers 1 to N above
it), foreground layers transparent RGBA at their original position and
scale, no boxes or labels. ``response_format.background`` is left out, as
the guide says for decomposition (``transparent`` would also clear the
background layer). The layers are read from ``steps[]`` of type
``model_output``, content blocks of type ``image`` (base64 ``data``).

Each layer is cropped to its visible pixels; its box (mapped from the
returned canvas to the reference image's size) is its position. Text in the
image stays raster inside the layers: no text layers are reported.

The layers are kept in the documented bottom-to-top order, as a hint only:
the answer is generated and may not follow its guide, so
``preserves_source_order`` is False and ``kiwibeat split`` writes
``preserve_layer_order: false`` (as for ``ming``): the animation model
chooses the z order.
"""

from __future__ import annotations

from typing import Any, List, Tuple

from . import transport
from .layers import (
    PlacedLayer,
    closest_choice,
    decode_base64_image,
    open_rgba,
    place_full_canvas,
    same_aspect,
)
from .public import PublicLayerSplitter, SplitLayers
from .settings import endpoint_url

# Header value of the guide's REST examples.
API_REVISION = "2026-05-20"
# response_format.aspect_ratio values the guide lists.
ASPECT_RATIOS = ("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9",
                 "1:8", "8:1", "1:4", "4:1")
# Statuses of an interaction that did not produce a result.
FAILED_STATUSES = ("failed", "cancelled", "incomplete", "requires_action", "requires_continuation",
                   "in_progress")

PROMPT = (
    "Decompose this image into separate full-canvas registered layers for animation, at most 6. "
    "Layer 0 is the background with every foreground element removed and the gaps filled in. "
    "Each following layer isolates one foreground element, or one group of elements that belong "
    "together (for example one line of text), on a fully transparent background at its original "
    "position and scale. Order the layers from bottom to top. Keep every layer the size of the "
    "canvas and do not add, restyle or move anything."
)


class GeminiLayerSplitter(PublicLayerSplitter):
    """``gemini`` provider (see the module docstring)."""

    provider = "gemini"
    # The order is documented (background first), but it is a generated
    # answer: the order is a hint, not kept (see the module docstring).
    preserves_source_order = False
    needs_text_transcription = True

    def endpoint(self) -> str:
        return endpoint_url(self.settings.base_url, "/interactions")

    def prompt(self) -> str:
        if self.layers_description:
            return f"{PROMPT}\nLayer plan: {self.layers_description}"
        return PROMPT

    def request_body(self, upload: bytes, mime: str, source: Tuple[int, int]) -> dict:
        import base64

        return {
            "model": self.settings.model,
            "input": [
                {"type": "image", "mime_type": mime, "data": base64.b64encode(upload).decode("ascii")},
                {"type": "text", "text": self.prompt()},
            ],
            "generation_config": {"thinking_level": "high"},
            "response_format": {
                "type": "image",
                "mime_type": "image/png",
                "aspect_ratio": closest_choice(source, ASPECT_RATIOS),
                "image_size": "1K" if max(source) <= 1024 else "2K",
            },
        }

    def headers(self) -> dict:
        return {
            "x-goog-api-key": self.settings.api_key,
            "Content-Type": "application/json",
            "Api-Revision": API_REVISION,
        }

    def _decompose(self, upload: bytes, mime: str, source: Tuple[int, int]) -> SplitLayers:
        body = transport.post(
            self.endpoint(), provider=self.provider, secrets=self.settings.secrets(),
            headers=self.headers(), timeout_seconds=self.settings.timeout_seconds,
            json_body=self.request_body(upload, mime, source),
        )
        images = self._images(body)
        notes: List[str] = []
        layers: List[PlacedLayer] = []
        for index, data in enumerate(images):
            try:
                image = open_rgba(decode_base64_image(data))
            except ValueError as exc:
                raise self._error(f"layer {index} is not a readable image: {exc}") from None
            canvas = image.size
            if not same_aspect(canvas, source):
                notes.append(
                    f"layer {index} came back {canvas[0]}x{canvas[1]} for a {source[0]}x{source[1]} "
                    "reference: its box was scaled per axis")
            placed = place_full_canvas(image, canvas=canvas, source=source)
            if placed is None:
                notes.append(f"layer {index} is empty and was dropped")
                continue
            crop, box = placed
            layers.append(PlacedLayer(image=crop, box=box, role="background" if index == 0 else "foreground",
                                      provider_index=index))
        return SplitLayers(canvas_size=source, layers=layers, order_documented=True, notes=notes)

    def _images(self, body: Any) -> List[str]:
        """Base64 data of every image block of the ``model_output`` steps, in order."""
        if not isinstance(body, dict):
            raise self._error("the answer is not a JSON object")
        errors = [row.get("message") for row in body.get("errors") or [] if isinstance(row, dict)]
        status = body.get("status")
        if status in FAILED_STATUSES or (errors and status != "completed"):
            detail = "; ".join(str(text) for text in errors if text)[:300]
            raise self._error(f"the interaction ended with status {status!r}" + (f": {detail}" if detail else ""))
        images: List[str] = []
        texts: List[str] = []
        steps = body.get("steps")
        for step in steps if isinstance(steps, list) else []:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            content = step.get("content")
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and isinstance(block.get("text"), str):
                    texts.append(block["text"])
                if block.get("type") != "image":
                    continue
                if isinstance(block.get("data"), str) and block["data"]:
                    images.append(block["data"])
                elif block.get("uri"):
                    raise self._error("an image came back as a link instead of inline data")
        if not images:
            said = " ".join(" ".join(texts).split())[:200]
            raise self._error(f"the answer holds no image (status {status!r})"
                              + (f"; the model wrote: {said}" if said else ""))
        return images
