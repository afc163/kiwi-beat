"""Inline SVG data URIs in an edit base (GE -> IR -> DSL round trip) restore to llm_svg."""

import base64
import copy
import io
import json
from pathlib import Path
from urllib.parse import quote

import pytest
from PIL import Image

from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import EditError
from kiwibeat.core.image_resources import ImageResources
from kiwibeat.orchestrator import normalize_for_run
from kiwibeat.pipelines.edit_common import prepare_edit_base
from kiwibeat.core.types import AgentInput
from kiwibeat.core.validators.inline_svg import MAX_INLINE_SVG_BYTES, restore_inline_svg_assets
from kiwibeat.core.validators.svg_assets import validate_svg_assets

FIXTURES = Path(__file__).parent / "fixtures" / "edit_bases"


def _edit_base(name):
    """The fixture's DSL (meta + layers), without its ``note``."""
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return {key: value for key, value in data.items() if key != "note"}


_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 20 12' width='20' height='12'>"
    "<defs><radialGradient id='halo'><stop offset='0' stop-color='#FFF'/>"
    "<stop offset='1' stop-color='#FFF' stop-opacity='0'/></radialGradient></defs>"
    "<rect width='20' height='12' rx='6' fill='url(#halo)'/></svg>"
)


def _percent_uri(svg, params=";charset=utf-8"):
    return f"data:image/svg+xml{params}," + quote(svg, safe="")


def _base64_uri(svg, params=";base64"):
    return f"data:image/svg+xml{params}," + base64.b64encode(svg.encode("utf-8")).decode()


