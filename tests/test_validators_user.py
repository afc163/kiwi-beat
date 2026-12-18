import contextlib

import pytest

from kiwibeat.core.errors import UserAssetError
from kiwibeat.core.validators.user_assets import validate_user_assets


@contextlib.contextmanager
def _rejected(english, chinese):
    """English message; the model's diagnostic (``model_feedback``) keeps the Chinese text."""
    with pytest.raises(UserAssetError, match=english) as caught:
        yield
    assert chinese in caught.value.model_feedback


def _layer(layer_id: str, source: str, url: str = ""):
    asset = {"source": source, "url": url, "format": "" if source == "user" else "svg"}
    if source == "llm_svg":
        asset["svg"] = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1 1'/>"
    return {
        "id": layer_id,
        "name": layer_id,
        "type": "layer",
        "width": 10,
        "height": 10,
        "description": {"self": "", "composite": ""},
        "time_range": [0, 1],
        "asset": asset,
    }


def _dsl(layers):
    return {
        "meta": {"name": "t", "duration": 1, "fps": 30, "width": 10, "height": 10, "loop": False},
        "layers": layers,
    }


def test_all_urls_present_passes():
    dsl = _dsl([
        _layer("L1", "user", "http://x/a.png"),
        _layer("L2", "user", "http://x/b.png?v=2"),
    ])
    validate_user_assets(dsl, expected_urls=["http://x/a.png", "http://x/b.png?v=2"])


def test_missing_url_raises():
    dsl = _dsl([_layer("L1", "user", "http://x/a.png")])
    with _rejected("used by no layer", "未被任何 layer 使用"):
        validate_user_assets(dsl, expected_urls=["http://x/a.png", "http://x/b.png"])


def test_extra_url_raises():
    dsl = _dsl([
        _layer("L1", "user", "http://x/a.png"),
        _layer("L2", "user", "http://x/STRANGE.png"),
    ])
    with _rejected("not among the inputs", "未在输入集合中"):
        validate_user_assets(dsl, expected_urls=["http://x/a.png"])


def test_duplicate_url_raises():
    dsl = _dsl([
        _layer("L1", "user", "http://x/a.png"),
        _layer("L2", "user", "http://x/a.png"),
    ])
    with _rejected("used more often than they were given", "重复"):
        validate_user_assets(dsl, expected_urls=["http://x/a.png"])


def test_repeated_input_url_allows_matching_distinct_layers():
    url = "http://x/a.png?v=2"
    dsl = _dsl([_layer("left", "user", url), _layer("right", "user", url)])
    validate_user_assets(dsl, expected_urls=iter([url, url]))


def test_repeated_input_cannot_be_silently_merged():
    url = "http://x/a.png"
    with _rejected("too few layer instances", "实例数量不足"):
        validate_user_assets(_dsl([_layer("left", "user", url)]), expected_urls=[url, url])


def test_repeated_input_requires_distinct_ids():
    url = "http://x/a.png"
    with _rejected("ids must be unique", "id 不唯一"):
        validate_user_assets(_dsl([_layer("same", "user", url), _layer("same", "user", url)]),
                             expected_urls=[url, url])


def test_repeated_input_cannot_collide_with_group_id():
    url = "http://x/a.png"
    group = {"id": "left", "type": "null", "children": [_layer("right", "user", url)]}
    with _rejected("ids must be unique", "id 不唯一"):
        validate_user_assets(_dsl([_layer("left", "user", url), group]), expected_urls=[url, url])


@pytest.mark.parametrize("ident", [None, "", " ", 42])
def test_repeated_input_requires_valid_ids(ident):
    url = "http://x/a.png"
    with _rejected("needs a non-empty string id", "非空字符串 id"):
        validate_user_assets(_dsl([_layer(ident, "user", url), _layer("right", "user", url)]),
                             expected_urls=[url, url])


def test_repeated_input_cannot_be_overproduced():
    url = "http://x/a.png"
    with _rejected(r"\(input 2, output 3\)", "输入 2 次，输出 3 次"):
        validate_user_assets(_dsl([_layer(str(i), "user", url) for i in range(3)]), expected_urls=[url, url])


def test_repeated_input_nested_and_subset():
    url = "http://x/a.png"
    group = {"id": "group", "type": "null", "children": [_layer("right", "user", url)]}
    validate_user_assets(_dsl([_layer("left", "user", url), group]), expected_urls=[url, url])
    validate_user_assets(_dsl([_layer("left", "user", url)]), expected_urls=[url, url], require_all=False)
    with _rejected("used more often than they were given", "重复"):
        validate_user_assets(_dsl([_layer(str(i), "user", url) for i in range(3)]), expected_urls=[url, url], require_all=False)


def test_empty_url_string_raises():
    bad = _layer("L1", "user", "")
    with _rejected("but no url", "缺少 url"):
        validate_user_assets(_dsl([bad]), expected_urls=["http://x/a.png"])


def test_query_string_must_match_exactly():
    """LLM must not strip ?v=2 when filling the URL back."""
    dsl = _dsl([_layer("L1", "user", "http://x/a.png")])  # missing ?v=2
    with _rejected("not among the inputs", "未在输入集合中"):
        validate_user_assets(dsl, expected_urls=["http://x/a.png?v=2"])


def test_mixed_with_llm_svg_layers_ignored_here():
    """source=llm_svg layers are not the responsibility of this validator."""
    dsl = _dsl([
        _layer("user_layer", "user", "http://x/a.png"),
        _layer("svg_decoration", "llm_svg"),
    ])
    validate_user_assets(dsl, expected_urls=["http://x/a.png"])  # passes


def test_retrieved_layers_ignored_here():
    dsl = _dsl([
        _layer("user_layer", "user", "http://x/a.png"),
        _layer("retrieved_layer", "retrieved", "http://x/retrieved.png"),
    ])
    validate_user_assets(dsl, expected_urls=["http://x/a.png"])  # passes


def test_require_all_false_allows_subset_use():
    dsl = _dsl([_layer("L1", "user", "http://x/a.png")])
    validate_user_assets(
        dsl,
        expected_urls=["http://x/a.png", "http://x/b.png"],
        require_all=False,
    )


def test_empty_expected_urls_raises():
    dsl = _dsl([_layer("L1", "user", "http://x/a.png")])
    with _rejected("expected_urls is empty", "expected_urls 为空"):
        validate_user_assets(dsl, expected_urls=[])


def test_nested_children_layers_walked():
    parent = {
        "id": "P", "name": "P", "type": "null",
        "width": 0, "height": 0,
        "description": {"self": "", "composite": ""},
        "time_range": [0, 1],
        "children": [_layer("C", "user", "http://x/a.png")],
    }
    validate_user_assets(_dsl([parent]), expected_urls=["http://x/a.png"])
