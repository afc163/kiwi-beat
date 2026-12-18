"""Piled-up layout check for model-placed user images (``layout_overlap``)."""
from __future__ import annotations

import copy
import hashlib
import io
import logging

import pytest
from PIL import Image

from kiwibeat.config import AgentConfig
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.pipelines import with_layer_urls as wlu
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.core.validators.layout_overlap import (
    LayoutOverlapError,
    alpha_bbox,
    check_layout_overlap,
    footprints_at,
    free_y_ranges,
    intersection_area,
    overlap_feedback,
    polygon_area,
    rotated_box_polygon,
)
from kiwibeat.core.validators.text_blocks import normalize_text_blocks
from kiwibeat.core.validators.text_layers import parse_text_layers

from .conftest import stub_config

from .test_particle_generation import _model_dsl, _particle_effects

W, H = 720, 1000
# Two fixed text boxes: title (y 80-140) and slogan, a 240x40 box centred on (540, 120)
# and tilted 11 degrees (rotated footprint y 77.47-162.53).
TEXT_SPECS = parse_text_layers([
    {"id": "title", "content": "示例标题", "bbox": [40, 80, 240, 60], "font_family": "AlibabaPuHuiTi",
     "font_size": 40, "color": "#FFFFFF"},
    {"id": "slogan", "content": "示例副标题", "bbox": [420, 100, 240, 40], "font_family": "AlibabaPuHuiTi",
     "font_size": 24, "color": "#FFEE88", "align": "center", "rotation": 11},
])


def _static(value):
    return {"a": False, "value": value}


def _image(layer_id, url, box, *, z=0, name=None, anchor=None, **props):
    """User image whose rest top-left is box[:2] (anchor-compensated)."""
    x, y, w, h = box
    ax, ay = anchor if anchor is not None else (w / 2, h / 2)
    layer = {
        "id": layer_id, "name": name or layer_id, "type": "layer", "width": w, "height": h,
        "description": {"self": layer_id, "composite": layer_id}, "parent": None, "time_range": [0, 4],
        "position": _static([x + ax, y + ay, z]), "rotation": _static([0, 0, 0]),
        "scale": _static([1, 1, 1]), "anchor": _static([ax, ay, 0]), "opacity": _static(1),
        "asset": {"source": "user", "url": url, "format": "", "prompt": ""}, "children": [],
    }
    layer.update(props)
    return layer


def _text(spec, z=5):
    px, py = spec["position"]
    return {
        "id": spec["id"], "name": spec["content"], "type": "text", "width": spec["bbox"][2],
        "height": spec["bbox"][3], "description": {"self": spec["content"], "composite": spec["content"]},
        "parent": None, "time_range": [0, 4], "content": spec["content"], "font": spec["font"],
        "size": spec["size"], "color": spec["color"], "align": spec["align"],
        "letter_spacing": spec["letter_spacing"], "position": _static([px, py, z]),
        "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]),
        "opacity": _static(1), "children": [],
    }


def _dsl(layers, width=W, height=H, duration=4):
    return {"meta": {"name": "t", "width": width, "height": height, "duration": duration, "fps": 30,
                     "loop": True}, "layers": list(layers)}


def _metas(urls, bboxes=None, **extra_by_idx):
    metas = []
    for i, url in enumerate(urls):
        bbox = (bboxes or {}).get(i)
        meta = LayerSplitResult(url=url, bbox=bbox, extra=dict(extra_by_idx.get(f"m{i}", {})))
        if bbox:
            meta.extra["start_bbox"] = list(bbox)
        metas.append(meta)
    return metas


PORTRAIT_URLS = [f"https://x.invalid/p{i}.png" for i in range(6)]


