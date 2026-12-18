"""Particle region width/height keep the input aspect ratio (uniform scale only)."""

from __future__ import annotations


import pytest

from kiwibeat.core.errors import ValidationError
from kiwibeat.core.particle_contract import (
    PARTICLE_SYSTEM_INSTRUCTIONS,
    normalize_particle_effects,
    validate_and_restore_particle_dsl,
)

from .test_particle_generation import _model_dsl, _particle_effects, _validate

ASPECT_LINE = "粒子区域的宽高比必须保持输入值，只能整体等比缩放和移动 position，不能单独拉伸某一边"


def _effects(width, height):
    effects = _particle_effects()
    effects[0]["particle_layers"][0].update(width=width, height=height)
    return effects


def _model(width, height, position=(220, 180, 2)):
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1].update(width=width, height=height,
                              position={"a": False, "value": list(position)})
    return model


def _validate_on(model, effects, canvas):
    model["meta"].update(width=canvas[0], height=canvas[1])
    return validate_and_restore_particle_dsl(
        model, particle_effects=normalize_particle_effects(effects), canvas_size=canvas)


def _aspect_rows(audit):
    return [item for item in audit["restored_read_only_fields"]
            if item.get("reason") == "particle_aspect_restored"]


def test_one_sided_stretch_is_restored_to_input_size():
    # Real case: 750x1624 preview fitted into an 800x609 canvas → 281.25x609;
    # the model widened only X to the full canvas.
    effects = _effects(281.25, 609)
    trusted, audit = _validate_on(_model(800, 609, (400, 304.5, 2)), effects, (800, 609))
    particle = trusted["layers"][1]
    assert (particle["width"], particle["height"]) == (281.25, 609)
    assert particle["position"]["value"] == [400.0, 304.5, 2.0]   # centre kept
    [row] = _aspect_rows(audit)
    assert row == {"layer_id": particle["id"], "path": "width/height", "from": [800.0, 609.0],
                   "to": [281.25, 609], "reason": "particle_aspect_restored"}
    assert not any(c["path"] in ("width", "height") for c in audit["applied_changes"])


def test_restored_box_uses_smaller_factor_and_fits_inside_model_box():
    trusted, audit = _validate(_model(400, 225), _effects(200, 150))   # x2 wide, x1.5 tall
    particle = trusted["layers"][1]
    assert (particle["width"], particle["height"]) == (300, 225)
    assert abs(particle["width"] / particle["height"] - 200 / 150) < 1e-9
    assert _aspect_rows(audit)[0]["to"] == [300, 225]
    assert {c["path"]: c["to"] for c in audit["applied_changes"]}["width"] == 300


def test_uniform_scale_passes_unchanged():
    trusted, audit = _validate(_model(300, 225), _effects(200, 150))
    assert (trusted["layers"][1]["width"], trusted["layers"][1]["height"]) == (300, 225)
    assert _aspect_rows(audit) == []


def test_deviation_within_one_percent_is_kept():
    trusted, audit = _validate(_model(301.5, 225), _effects(200, 150))   # +0.5 %
    assert (trusted["layers"][1]["width"], trusted["layers"][1]["height"]) == (301.5, 225)
    assert _aspect_rows(audit) == []


def test_caps_still_apply_before_restoring():
    with pytest.raises(ValidationError, match="over the safe limit") as caught:
        _validate(_model(1700, 150), _effects(200, 150))
    assert "安全上限" in caught.value.model_feedback


def test_prompt_states_aspect_rule():
    assert ASPECT_LINE in PARTICLE_SYSTEM_INSTRUCTIONS


