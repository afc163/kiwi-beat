"""Inline SVG of model output is checked as XML against a whitelist (svg_assets).

The old check was a substring blacklist (``" onload="`` with a leading space,
``<script``, ...): ``<svg\\nonload=...>`` and a root without ``xmlns`` passed.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest

import kiwibeat
from kiwibeat.config import AgentConfig
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import SvgPatternError, ValidationError
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.core.validators.image_assets import validate_image_assets
from kiwibeat.core.validators.svg_assets import SVG_NS, add_svg_namespace, svg_with_namespace, validate_svg_assets
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.edit_layers import EditLayersPipeline
from kiwibeat.pipelines.text_only import TextOnlyPipeline
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.prompts.registry import PromptRegistry

NS = "xmlns='http://www.w3.org/2000/svg'"
XLINK = "xmlns:xlink='http://www.w3.org/1999/xlink'"
GOOD = f"<svg {NS} viewBox='0 0 10 10' width='10' height='10'><rect width='10' height='10' fill='#F00'/></svg>"
PROMPTS = Path(kiwibeat.__file__).resolve().parent / "prompts"  # checkout or installed copy


def _layer(svg, lid="L1", source="llm_svg"):
    return {"id": lid, "name": lid, "type": "layer", "width": 10, "height": 10,
            "description": {"self": lid, "composite": lid}, "time_range": [0, 1],
            "position": {"a": False, "value": [20, 20, 0]}, "anchor": {"a": False, "value": [5, 5, 0]},
            "scale": {"a": False, "value": [1, 1, 1]}, "rotation": {"a": False, "value": [0, 0, 0]},
            "opacity": {"a": False, "value": 1},
            "asset": {"source": source, "format": "svg", "url": "", "svg": svg, "prompt": lid}}


def _dsl(*layers):
    return {"meta": {"name": "t", "duration": 1, "fps": 30, "width": 100, "height": 100, "loop": False},
            "layers": list(layers)}


def _check(svg):
    validate_svg_assets(_dsl(_layer(svg)))


# ------------------------------------------------------------------ accepted


@pytest.mark.parametrize("svg", [
    GOOD,
    # Text, as in the prompts' own examples, with a tspan.
    f"<svg {NS} viewBox='0 0 200 70' width='200' height='70'><rect x='2' y='2' width='196' height='66' rx='33' "
    "fill='#FF4D2E'/><text x='100' y='45' font-size='28' text-anchor='middle' fill='#FFFFFF' "
    "font-weight='bold' font-family='sans-serif'>立即<tspan fill='#FFE066'>抢购</tspan></text></svg>",
    # The elements the design-bridge probes rendered in Lottie and GE.
    f"<svg {NS} {XLINK} viewBox='0 0 200 200' width='200' height='200'><defs>"
    "<linearGradient id='lg' x1='0' y1='0' x2='1' y2='0'><stop offset='0' stop-color='#0A4'/>"
    "<stop offset='1' stop-color='#04A' stop-opacity='0.5'/></linearGradient>"
    "<radialGradient id='rg' cx='50%' cy='50%' r='50%'><stop offset='0%' stop-color='#FFF'/></radialGradient>"
    "<clipPath id='cp'><circle cx='100' cy='100' r='80'/></clipPath>"
    "<mask id='mk'><rect width='200' height='200' fill='white'/></mask>"
    "<filter id='f' x='-20%' y='-20%' width='140%' height='140%'><feGaussianBlur stdDeviation='8'/></filter>"
    "<g id='u'><ellipse cx='10' cy='10' rx='9' ry='5'/></g></defs>"
    "<g clip-path='url(#cp)' mask='url( \"#mk\" )' filter='url(#f)' transform='translate(5 5)' opacity='0.9'>"
    "<path d='M20 100 C20 20 180 20 180 100Z' fill='url(#lg)' stroke='#000' stroke-width='2' "
    "stroke-linecap='round' stroke-linejoin='round'/><polyline points='0,0 10,10' fill='none'/>"
    "<polygon points='1,1 9,1 5,9' fill='url(#rg)'/><line x1='0' y1='0' x2='10' y2='10' stroke='#000'/>"
    "<use href='#u' x='20' y='20'/><use xlink:href='#u' x='40'/></g>"
    "<title>t</title><desc>d</desc></svg>",
    # Comments never render: their text is not markup.
    f"<svg {NS} width='10' height='10'><!-- <script>alert(1)</script> --><rect width='1' height='1'/></svg>",
    # Inline style with a same-document reference only.
    f"<svg {NS} width='10' height='10'><rect width='10' height='10' style='fill:url(#g);opacity:.5'/></svg>",
    # Leading whitespace, double quotes.
    f'  \n<svg xmlns="{SVG_NS}" width="10" height="10"><circle cx="5" cy="5" r="4"/></svg>',
])
def test_safe_svg_passes(svg):
    _check(svg)


def test_every_svg_in_the_prompts_passes():
    found = []
    for path in sorted(PROMPTS.glob("*.txt")):
        # The "svg" values of the example DSLs (single quotes inside).
        found += re.findall(r'"svg":\s*"(<svg[^"]*</svg>)"', path.read_text(encoding="utf-8"))
    assert found, "the prompts carry SVG examples"
    for svg in found:
        _check(svg)


# ------------------------------------------------------------------ rejected


@pytest.mark.parametrize("svg, reason", [
    # The reviewer's bypass of the old " onload=" substring.
    (f"<svg {NS}\nonload='alert(1)' width='10' height='10'></svg>", "事件属性 onload"),
    (f"<svg {NS}\tonload='alert(1)'></svg>", "事件属性 onload"),
    (f"<svg {NS}><rect ONCLICK='x' width='1'/></svg>", "事件属性 ONCLICK"),
    (f"<svg {NS}><g onMouseOver='x'/></svg>", "事件属性 onMouseOver"),
    (f"<svg {NS}><!DOCTYPE svg><rect/></svg>", "DOCTYPE"),
    (f"<svg {NS}><!entity x 'y'><rect/></svg>", "ENTITY"),
    (f"<svg {NS}><?xml-stylesheet href='https://evil.test/a.css'?><rect/></svg>", "处理指令"),
    (f"<svg {NS}><script>alert(1)</script></svg>", "<script>"),
    (f"<svg {NS}><foreignObject width='1' height='1'/></svg>", "<foreignObject>"),
    (f"<svg {NS}><image href='https://evil.test/a.png'/></svg>", "<image>"),
    (f"<svg {NS}><image href='data:image/png;base64,AAAA'/></svg>", "<image>"),
    (f"<svg {NS}><a href='#x'><rect width='1'/></a></svg>", "<a>"),
    (f"<svg {NS}><style>rect{{fill:red}}</style></svg>", "<style>"),
    (f"<svg {NS}><rect width='1'><animate attributeName='x'/></rect></svg>", "<animate>"),
    (f"<svg {NS}><set attributeName='x'/></svg>", "<set>"),
    (f"<svg {NS}><filter id='f'><feImage href='#a'/></filter></svg>", "<feImage>"),
    (f"<svg {NS} xmlns:h='http://www.w3.org/1999/xhtml'><h:div/></svg>", "<div>"),
    (f"<svg {NS}><use href='https://evil.test/a.svg#x'/></svg>", "href"),
    (f"<svg {NS} {XLINK}><use xlink:href='//evil.test/a.svg#x'/></svg>", "href"),
    (f"<svg {NS} {XLINK}><use xlink:href='other.svg#x'/></svg>", "href"),
    (f"<svg {NS}><linearGradient id='g' href='&#106;avascript:x'/></svg>", "href"),
    (f"<svg {NS}><rect fill='javascript:alert(1)'/></svg>", "fill"),
    (f"<svg {NS}><rect fill='vbscript:x'/></svg>", "fill"),
    (f"<svg {NS}><rect fill='url(data:text/html,x)'/></svg>", "fill"),
    (f"<svg {NS}><rect filter='url(data:image/svg+xml,x)'/></svg>", "filter"),
    (f"<svg {NS}><rect fill='url(http://evil.test/p.svg#g)'/></svg>", "fill"),
    (f"<svg {NS}><rect fill='url(//evil.test/p.svg#g)'/></svg>", "fill"),
    (f"<svg {NS}><rect fill='url(p.svg#g)'/></svg>", "fill"),
    (f"<svg {NS}><rect style='fill:u\\72l(x)'/></svg>", "style"),
    (f"<svg {NS} xml:base='//evil.test/'><rect/></svg>", "base"),
    (f"<svg {NS}><rect data-name='x' width='1'/></svg>", "data-name"),
    (f"<svg {NS}><g id='a'><use href='#b'/></g><g id='b'><use href='#a'/></g></svg>", "<use>"),
])
def test_unsafe_svg_is_rejected(svg, reason):
    with pytest.raises(SvgPatternError) as caught:
        _check(svg)
    # The model's diagnostic names the reason; the English message the same layer.
    assert reason in caught.value.model_feedback and "Layer L1" in caught.value.model_feedback
    assert "Layer L1" in str(caught.value) and (not reason.isascii() or reason in str(caught.value))


@pytest.mark.parametrize("svg, reason", [
    (f"<svg {NS}><rect></svg>", "XML"),
    (f"<svg {NS}><line x1='1' y2='2' y2='3'/></svg>", "XML"),      # duplicate attribute
    (f"<svgfoo {NS}></svgfoo><svg></svg>", "XML"),
    ("<svg xmlns='http://www.w3.org/1999/xhtml'></svg>", "根元素"),
    ("<svg width='10' height='10'><rect width='1'/></svg>", "xmlns"),
    (f"<?xml version='1.0'?><svg {NS}/>", "完整的 inline SVG"),
])
def test_malformed_svg_is_a_plain_validation_error(svg, reason):
    with pytest.raises(ValidationError) as caught:
        _check(svg)
    assert type(caught.value) is ValidationError and reason in caught.value.model_feedback
    assert not reason.isascii() or reason in str(caught.value)


def test_unsafe_content_wins_over_a_missing_namespace():
    with pytest.raises(SvgPatternError, match="<script>"):
        _check("<svg><script>alert(1)</script></svg>")


# ------------------------------------------------------- namespace repair


def test_missing_namespace_is_added_and_then_passes():
    dsl = _dsl(_layer("<svg width='10' height='10'><rect width='10' height='10'/></svg>"),
               _layer(GOOD, lid="L2"))
    assert add_svg_namespace(dsl) == ["L1"]
    assert dsl["layers"][0]["asset"]["svg"] == (
        f"<svg xmlns='{SVG_NS}' width='10' height='10'><rect width='10' height='10'/></svg>")
    assert dsl["layers"][1]["asset"]["svg"] == GOOD
    validate_svg_assets(dsl)
    assert add_svg_namespace(dsl) == []        # idempotent


@pytest.mark.parametrize("svg", [
    GOOD,                                                   # already namespaced
    "<svg xmlns='http://www.w3.org/1999/xhtml'></svg>",     # another namespace: rejected later
    "<svg><rect></svg>",                                    # not well-formed: rejected later
    "<svg><!DOCTYPE x><rect/></svg>",                       # never parsed
    "<svg:svg xmlns:svg='x'/>",
    None,
])
def test_namespace_repair_leaves_everything_else_alone(svg):
    assert svg_with_namespace(svg) is svg


def test_namespace_repair_only_touches_model_svg_layers():
    layer = _layer("<svg><rect/></svg>", source="user")
    group = {"id": "g", "type": "null", "children": [_layer("<svg><rect/></svg>", lid="child")]}
    dsl = _dsl(layer, group)
    assert add_svg_namespace(dsl) == ["child"]
    assert layer["asset"]["svg"] == "<svg><rect/></svg>"


# ---------------------------------------------------------------- pipelines


class _LLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_text(self, *args, **kwargs):
        return "asset"

    def generate_dsl(self, system, user, **kwargs):
        self.calls.append(user)
        return copy.deepcopy(self.responses.pop(0))


def _deps(tmp_path, llm, retries=1, **config):
    cfg = AgentConfig(output_root=tmp_path, validation_retries=retries, motion_check=False,
                      lottie_image_mode="url", **config)
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, run_id="svg", debug=False)


def test_text_only_rejects_the_newline_onload_bypass(tmp_path):
    bad = _dsl(_layer(f"<svg {NS}\nonload='alert(1)' viewBox='0 0 10 10'><rect width='10' height='10'/></svg>"))
    llm = _LLM([bad, bad])
    with pytest.raises(SvgPatternError, match="onload") as caught:
        TextOnlyPipeline().run(AgentInput(text="t", canvas_size=(100, 100)), _deps(tmp_path, llm))
    assert len(llm.calls) == 2
    assert describe_failure(caught.value)["error_code"] == "MODEL_RESULT_INVALID"


@pytest.mark.parametrize("url", [
    f"<svg {NS} onload='alert(1)'><rect/></svg>",
    "  <svg><rect/></svg>",
    "data:image/svg+xml,%3Csvg%20onload%3D%22alert(1)%22%3E%3C/svg%3E",
    "DATA:image/svg+xml;base64,PHN2Zy8+",
])
def test_text_only_refuses_inline_svg_in_a_retrieved_url(tmp_path, url):
    # source=retrieved layers skip the SVG check (it reads asset.svg of llm_svg only).
    layer = _layer("", lid="r")
    layer["asset"] = {"source": "retrieved", "url": url, "format": "", "prompt": "r"}
    with pytest.raises(ValidationError, match="must not be an inline SVG") as caught:
        validate_image_assets(_dsl(layer))
    assert "不能是内联 SVG" in caught.value.model_feedback
    llm = _LLM([_dsl(layer), _dsl(_layer(GOOD))])
    out = TextOnlyPipeline().run(AgentInput(text="t", canvas_size=(100, 100)), _deps(tmp_path, llm))
    # The first answer is refused and retried; the corrected one is returned.
    assert len(llm.calls) == 2 and out.dsl["layers"][0]["asset"]["source"] == "llm_svg"


def test_text_only_returns_a_missing_namespace_repaired(tmp_path):
    answer = _dsl(_layer("<svg viewBox='0 0 10 10' width='10' height='10'><rect width='10' height='10'/></svg>"))
    llm = _LLM([answer])
    out = TextOnlyPipeline().run(AgentInput(text="t", canvas_size=(100, 100)), _deps(tmp_path, llm))
    assert len(llm.calls) == 1
    assert out.dsl["layers"][0]["asset"]["svg"].startswith(f"<svg xmlns='{SVG_NS}' ")


def test_with_layer_urls_feeds_an_unsafe_svg_back(tmp_path, monkeypatch):
    url = "https://cdn.example.test/svg.png"
    metas = [LayerSplitResult(url=url, extra={"idx": 0, "image_width": 10, "image_height": 10, "summary": "s"})]
    monkeypatch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: copy.deepcopy(metas))
    photo = _layer("", lid="photo")
    photo["asset"] = {"source": "user", "url": url, "format": "", "prompt": ""}
    bad = _dsl(photo, _layer(f"<svg {NS}><rect width='1' height='1' onclick='x'/></svg>", lid="deco"))
    good = _dsl(copy.deepcopy(photo), _layer(GOOD, lid="deco"))
    llm = _LLM([bad, good])
    inp = AgentInput(text="t", layer_urls=[url], canvas_size=(100, 100), output_format=OutputFormat.IR)
    out = WithLayerUrlsPipeline().run(inp, _deps(tmp_path, llm, allow_llm_svg=True))
    assert len(llm.calls) == 2 and "事件属性 onclick" in llm.calls[1]
    assert [layer["id"] for layer in out.dsl["layers"]] == ["photo", "deco"]


def test_code_only_layer_edit_keeps_a_base_svg_without_namespace(tmp_path):
    # An older base SVG without xmlns is repaired, never newly refused.
    base = _dsl(_layer("<svg viewBox='0 0 10 10' width='10' height='10'><rect width='10' height='10'/></svg>"))
    out = EditLayersPipeline().run(AgentInput(base_dsl=base, meta_overrides={"duration": 2.0}),
                                   _deps(tmp_path, _LLM([])))
    assert out.dsl["layers"][0]["asset"]["svg"].startswith(f"<svg xmlns='{SVG_NS}' ")


# ------------------------------------------------ root <svg> without a size


def test_missing_svg_size_comes_from_the_view_box():
    from kiwibeat.core.validators.svg_assets import svg_with_size

    svg = f"<svg xmlns='{SVG_NS}' viewBox='0 0 120 80'><rect width='120' height='80' fill='#f00'/></svg>"
    fixed = svg_with_size(svg, 300, 200)
    assert fixed.startswith(f"<svg width='120' height='80' xmlns='{SVG_NS}'")
    assert fixed.endswith(svg[len("<svg"):])  # nothing else changed
    # Only the missing one is added; commas in viewBox are fine.
    half = f"<svg xmlns='{SVG_NS}' viewBox='0,0,120,80' width='120'><rect/></svg>"
    assert svg_with_size(half).startswith(f"<svg height='80' xmlns='{SVG_NS}'")


def test_missing_svg_size_falls_back_to_the_layer_size():
    from kiwibeat.core.validators.svg_assets import svg_with_size

    svg = f"<svg xmlns='{SVG_NS}'><circle cx='10' cy='10' r='5'/></svg>"
    assert svg_with_size(svg, 64, 48.5).startswith("<svg width='64' height='48.5' ")
    for width, height in [(None, None), (0, 10), ("x", 10), (float("inf"), 10)]:
        assert svg_with_size(svg, width, height) is svg  # no usable size: unchanged


@pytest.mark.parametrize("svg", [
    f"<svg xmlns='{SVG_NS}' viewBox='0 0 10 10' width='10' height='10'><rect/></svg>",  # sized already
    "<svg viewBox='0 0 10 10'><rect></svg>",                                            # not well-formed
    "<!DOCTYPE svg><svg viewBox='0 0 10 10'/>",                                          # unsafe
    "<div viewBox='0 0 10 10'/>", None, 7,
])
def test_svg_size_repair_leaves_everything_else_alone(svg):
    from kiwibeat.core.validators.svg_assets import svg_with_size

    assert svg_with_size(svg, 10, 10) is svg


def test_svg_size_is_added_to_the_returned_dsl():
    from kiwibeat.core.validators.svg_assets import add_svg_size

    def layer(layer_id, svg, source="llm_svg"):
        return {"id": layer_id, "type": "layer", "width": 40, "height": 30,
                "asset": {"source": source, "format": "svg", "url": "", "svg": svg}}

    bare = f"<svg xmlns='{SVG_NS}' viewBox='0 0 40 30'><rect width='40' height='30'/></svg>"
    sized = f"<svg xmlns='{SVG_NS}' viewBox='0 0 40 30' width='40' height='30'><rect width='40' height='30'/></svg>"
    dsl = {"layers": [layer("a", bare), layer("b", sized),
                      {"id": "g", "type": "null", "children": [layer("c", f"<svg xmlns='{SVG_NS}'><rect/></svg>")]},
                      layer("d", bare, source="user")]}
    assert add_svg_size(dsl) == ["a", "c"]
    assert dsl["layers"][0]["asset"]["svg"].startswith("<svg width='40' height='30' ")
    assert dsl["layers"][1]["asset"]["svg"] == sized
    assert dsl["layers"][2]["children"][0]["asset"]["svg"].startswith("<svg width='40' height='30' ")
    assert dsl["layers"][3]["asset"]["svg"] == bare
    validate_svg_assets({"layers": dsl["layers"][:3]}, allow_mixed=True)