def _portrait_layers(title_box=(20, 120, 680, 140)):
    """Synthetic portrait layout. By default the title image (x 20-700, y 120-260) starts
    at the slogan's centre line and halfway down the title text box, so it covers exactly
    half of the slogan (a line through the centre of a rectangle halves it, tilt or not)
    and the lower third of the title box (y 120-140 of 80-140). The other images sit
    below y 320 and do not overlap each other."""
    u = PORTRAIT_URLS
    return [
        _image("bg", u[0], (0, 0, 720, 1000), z=0, name="背景"),
        _image("product", u[1], (210, 320, 300, 420), z=2, name="商品图"),
        _image("main_title", u[2], title_box, z=3, name="主标题"),
        _image("info", u[3], (110, 760, 500, 90), z=3, name="信息条"),
        _image("button", u[4], (230, 870, 260, 70), z=4, name="按钮"),
        _image("badge", u[5], (540, 600, 140, 140), z=4, name="角标"),
        _text(TEXT_SPECS[0]), _text(TEXT_SPECS[1]),
    ]


# --- geometry -------------------------------------------------------------------

def test_rotated_polygon_and_intersection():
    poly = rotated_box_polygon([0, 0, 100, 50], 90)
    xs, ys = sorted(round(p[0], 6) for p in poly), sorted(round(p[1], 6) for p in poly)
    assert xs[0] == 25 and xs[-1] == 75 and ys[0] == -25 and ys[-1] == 75
    assert polygon_area(poly) == pytest.approx(5000)
    square = rotated_box_polygon([0, 0, 100, 100], 0)
    assert intersection_area(square, rotated_box_polygon([50, 0, 100, 100], 0)) == pytest.approx(5000)
    diamond = rotated_box_polygon([0, 0, 100, 100], 45)
    assert intersection_area(square, diamond) == pytest.approx(10000 * (2 * 2 ** 0.5 - 2))  # regular octagon
    assert intersection_area(square, rotated_box_polygon([300, 300, 10, 10], 0)) == 0


def test_footprint_follows_parent_chain_anchor_scale_rotation():
    url = "https://x.invalid/a.png"
    child = _image("child", url, (0, 0, 100, 50), anchor=(0, 0))
    child["position"] = _static([10, 0, 0])
    group = {
        "id": "grp", "name": "grp", "type": "null", "width": 0, "height": 0, "parent": None,
        "description": {"self": "", "composite": ""}, "time_range": [0, 4],
        "position": _static([400, 300, 0]), "anchor": _static([0, 0, 0]), "scale": _static([2, 2, 1]),
        "rotation": _static([0, 0, 90]), "opacity": _static(1), "children": [child],
    }
    child["parent"] = "grp"
    prints = footprints_at(_dsl([group]), _metas([url]), (), 1.0)
    (fp,) = prints
    xs, ys = [p[0] for p in fp.polygon], [p[1] for p in fp.polygon]
    # local [10..110]x[0..50] -> scale 2 -> rotate 90° cw (x→y, y→-x) -> +[400,300]
    assert min(xs) == pytest.approx(300) and max(xs) == pytest.approx(400)
    assert min(ys) == pytest.approx(320) and max(ys) == pytest.approx(520)
    assert fp.area == pytest.approx(100 * 50 * 4)


def test_footprint_samples_animation_and_caller_rotation():
    url = "https://x.invalid/a.png"
    layer = _image("a", url, (100, 100, 100, 100))
    layer["position"] = {"a": True, "animation": [
        {"t": [0, 2], "start": [0, 150, 0], "end": [150, 150, 0], "easing": [0, 0, 1, 1]},
        {"t": [2, 4], "start": [150, 150, 0], "end": [150, 150, 0], "easing": [0, 0, 1, 1]},
    ]}
    metas = _metas([url], m0={"rotation": 45})
    early = footprints_at(_dsl([layer]), metas, (), 1.0)[0]
    assert min(p[0] for p in early.polygon) == pytest.approx(25)   # halfway, unrotated (raw DSL)
    report = check_layout_overlap(_dsl([layer]), metas)
    assert report.checked and report.sample_times == [2.0, 3.9667]
    # check_layout_overlap evaluates the rotated wrapper the pipeline adds later
    work = copy.deepcopy(_dsl([layer]))
    from kiwibeat.core.validators.layer_rotation import apply_rotations
    apply_rotations(work, metas)
    rotated = footprints_at(work, metas, (), 3.0)[0]
    assert max(p[1] for p in rotated.polygon) - min(p[1] for p in rotated.polygon) == pytest.approx(100 * 2 ** 0.5)


