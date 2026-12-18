"""Validate non-SVG image assets produced by retrieval or user input."""

from __future__ import annotations

from typing import Any, Dict, Iterable

from ..errors import ValidationError


def _iter_layers(layers: Iterable[Dict[str, Any]]):
    for layer in layers or []:
        yield layer
        yield from _iter_layers(layer.get("children") or [])


def validate_image_assets(dsl: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(dsl, dict):
        raise ValidationError(f"the DSL must be an object, got {type(dsl).__name__}",
                              model_feedback=f"DSL 顶层应为对象,实际: {type(dsl).__name__}")

    for layer in _iter_layers(dsl.get("layers") or []):
        if layer.get("type") != "layer":
            continue
        layer_id = layer.get("id") or layer.get("name") or "<unknown>"
        asset = layer.get("asset")
        if not isinstance(asset, dict):
            continue
        if asset.get("source") != "retrieved":
            continue

        url = asset.get("url")
        if not isinstance(url, str) or not url:
            raise ValidationError(f"Layer {layer_id} has source=retrieved but no url",
                                  model_feedback=f"Layer {layer_id} source=retrieved 但缺少 url")
        # Inline SVG never rides in a url: it would skip the SVG check, which
        # reads asset.svg of source=llm_svg only.
        stripped = url.lstrip()
        if stripped.startswith("<") or stripped[:len("data:image/svg")].lower() == "data:image/svg":
            raise ValidationError(
                f"Layer {layer_id} source=retrieved: the url must not be an inline SVG; drawn shapes use "
                "source=llm_svg with the SVG in asset.svg",
                model_feedback=(f"Layer {layer_id} source=retrieved 的 url 不能是内联 SVG；"
                                "自绘图形请用 source=llm_svg，SVG 写在 asset.svg 中"),
            )
        if asset.get("svg"):
            raise ValidationError(f"Layer {layer_id} source=retrieved must not have svg",
                                  model_feedback=f"Layer {layer_id} source=retrieved 不应包含 svg")
        if asset.get("format") not in (None, ""):
            raise ValidationError(f"Layer {layer_id} source=retrieved must have an empty format",
                                  model_feedback=f"Layer {layer_id} source=retrieved 的 format 应为空")

    return dsl
