import pytest

from kiwibeat.core.errors import SvgPatternError, ValidationError
from kiwibeat.core.validators.svg_assets import validate_svg_assets


_VALID_SVG = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><rect width='10' height='10'/></svg>"


def _layer(layer_id="L1", source="llm_svg", svg=_VALID_SVG, fmt="svg"):
    return {
        "id": layer_id,
        "name": layer_id,
        "type": "layer",
        "width": 10,
        "height": 10,
        "description": {"self": "", "composite": ""},
        "time_range": [0, 1],
        "asset": {"source": source, "format": fmt, "svg": svg},
    }


def _dsl(layers):
    return {"meta": {"name": "t", "duration": 1, "fps": 30, "width": 10, "height": 10, "loop": False}, "layers": layers}


def test_valid_svg_passes():
    validate_svg_assets(_dsl([_layer()]))


def test_user_source_disallowed_by_default():
    layer = _layer(source="user", svg="")
    layer["asset"] = {"source": "user", "url": "http://x/a.png"}
    with pytest.raises(ValidationError, match="user"):
        validate_svg_assets(_dsl([layer]))


def test_user_source_allowed_in_mixed_mode():
    layer = _layer()
    user_layer = _layer("L2")
    user_layer["asset"] = {"source": "user", "url": "http://x/a.png"}
    validate_svg_assets(_dsl([layer, user_layer]), allow_mixed=True)


def test_missing_asset_raises():
    bad = _layer()
    bad.pop("asset")
    with pytest.raises(ValidationError, match="asset"):
        validate_svg_assets(_dsl([bad]))


def test_prohibited_pattern_raises():
    bad = _layer(svg="<svg><script>alert(1)</script></svg>")
    with pytest.raises(SvgPatternError):
        validate_svg_assets(_dsl([bad]))


def test_format_not_svg_raises():
    bad = _layer(fmt="png")
    with pytest.raises(ValidationError, match="format"):
        validate_svg_assets(_dsl([bad]))


def test_non_layer_types_skipped():
    null_layer = {
        "id": "N", "name": "N", "type": "null",
        "width": 0, "height": 0, "description": {"self": "", "composite": ""},
        "time_range": [0, 1],
    }
    validate_svg_assets(_dsl([null_layer]))  # no error