def test_alpha_crop_shrinks_footprint():
    url = "https://x.invalid/a.png"
    layer = _image("a", url, (0, 0, 200, 100))
    metas = _metas([url], m0={"image_width": 400, "image_height": 200, "alpha_bbox": [100, 50, 200, 100]})
    fp = footprints_at(_dsl([layer]), metas, (), 1.0)[0]
    assert [round(v) for v in (min(p[0] for p in fp.polygon), min(p[1] for p in fp.polygon))] == [50, 25]
    assert fp.area == pytest.approx(100 * 50)


def test_alpha_bbox_modes():
    rgba = Image.new("RGBA", (40, 30), (0, 0, 0, 0))
    rgba.paste((255, 0, 0, 255), (5, 6, 15, 20))
    rgba.putpixel((30, 2), (0, 0, 0, 10))          # below threshold: ignored
    assert alpha_bbox(rgba) == [5, 6, 10, 14]
    assert alpha_bbox(Image.new("RGB", (8, 4))) == [0, 0, 8, 4]
    assert alpha_bbox(Image.new("RGBA", (8, 4), (0, 0, 0, 0))) is None
    pal = rgba.convert("P")
    pal.info["transparency"] = pal.getpixel((0, 0))
    assert alpha_bbox(pal) is not None


def test_enrichment_reads_alpha_bbox_from_the_single_download(monkeypatch):
    image = Image.new("RGBA", (40, 30), (0, 0, 0, 0))
    image.paste((255, 255, 255, 255), (4, 3, 24, 13))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    calls = []

    class _Resp:
        content = buf.getvalue()

        def raise_for_status(self):
            pass

    import requests
    monkeypatch.setattr(requests, "get", lambda url, timeout: calls.append(url) or _Resp())
    monkeypatch.setattr(wlu, "_summarize_layer_image", lambda *a, **k: "")
    result = wlu._enrich_one_layer(PipelineDeps(llm=None, prompts=None, config=None),
                                   0, LayerSplitResult(url="https://x.invalid/a.png"), detailed=True)
    assert calls == ["https://x.invalid/a.png"]
    assert result.extra["image_width"] == 40 and result.extra["alpha_bbox"] == [4, 3, 20, 10]


# --- rules ----------------------------------------------------------------------

@pytest.mark.parametrize("nested", [False, True])
def test_portrait_title_covers_both_fixed_text_boxes(nested):
    dsl = _dsl(_portrait_layers())
    if nested:   # the shape pipelines check: style inside the text block
        normalize_text_blocks(dsl)
    report = check_layout_overlap(dsl, _metas(PORTRAIT_URLS), TEXT_SPECS)
    rows = {(r["rule"], r["coverer_id"], r["covered_id"]): r for r in report.violations}
    assert set(rows) == {("text", "main_title", "title"), ("text", "main_title", "slogan")}
    assert rows[("text", "main_title", "title")]["ratio"] == pytest.approx(1 / 3, abs=0.02)
    assert rows[("text", "main_title", "slogan")]["ratio"] == pytest.approx(0.5, abs=0.02)
    text = overlap_feedback(report)
    assert "图层[2] 主标题 盖住了文字「示例副标题」约 50%" in text
    assert "图层[2] 主标题 盖住了文字「示例标题」约 33%" in text
    assert "y=163–1000" in text    # below both text boxes (slogan footprint ends at ~162.5)
    # moving the title below the text boxes clears it
    clear = check_layout_overlap(_dsl(_portrait_layers((20, 170, 680, 140))), _metas(PORTRAIT_URLS), TEXT_SPECS)
    assert clear.violations == [] and clear.max_text_ratio < 0.3


