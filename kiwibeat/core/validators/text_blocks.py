"""Return every ``type=text`` layer in the canonical nested ``text`` shape.

The model (and ``text_layers``) write text style flat on the layer
(``content/size/color/...``); the converter's IR serialization accepts that as
a backward-compatible form, but its canonical ``to_dict`` output nests the same
fields under ``layer["text"]`` (image -> ``asset``, text -> ``text``, particle
-> ``particle``), and downstream lint rejects a text layer without that block
(A011). This deterministic pass moves the flat fields into the block and
removes them from the layer. When a block already exists it wins, exactly as
in ``from_dict``, so the Lottie output does not change.

Generation pipelines run it right after parsing each model response, so every
validator and repair sees the shape that is returned; readers go through
``text_fields`` / ``set_text_field``, which apply the same block-first rule.

``line_height`` is no longer part of our output: the splitter's text items have
no such field and downstream (GE) does not read it, so it is stripped from both
shapes here and the converter falls back to its 1.2 x size default.
"""

from __future__ import annotations

from typing import Any, Dict, List

# The keys ``serialization._text_to_dict`` emits, in that order, minus
# ``line_height`` (see the module docstring); these match the splitter's
# ``text_layers`` items (content/font_family/font_size/color/align/letter_spacing).
TEXT_BLOCK_KEYS = ("content", "font", "size", "color", "align", "letter_spacing")
_NUMERIC_KEYS = ("size", "letter_spacing")
# Stripped from the flat layer and the nested block wherever they appear.
_DROPPED_KEYS = ("line_height",)
# ``serialization._text_from_dict`` defaults for the fields downstream lint
# requires inside the block (A013-A015). Filling them changes nothing for our
# converter, which would apply the same defaults.
_REQUIRED_DEFAULTS = {"content": "", "size": 16.0, "color": "#000000"}


def _block_value(key: str, value: Any) -> Any:
    if key in _NUMERIC_KEYS and isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return value
    return value


def _drop_unsupported(layer: Dict[str, Any]) -> List[str]:
    """Remove ``_DROPPED_KEYS`` from *layer* and its dict ``text`` block."""
    block = layer.get("text")
    holders = [layer, block] if isinstance(block, dict) else [layer]
    dropped: List[str] = []
    for key in _DROPPED_KEYS:
        found = [holder.pop(key) for holder in holders if key in holder]
        if found:
            dropped.append(key)
    return dropped


def text_fields(layer: Dict[str, Any]) -> Dict[str, Any]:
    """The text values *layer* renders with, keyed like ``TEXT_BLOCK_KEYS``.

    Same rule as ``from_dict``: a non-null ``text`` block wins and the flat
    fields are ignored; only without a block are the flat fields used. A
    malformed (non-dict) block yields ``{}``. Missing keys stay missing, so the
    caller applies the serializer default it needs.
    """
    block = layer.get("text")
    if block is None:
        return {key: layer[key] for key in TEXT_BLOCK_KEYS if key in layer}
    if not isinstance(block, dict):
        return {}
    return {key: block[key] for key in TEXT_BLOCK_KEYS if key in block}


def set_text_field(layer: Dict[str, Any], key: str, value: Any) -> None:
    """Write *value* where ``text_fields`` reads it: into the ``text`` block when
    there is one (keys kept in serializer order), otherwise on the layer."""
    block = layer.get("text")
    if key not in TEXT_BLOCK_KEYS or not isinstance(block, dict):
        layer[key] = value
        return
    block[key] = value
    rank = {name: i for i, name in enumerate(TEXT_BLOCK_KEYS)}
    for name in sorted(block, key=lambda name: rank.get(name, len(rank))):
        block[name] = block.pop(name)


def _text_layers(layers: Any):
    if not isinstance(layers, list):
        return
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        if layer.get("type") == "text":
            yield layer
        yield from _text_layers(layer.get("children"))


def normalize_text_blocks(dsl: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Mutate *dsl* in place; return one row per text layer that changed."""
    if not isinstance(dsl, dict):
        return []
    rows = (_normalize_layer(layer) for layer in list(_text_layers(dsl.get("layers"))))
    return [row for row in rows if row]


def collapse_text_blocks(dsl: Dict[str, Any]) -> List[Any]:
    """Edit bases only: fold a nested ``text`` block back into the flat fields.

    A base we returned earlier carries both shapes; showing both to the model
    invites it to edit one and leave the other stale (``from_dict`` reads the
    nested block, so a flat-only edit would be lost). The block's values win,
    because that is what the base rendered (a flat key the block lacks is
    dropped, since ``from_dict`` used the default for it). ``line_height`` is
    removed first so the model never sees it. Blocks with other keys outside
    the serializer's set are kept as they are. ``normalize_text_blocks`` re-adds
    the block (nested only) before the result is returned.
    """
    collapsed: List[Any] = []
    if not isinstance(dsl, dict):
        return collapsed
    for layer in list(_text_layers(dsl.get("layers"))):
        _drop_unsupported(layer)
        block = layer.get("text")
        if not isinstance(block, dict) or set(block) - set(TEXT_BLOCK_KEYS):
            continue
        # Mirror exactly what ``from_dict`` rendered: block keys, defaults for the rest.
        for key in TEXT_BLOCK_KEYS:
            if key in block:
                layer[key] = block[key]
            else:
                layer.pop(key, None)
        del layer["text"]
        collapsed.append(layer.get("id"))
    return collapsed


def _normalize_layer(layer: Dict[str, Any]) -> Dict[str, Any]:
    dropped = _drop_unsupported(layer)
    block = layer.get("text")
    only_dropped = {"layer_id": layer.get("id"), "action": "dropped", "dropped": dropped} if dropped else {}
    if block is not None and not isinstance(block, dict):
        # A non-dict block is malformed input, not ours to reinterpret.
        return only_dropped
    flat = [key for key in TEXT_BLOCK_KEYS if key in layer]
    if isinstance(block, dict):
        # ``from_dict`` ignores flat fields once a block exists; drop them.
        for key in flat:
            del layer[key]
        if not flat:
            return only_dropped
        row = {"layer_id": layer.get("id"), "action": "flat_dropped", "keys": flat}
        if dropped:
            row["dropped"] = dropped
        return row
    block = {key: _block_value(key, layer.pop(key)) for key in flat}
    defaulted = [key for key in _REQUIRED_DEFAULTS if key not in block]
    for key in defaulted:
        block[key] = _REQUIRED_DEFAULTS[key]
    layer["text"] = block
    row: Dict[str, Any] = {"layer_id": layer.get("id"), "action": "block_added"}
    if defaulted:
        row["defaulted"] = defaulted
    if dropped:
        row["dropped"] = dropped
    return row