def _png_uri():
    buffer = io.BytesIO()
    Image.new("RGBA", (20, 12), (210, 30, 70, 150)).save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def _layer(layer_id, url, **asset):
    return {
        "id": layer_id, "name": layer_id, "type": "layer", "width": 20, "height": 12,
        "description": {"self": layer_id, "composite": ""},
        "parent": None, "children": [], "time_range": [0, 4],
        "position": {"a": False, "value": [50, 30, 1]},
        "anchor": {"a": False, "value": [10, 6, 0]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "scale": {"a": False, "value": [1, 1, 1]},
        "opacity": {"a": False, "value": 1},
        "asset": {"source": "user", "url": url, "prompt": "", **asset},
    }


def _base(*layers):
    return {
        "meta": {"name": "test", "width": 100, "height": 60, "duration": 4, "fps": 30, "loop": True},
        "layers": list(layers),
    }


def _restore_one(url):
    base = _base(_layer("halo", url))
    assert restore_inline_svg_assets(base) == ["halo"]
    return base["layers"][0]["asset"]


# ---- positive forms -------------------------------------------------------


@pytest.mark.parametrize("url", [
    _percent_uri(_SVG),
    _percent_uri(_SVG, ";utf8"),
    _percent_uri(_SVG, ";charset=UTF-8"),
    _percent_uri(_SVG, ""),
    _base64_uri(_SVG),
    _base64_uri(_SVG, ";charset=utf-8;base64"),
    _base64_uri(_SVG, ";base64;charset=utf-8"),
], ids=["percent-charset", "percent-utf8", "percent-upper", "percent-bare",
        "base64", "charset-base64", "base64-charset"])
def test_data_uri_forms_restore_to_llm_svg(url):
    asset = _restore_one(url)
    assert asset == {"source": "llm_svg", "url": "", "prompt": "", "format": "svg", "svg": _SVG}


def test_bom_and_xml_declaration_are_stripped():
    text = "﻿<?xml version='1.0' encoding='UTF-8' standalone='no'?>\n" + _SVG
    for url in (_percent_uri(text), _base64_uri(text)):
        asset = _restore_one(url)
        assert asset["svg"] == _SVG
        assert asset["svg"].startswith("<svg")


def test_restored_asset_keeps_layer_and_prompt_and_drops_upstream_size():
    layer = _layer("halo", _base64_uri(_SVG), width=640, height=480, prompt="柔光")
    expected = copy.deepcopy(layer)
    base = _base(layer)
    restore_inline_svg_assets(base)
    expected["asset"] = {"source": "llm_svg", "url": "", "prompt": "柔光", "format": "svg", "svg": _SVG}
    assert base["layers"][0] == expected


def test_non_string_prompt_becomes_empty():
    layer = _layer("halo", _base64_uri(_SVG))
    layer["asset"]["prompt"] = None
    base = _base(layer)
    restore_inline_svg_assets(base)
    assert base["layers"][0]["asset"]["prompt"] == ""


def test_nested_children_are_restored():
    group = {"id": "group", "type": "null", "children": [_layer("halo", _percent_uri(_SVG))]}
    base = _base(group)
    assert restore_inline_svg_assets(base) == ["halo"]
    assert base["layers"][0]["children"][0]["asset"]["source"] == "llm_svg"


def test_raster_and_url_layers_are_untouched():
    base = _base(_layer("png", _png_uri()), _layer("remote", "https://cdn.example.test/a.png"))
    before = copy.deepcopy(base)
    assert restore_inline_svg_assets(base) == []
    assert base == before


def test_restored_asset_passes_svg_validator():
    base = _base(_layer("halo", _percent_uri(_SVG)), _layer("remote", "https://cdn.example.test/a.png"))
    restore_inline_svg_assets(base)
    validate_svg_assets(base, allow_mixed=True)


@pytest.mark.parametrize("svg, restored", [
    # Elements beyond the prompt list that the model-output whitelist
    # (svg_assets, run on every restored asset) still accepts.
    ("<svg xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink' width='10' height='10'>"
     "<defs><clipPath id='c'><circle cx='5' cy='5' r='4'/></clipPath>"
     "<mask id='m'><rect width='10' height='10' fill='white'/></mask>"
     "<filter id='f'><feGaussianBlur stdDeviation='1'/></filter>"
     "<g id='s'><path d='M0 0h4v4z'/></g></defs>"
     "<g clip-path='url(#c)' mask='url( \"#m\" )' filter='url(#f)'><use href='#s'/><use xlink:href='#s' x='5'/></g>"
     "<text x='1' y='9'>抢<tspan fill='red'>券</tspan></text></svg>", None),
    # A root without xmlns gets the SVG namespace (svg_assets.svg_with_namespace).
    ("<svg width='10' height='10'><rect width='10' height='10' style='fill:url(#g)'/></svg>",
     "<svg xmlns='http://www.w3.org/2000/svg' width='10' height='10'><rect width='10' height='10' style='fill:url(#g)'/></svg>"),
    # A comment never renders: its text is not markup.
    ("<svg xmlns='http://www.w3.org/2000/svg'><!-- <script> --><rect width='1'/></svg>", None),
])
def test_whitelisted_structure_is_accepted(svg, restored):
    assert _restore_one(_percent_uri(svg))["svg"] == (restored or svg)


# ---- negatives ------------------------------------------------------------


_XLINK = "xmlns:xlink='http://www.w3.org/1999/xlink'"


@pytest.mark.parametrize("svg, reason", [
    ("<!DOCTYPE svg [<!ENTITY x 'y'>]><svg xmlns='http://www.w3.org/2000/svg'>&x;</svg>", "DOCTYPE"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><!ENTITY x 'y'></svg>", "DOCTYPE"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "<script>"),
    ("<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'></svg>", "onload"),
    ("<svg xmlns='http://www.w3.org/2000/svg'\nonload='alert(1)'></svg>", "onload"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><rect ONCLICK='x' width='1'/></svg>", "ONCLICK"),
    ("<svg/onload='alert(1)'></svg>", "XML"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><use href='https://evil.test/a.svg#x'/></svg>", "href"),
    (f"<svg xmlns='http://www.w3.org/2000/svg' {_XLINK}><use xlink:href='//evil.test/a.svg#x'/></svg>", "href"),
    (f"<svg xmlns='http://www.w3.org/2000/svg' {_XLINK}><use xlink:href='other.svg#x'/></svg>", "href"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><linearGradient href='&#106;avascript:x'/></svg>", "href"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><image href='https://evil.test/a.png'/></svg>", "<image>"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><style>@import url(https://evil.test/a.css);</style></svg>", "@import"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><style>rect{fill:red}</style></svg>", "<style>"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><foreignObject/></svg>", "<foreignObject>"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><filter id='f'><feImage href='#a'/></filter></svg>", "<feImage>"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><a href='#x'><rect width='1'/></a></svg>", "<a>"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><rect width='1'><animate attributeName='x'/></rect></svg>", "<animate>"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><set attributeName='x'/></svg>", "<set>"),
    ("<svg xmlns='http://www.w3.org/2000/svg' xmlns:h='http://www.w3.org/1999/xhtml'><h:g/></svg>", "<g>"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><rect fill='url(http://evil.test/p.svg#g)'/></svg>", "fill"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><rect fill='url(//evil.test/p.svg#g)'/></svg>", "fill"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><rect fill='url(p.svg#g)'/></svg>", "fill"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><rect style='fill:u\\72l(x)'/></svg>", "style"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><rect filter='url(data:image/svg+xml,x)'/></svg>", "filter"),
    ("<svg xmlns='http://www.w3.org/2000/svg' xml:base='//evil.test/'><rect/></svg>", "xml:base"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><?xml-stylesheet href='https://evil.test/a.css'?></svg>", "processing instruction"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><rect></svg>", "XML"),
    ("<html><svg xmlns='http://www.w3.org/2000/svg'/></html>", "<svg>"),
    ("<svg:svg xmlns:svg='http://www.w3.org/2000/svg'/>", "<svg>"),
    ("<svg xmlns='http://www.w3.org/1999/xhtml'/>", "root element"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><g id='a'><use href='#b'/></g><g id='b'><use href='#a'/></g></svg>", "<use>"),
    # Safe here, but outside the model-output whitelist that every restored asset must pass.
    ("<svg xmlns='http://www.w3.org/2000/svg'><defs><symbol id='s'><path d='M0 0h4v4z'/></symbol></defs>"
     "<use href='#s'/></svg>", "<symbol>"),
    ("<svg xmlns='http://www.w3.org/2000/svg'><filter id='f'><feOffset dx='1'/></filter></svg>", "<feOffset>"),
])
def test_unsafe_svg_is_rejected_as_edit_error(svg, reason):
    for url in (_percent_uri(svg), _base64_uri(svg)):
        base = _base(_layer("good", _percent_uri(_SVG)), _layer("bad", url))
        before = copy.deepcopy(base)
        with pytest.raises(EditError) as error:
            restore_inline_svg_assets(base)
        message = str(error.value)
        assert "bad" in message and reason in message
        # Neither the SVG text nor the data URI is echoed back.
        assert svg not in message and url[:40] not in message
        # Nothing is half-restored when one layer fails.
        assert base == before


@pytest.mark.parametrize("url, reason", [
    ("data:image/svg+xml;charset=utf-8", "data URI"),
    ("data:image/svg+xmlfoo," + quote(_SVG), "media type"),
    ("data:image/svg+xml;charset=gbk," + quote(_SVG), "UTF-8"),
    ("data:image/svg+xml;gzip," + quote(_SVG), "unknown parameter"),
    ("data:image/svg+xml;base64,***", "Base64"),
    ("data:image/svg+xml;charset=utf-8,%FF%FE", "UTF-8"),
])
def test_malformed_data_uri_is_rejected(url, reason):
    with pytest.raises(EditError, match=reason):
        restore_inline_svg_assets(_base(_layer("bad", url)))


def test_oversize_svg_is_rejected():
    pad = "<rect width='1' height='1'/>" * (MAX_INLINE_SVG_BYTES // 28 + 1)
    svg = f"<svg xmlns='http://www.w3.org/2000/svg'>{pad}</svg>"
    for url in (_base64_uri(svg), _percent_uri(svg)):
        with pytest.raises(EditError, match="128 KiB"):
            restore_inline_svg_assets(_base(_layer("big", url)))


def test_edit_error_maps_to_non_retryable_invalid_request():
    with pytest.raises(EditError) as error:
        restore_inline_svg_assets(_base(_layer("bad", _percent_uri("<svg onload='x'/>"))))
    failure = describe_failure(error.value)
    assert failure["error_code"] == "INVALID_REQUEST"
    assert failure["retryable"] is False


# ---- call sites -----------------------------------------------------------


def test_prepare_edit_base_restores_without_uploading_svg(uploaded_images):
    base = _base(_layer("png", _png_uri()), _layer("halo", _percent_uri(_SVG)))
    prepare_edit_base(base, ImageResources(), 10**6)
    assert len(uploaded_images) == 1 and uploaded_images[0][1].endswith(".png")
    assert base["layers"][0]["asset"]["url"] == uploaded_images[0][2]
    assert base["layers"][1]["asset"]["source"] == "llm_svg"
    assert base["layers"][1]["asset"]["svg"] == _SVG


def test_prepare_edit_base_rejects_unsafe_svg_before_upload(uploaded_images):
    bad = "<svg xmlns='http://www.w3.org/2000/svg'><image href='https://evil.test/a.png'/></svg>"
    base = _base(_layer("png", _png_uri()), _layer("bad", _base64_uri(bad)))
    with pytest.raises(EditError, match="<image>"):
        prepare_edit_base(base, ImageResources(), 10**6)
    assert uploaded_images == []


def test_regenerate_keeps_svg_out_of_layer_urls(uploaded_images):
    base = _base(_layer("png", _png_uri()), _layer("halo", _base64_uri(_SVG)))
    before = copy.deepcopy(base)
    result = normalize_for_run(AgentInput(base_dsl=base, regenerate=True, edit_instruction="重新生成"))
    assert len(uploaded_images) == 1
    assert result.layer_urls == [uploaded_images[0][2]]
    assert base == before


# ---- full edit bases (synthetic, in the shape the converter returns) ------


@pytest.mark.parametrize("name, svg_ids", [
    # base64 SVG at the root, beside a group and a particle wrapper pair.
    ("particle_pair_and_inline_svg_base.json", ["glow"]),
    # percent-encoded (;charset=utf-8) SVG nested in a group.
    ("inline_svg_in_group_percent_encoded_base.json", ["panel"]),
])
def test_edit_bases_restore_to_llm_svg(name, svg_ids, uploaded_images):
    base = _edit_base(name)
    before = copy.deepcopy(base)
    assert restore_inline_svg_assets(base) == svg_ids

    def walk(old, new):
        for old_layer, new_layer in zip(old, new):
            if new_layer["id"] in svg_ids:
                asset = new_layer["asset"]
                assert asset["source"] == "llm_svg" and asset["format"] == "svg" and asset["url"] == ""
                assert asset["svg"].startswith("<svg") and asset["svg"].endswith("</svg>")
                assert asset["prompt"] == old_layer["asset"]["prompt"]
                old_layer = {k: v for k, v in old_layer.items() if k != "asset"}
                new_layer = {k: v for k, v in new_layer.items() if k != "asset"}
                assert old_layer == new_layer
            else:
                assert {k: v for k, v in old_layer.items() if k != "children"} == \
                    {k: v for k, v in new_layer.items() if k != "children"}
            walk(old_layer.get("children") or [], new_layer.get("children") or [])

    walk(before["layers"], base["layers"])
    validate_svg_assets(base, allow_mixed=True)

    # Through the edit entry point: nothing left to upload (all other assets are URLs).
    fresh = _edit_base(name)
    prepare_edit_base(fresh, ImageResources(), 10**6)
    assert uploaded_images == []
    assert "data:image" not in json.dumps(fresh)