def test_slight_overlap_is_fine():
    # Top edge at y 150: only the slogan's bottom corner below it, a triangle of area
    # d^2 / sin(22 deg) with d = 162.53 - 150, i.e. about 419 of 9600 (4.4%).
    report = check_layout_overlap(_dsl(_portrait_layers((20, 150, 680, 140))), _metas(PORTRAIT_URLS), TEXT_SPECS)
    assert 0 < report.max_text_ratio < 0.3 and report.violations == []
    assert report.max_text_ratio == pytest.approx(0.0437, abs=0.001)


def test_lower_image_mostly_covered_is_flagged():
    a, b = "https://x.invalid/a.png", "https://x.invalid/b.png"
    banner = _image("banner", a, (100, 400, 500, 100), z=1, name="横幅")
    card = _image("card", b, (80, 380, 560, 600), z=2, name="卡片")
    report = check_layout_overlap(_dsl([banner, card]), _metas([a, b]))
    (row,) = report.violations
    assert (row["rule"], row["coverer_id"], row["covered_id"]) == ("image", "card", "banner")
    assert "图层[1] 卡片 盖住了图层[0] 横幅约 100%" in overlap_feedback(report)


def test_content_on_card_is_exempt():
    a, b = "https://x.invalid/a.png", "https://x.invalid/b.png"
    banner = _image("banner", a, (100, 400, 500, 100), z=3)   # on top of the card, fully inside
    card = _image("card", b, (80, 380, 560, 600), z=2)
    assert check_layout_overlap(_dsl([banner, card]), _metas([a, b])).violations == []
    # text placed on a model-made button card below it is exempt too
    spec = parse_text_layers([{"id": "t", "content": "示例按钮", "bbox": [300, 700, 150, 40],
                               "font_family": "F", "font_size": 30, "color": "#FFFFFF"}])
    button = _image("button", a, (260, 680, 240, 90), z=1)
    report = check_layout_overlap(_dsl([button, _text(spec[0], z=5)]), _metas([a]), spec)
    assert report.violations == []


def test_background_both_positioned_and_transparent_are_exempt():
    a, b = "https://x.invalid/a.png", "https://x.invalid/b.png"
    big = _image("big", a, (0, 0, 700, 900), z=2)             # >= 60% of the canvas: background
    small = _image("small", b, (100, 100, 200, 200), z=1)
    assert check_layout_overlap(_dsl([big, small]), _metas([a, b])).violations == []
    card = _image("card", a, (80, 380, 560, 600), z=2)
    banner = _image("banner", b, (100, 400, 500, 100), z=1)
    positioned = _metas([a, b], {0: (80, 380, 560, 600), 1: (100, 400, 500, 100)})
    report = check_layout_overlap(_dsl([card, banner]), positioned)
    assert not report.checked and report.skipped_reason == "all_images_positioned"
    hidden = copy.deepcopy(card)
    hidden["opacity"] = _static(0.02)
    assert check_layout_overlap(_dsl([hidden, banner]), _metas([a, b])).violations == []


def test_overlap_must_hold_at_both_sample_times():
    a, b = "https://x.invalid/a.png", "https://x.invalid/b.png"
    banner = _image("banner", a, (100, 400, 500, 100), z=1)
    card = _image("card", b, (80, 380, 560, 600), z=2)
    card["opacity"] = {"a": True, "animation": [
        {"t": [0, 3], "start": [1], "end": [1], "easing": [0, 0, 1, 1]},
        {"t": [3, 3.5], "start": [1], "end": [0], "easing": [0, 0, 1, 1]},
        {"t": [3.5, 4], "start": [0], "end": [0], "easing": [0, 0, 1, 1]},
    ]}
    assert check_layout_overlap(_dsl([banner, card]), _metas([a, b])).violations == []


def test_free_y_ranges_skip_backgrounds_and_need_a_fixed_area():
    # Occupied: slogan footprint y 77.47-162.53 (it contains the title's 80-140) and the
    # positioned image 300-400; the full-canvas positioned image is a background.
    metas = _metas(["a", "b"], {0: (0, 0, 720, 1000), 1: (0, 300, 100, 100)})
    assert free_y_ranges(H, metas, TEXT_SPECS, W) == [[0, 77], [163, 300], [400, 1000]]
    assert free_y_ranges(H, _metas(["a"]), (), W) == []


# --- prompt ---------------------------------------------------------------------

_SNAP_URL = "https://example.invalid/a.png"


def _snap_meta(i, bbox=None, rot=0.0):
    m = LayerSplitResult(url=f"{_SNAP_URL}?{i}", bbox=bbox, extra={"rotation": rot} if rot else {})
    m.extra.update({"idx": i, "image_width": 300, "image_height": 200, "aspect_ratio": 1.5, "summary": f"图{i}",
                    "alpha_bbox": [1, 2, 3, 4]})
    if bbox:
        m.extra["start_bbox"] = list(bbox)
    return m


def _snap_build(metas, text_layers):
    urls = [m.url for m in metas] if metas else [_SNAP_URL]
    return PromptRegistry._build_user_with_layers("做个动效", urls, metas, False, (750, 1000), text_layers=text_layers)


SNAP_TEXT = parse_text_layers([
    {"id": "t1", "content": "示例标题", "bbox": [40, 80, 240, 60], "font_family": "F", "font_size": 40,
     "color": "#FFFFFF"},
    {"id": "t2", "content": "示例副标题", "bbox": [420, 100, 240, 40], "font_family": "F", "font_size": 30,
     "color": "#FFEE00", "rotation": 11},
])


@pytest.mark.parametrize("metas, text_layers, digest", [
    # sha256 of the user message before the overlap change (alpha_bbox never shows up)
    ([_snap_meta(0), _snap_meta(1, rot=10)], None,
     "e63ebc63f1f89d36b7d7c63c4eebb4d257dd4305719dd98f60ec04cadf186c8c"),
    ([_snap_meta(0, (0, 0, 750, 1000)), _snap_meta(1)], None,
     "43f91347b9d214d7f7d20db508bddb7f5713dc946fdefe09f27ae71e75b2abfc"),
    # Re-recorded for the text pivot rule (text_layers.TEXT_PIVOT_RULE); with the two
    # text-anchor lines swapped back the message still hashes to 28c3eae6...ee1f2.
    # Re-recorded again when SNAP_TEXT became synthetic: only the two [T1]/[T2] lines
    # differ, and putting the previous content/width/height/position/rotation back
    # into them gives the previous digest 8ca1e95b...a7d9 byte for byte.
    ([_snap_meta(0, (0, 0, 750, 1000)), _snap_meta(1, (10, 20, 300, 200), rot=8)], SNAP_TEXT,
     "93eaf79784959132fb7a9bec49dbe9d359ac51a62587476043bfece1634a3b38"),
    (None, None, "cbfbc843616869e7a140ec1c523e2ded8f2396d90243ecdca9d23a4724081362"),
])
def test_prompt_unchanged_without_text_or_without_free_images(metas, text_layers, digest):
    text = _snap_build(metas, text_layers)
    assert hashlib.sha256(text.encode()).hexdigest() == digest
    assert "固定占用区" not in text and "alpha_bbox" not in text


def test_prompt_lists_fixed_text_areas_for_free_images():
    text = _snap_build([_snap_meta(0), _snap_meta(1)], SNAP_TEXT)
    # t1: (40 + 0, 80 + 30 + 0.3 x 40). t2 tilted 11 degrees about (540, 120):
    # w' = 240 cos + 40 sin = 243.22, h' = 240 sin + 40 cos = 85.06 -> [418.4, 77.5, 243.2, 85.1].
    assert "position=[40, 122], 固定占用区=[40, 80, 240, 60]\n" in text
    assert "固定占用区=[420, 100, 240, 40], 斜放后占用区=[418.4, 77.5, 243.2, 85.1]\n" in text
    assert "并避开已有 start_bbox 的元素和文字素材的固定占用区，再编排动画。" in text
    assert ("- 文字素材的固定占用区（[x,y,w,h]，位置不会变）：[T1]「示例标题」[40, 80, 240, 60]；"
            "[T2]「示例副标题」斜放后 [418.4, 77.5, 243.2, 85.1]。没有 start_bbox 的图片不能盖住这些区域："
            "轻微贴边可以，不能压住文字。") in text


# --- pipeline -------------------------------------------------------------------

class _StubLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, *, mode_hint, max_tokens=None, deadline_monotonic=None):
        self.calls.append(user_message)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return copy.deepcopy(item)


def _deps(tmp_path, llm, retries=1):
    cfg = stub_config(output_root=tmp_path / "agent_output", validation_retries=retries,
                      motion_check=False)  # fixtures are still pictures; motion check has its own tests
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=False)


def _no_enrich(cls, monkeypatch, metas=None):
    monkeypatch.setattr(cls, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: metas or [LayerSplitResult(url=u) for u in inp.layer_urls])


def _portrait_input():
    return AgentInput(text="t", layer_urls=list(PORTRAIT_URLS), text_layers=TEXT_SPECS, canvas_size=(W, H))


def _events(caplog, name):
    return [r for r in caplog.records if f'"event":"{name}"' in r.getMessage()]


def test_ming_path_is_exempt(tmp_path, monkeypatch, caplog):
    metas = _metas(PORTRAIT_URLS)
    _no_enrich(WithLayerUrlsPipeline, monkeypatch, metas)
    pipeline = WithLayerUrlsPipeline(layer_metas=metas, preserve_source_order=True)
    llm = _StubLLM([RuntimeError("stop")])
    with caplog.at_level(logging.INFO), pytest.raises(RuntimeError):
        pipeline.run(AgentInput(text="t", layer_urls=list(PORTRAIT_URLS)), _deps(tmp_path, llm))
    assert not _events(caplog, "layout_overlap_checked")


def _piled_particle_dsl():
    product, card = "https://example.com/product.png", "https://example.com/card.png"
    piled = _model_dsl(product)
    cover = copy.deepcopy(piled["layers"][0])
    cover.update(id="card", name="卡片", width=120, height=120)
    cover["asset"] = dict(cover["asset"], url=card)
    cover["anchor"] = _static([60, 60, 0])
    cover["position"] = _static([200, 200, 3])
    piled["layers"].insert(1, cover)
    # The fallback is told apart by the card's model z: no layer_urls order keeping.
    inp = AgentInput(text="加金币爆发", layer_urls=[product, card], canvas_size=(400, 400),
                     output_format=OutputFormat.IR, particle_effects=_particle_effects(),
                     preserve_layer_order=False)
    return piled, inp


def test_nested_text_blocks_give_the_same_report():
    flat = _dsl(_portrait_layers())
    nested = copy.deepcopy(flat)
    normalize_text_blocks(nested)
    metas = _metas(PORTRAIT_URLS)
    assert check_layout_overlap(nested, metas, TEXT_SPECS).log_fields() == \
        check_layout_overlap(flat, metas, TEXT_SPECS).log_fields()
    for t in (2.0, 3.9):
        assert footprints_at(nested, metas, TEXT_SPECS, t) == footprints_at(flat, metas, TEXT_SPECS, t)


def test_overlap_error_is_a_validation_error():
    report = check_layout_overlap(_dsl(_portrait_layers()), _metas(PORTRAIT_URLS), TEXT_SPECS)
    exc = LayoutOverlapError(report)
    from kiwibeat.core.errors import ValidationError
    assert isinstance(exc, ValidationError) and exc.reason == "layout_overlap"
    assert exc.model_feedback.startswith("图层摆放过于重叠: 图层[2] 主标题 盖住了文字「示例副标题」约 50%")
    assert str(exc).startswith("images overlap too much: image [2] main_title covers about 50% of text slogan")


# --- off-canvas rule ----------------------------------------------------------------

TALL_W, TALL_H = 600, 1200
A_URL, B_URL = "https://x.invalid/card.png", "https://x.invalid/btn.png"


def _offcanvas_card(**props):
    """A 400x500 card under a centre anchor (200, 250) whose position (30, 330) is its
    intended top-left: it renders at (-170, 80), 170 px off the left edge, 230/400 inside."""
    return _image("card_bg", A_URL, (30 - 200, 330 - 250, 400, 500), z=2, name="卡片", **props)


def test_offcanvas_card_is_flagged_with_anchor_hint():
    button = _image("btn", B_URL, (100, 700, 300, 100), z=3, name="按钮")
    report = check_layout_overlap(_dsl([_offcanvas_card(), button], TALL_W, TALL_H), _metas([A_URL, B_URL]))
    (row,) = report.violations
    assert row["rule"] == "offcanvas" and row["coverer_id"] == "card_bg" and row["covered_id"] is None
    assert row["ratio"] == pytest.approx(230 / 400, abs=0.002)
    assert row["coverer_bbox"] == [-170.0, 80.0, 400.0, 500.0]
    assert report.min_inside_ratio == pytest.approx(0.575, abs=0.002)
    text = overlap_feedback(report)
    assert text.startswith("图层[0] 卡片 大部分在画布外（只有 57% 在画布内）。")
    assert "anchor 为中心时 position 应是元素中心坐标" in text and "几乎叠在一起" not in text
    assert report.free_y_ranges == []
    error = LayoutOverlapError(report)
    assert error.model_feedback.startswith("图层摆放超出画布: 图层[0] 卡片")
    assert str(error) == "images sit off canvas: image [0] card_bg is mostly off canvas (only 57% inside)"


def test_offcanvas_threshold_and_alpha_crop():
    # 62.5% inside (250 of 400): fine.
    mostly_in = _image("card_bg", A_URL, (-150, 80, 400, 500), z=2)
    assert check_layout_overlap(_dsl([mostly_in], TALL_W, TALL_H), _metas([A_URL])).violations == []
    # Only transparent padding hangs off canvas: the alpha-cropped content (x 180-400) is inside.
    padded = _image("card_bg", A_URL, (-170, 80, 400, 500), z=2)
    metas = _metas([A_URL], m0={"alpha_bbox": [180, 0, 220, 500], "image_width": 400, "image_height": 500})
    assert check_layout_overlap(_dsl([padded], TALL_W, TALL_H), metas).violations == []


def test_offcanvas_exemptions():
    off = (-500, 100, 560, 600)
    # caller-positioned layers are never moved
    positioned = _metas([A_URL, B_URL], {0: off})
    layers = [_image("a", A_URL, off), _image("b", B_URL, (100, 900, 200, 80))]
    assert check_layout_overlap(_dsl(layers), positioned).violations == []
    # oversized panning backdrop (>= 60% of the canvas)
    backdrop = _image("a", A_URL, (-700, 0, 1500, 1000))
    assert check_layout_overlap(_dsl([backdrop]), _metas([A_URL])).violations == []
    # hidden (opacity < 5%)
    hidden = _image("a", A_URL, off, opacity=_static(0.02))
    assert check_layout_overlap(_dsl([hidden]), _metas([A_URL])).violations == []


def _move(t0, t1, start, end):
    return {"a": True, "animation": [{"t": [t0, t1], "start": start, "end": end, "easing": [0, 0, 1, 1]}]}


def test_offcanvas_must_hold_at_both_sample_times():
    # still flying in at 50%, settled inside at the last frame
    entering = _image("a", A_URL, (0, 0, 200, 200), position=_move(0, 3, [-300, 500, 0], [375, 500, 0]))
    assert check_layout_overlap(_dsl([entering]), _metas([A_URL])).violations == []
    # flies out after 50% (exit), parked outside at the end
    leaving = _image("a", A_URL, (0, 0, 200, 200), position=_move(2.5, 3.5, [375, 500, 0], [-300, 500, 0]))
    assert check_layout_overlap(_dsl([leaving]), _metas([A_URL])).violations == []
    # only appears later (time_range), off canvas at the end only
    late = _image("a", A_URL, (-300, 400, 200, 200), time_range=[3, 4])
    assert check_layout_overlap(_dsl([late]), _metas([A_URL])).violations == []
    # parked outside at both times
    parked = _image("a", A_URL, (0, 0, 200, 200), position=_move(0, 1, [375, 500, 0], [-300, 500, 0]))
    assert [r["rule"] for r in check_layout_overlap(_dsl([parked]), _metas([A_URL])).violations] == ["offcanvas"]


def test_offcanvas_rule_follows_parent_null():
    # The same mispairing on a parent null: the child sits at the group's origin (-170, 80).
    group = {"id": "g", "name": "g", "type": "null", "width": 400, "height": 500, "parent": None,
             "description": {"self": "g", "composite": "g"}, "time_range": [0, 4],
             "position": _static([30, 330, 0]), "anchor": _static([200, 250, 0]),
             "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]), "opacity": _static(1),
             "children": [_image("card_bg", A_URL, (0, 0, 400, 500), anchor=(0, 0), parent="g")]}
    report = check_layout_overlap(_dsl([group], TALL_W, TALL_H), _metas([A_URL]))
    assert [r["coverer_id"] for r in report.violations] == ["card_bg"]


def test_a_child_image_ranks_in_front_of_its_visible_parent():
    # Paint order: children are painted above a visible parent, so the child
    # covers the card (not the card the child).
    child = _image("child", PORTRAIT_URLS[1], (50, 50, 300, 300), anchor=(0, 0), parent="card")
    card = _image("card", PORTRAIT_URLS[0], (100, 100, 400, 400), z=1, children=[child])
    dsl, metas = _dsl([card]), _metas(PORTRAIT_URLS[:2])
    prints = {f.key: f for f in footprints_at(dsl, metas, [], 1.0)}
    assert prints["child"].rank < prints["card"].rank
    report = check_layout_overlap(dsl, metas)
    assert [(v["coverer_id"], v["covered_id"]) for v in report.violations] == [("child", "card")]


def test_last_attempt_overlap_log_line_is_english_and_the_feedback_is_unchanged():
    # The "returned with the current layout" log line names the violations in
    # English (violation_text); the Chinese labels stay model-facing only.
    import re

    a, b = "https://x.invalid/a.png", "https://x.invalid/b.png"
    banner = _image("banner", a, (100, 400, 500, 100), z=1, name="横幅")
    card = _image("card", b, (80, 380, 560, 600), z=2, name="卡片")
    logs = []
    warning = wlu._check_layout_overlap(_dsl([banner, card]), _metas([a, b]), AgentInput(text="t", layer_urls=[a, b]),
                                        logs, "run-1", "with_layer_urls", attempt=2, max_attempts=2)
    assert warning["code"] == "layout_overlap_unresolved"
    [line] = [text for text in logs if "overlap not resolved" in text]
    assert line.endswith("returned with the current layout: image [1] card covers about 100% of image [0] banner")
    assert not re.search(r"[\u4e00-\u9fff]", line)
    report = check_layout_overlap(_dsl([banner, card]), _metas([a, b]))
    assert "图层[1] 卡片 盖住了图层[0] 横幅约 100%" in overlap_feedback(report)
