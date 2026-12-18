"""Tests for base_dsl URL support in edit_common.resolve_base() and fetch_dsl_from_url().

Verifies that:
  - dict base_dsl still works (unchanged)
  - string URL base_dsl is fetched and parsed
  - invalid URLs, bad JSON, and missing DSL keys raise EditError
  - parent_run_id fallback still works when base_dsl is None
  - normalize_for_run handles URL base_dsl for regenerate
"""
from __future__ import annotations

import json
from unittest.mock import patch, MagicMock

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import EditError
from kiwibeat.orchestrator import normalize_for_run
from kiwibeat.pipelines.edit_common import fetch_dsl_from_url, resolve_base
from kiwibeat.core.types import AgentInput, PipelineName
from kiwibeat.router import Router

from .conftest import stub_config


def _response():
    response = MagicMock()
    def chunks(**kwargs):
        if response.json.side_effect:
            return iter([b"invalid-json"])
        return iter([json.dumps(response.json.return_value).encode()])
    response.iter_content.side_effect = chunks
    return response


# ---- fixtures ----

def _config(tmp_path):
    return stub_config(
        output_root=tmp_path / "agent_output",
    )


def _base(w=400, h=400, duration=2.0):
    return {
        "meta": {"name": "test", "duration": duration, "fps": 30, "width": w, "height": h, "loop": True},
        "layers": [
            {
                "id": "L1", "name": "L1", "type": "layer", "width": 10, "height": 10,
                "description": {"self": "L1", "composite": "L1"},
                "time_range": [0, 2.0],
                "position": {"a": False, "value": [50, 50, 0]},
                "rotation": {"a": False, "value": [0, 0, 0]},
                "scale": {"a": False, "value": [1.0, 1.0, 1.0]},
                "anchor": {"a": False, "value": [5, 5, 0]},
                "opacity": {"a": False, "value": 1.0},
                "asset": {"source": "llm_svg", "format": "svg",
                          "svg": "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10' width='10' height='10'><rect width='10' height='10'/></svg>",
                          "url": "", "prompt": "L1"},
            }
        ],
    }


# ---- fetch_dsl_from_url tests ----

def test_fetch_dsl_from_url_success():
    """Valid URL returns a valid DSL dict."""
    dsl = _base()
    mock_resp = _response()
    mock_resp.json.return_value = dsl
    mock_resp.content = json.dumps(dsl).encode()
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        result = fetch_dsl_from_url("https://example.com/dsl.json")
    assert result["meta"]["name"] == "test"
    assert "layers" in result


def test_fetch_dsl_from_url_non_http_raises():
    """Non-http(s) URL strings are rejected."""
    with pytest.raises(EditError, match="http"):
        fetch_dsl_from_url("ftp://example.com/dsl.json")
    with pytest.raises(EditError, match="http"):
        fetch_dsl_from_url("/local/path/dsl.json")
    with pytest.raises(EditError, match="http"):
        fetch_dsl_from_url("just-a-string")


def test_fetch_dsl_from_url_network_error_raises():
    """Network errors raise EditError."""
    with patch("kiwibeat.pipelines.edit_common.requests.get", side_effect=Exception("timeout")):
        with pytest.raises(EditError, match="downloading the base_dsl URL failed"):
            fetch_dsl_from_url("https://example.com/dsl.json")


def test_fetch_dsl_from_url_invalid_json_raises():
    """Non-JSON response raises EditError."""
    mock_resp = _response()
    mock_resp.json.side_effect = ValueError("bad json")
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        with pytest.raises(EditError, match="did not return valid JSON"):
            fetch_dsl_from_url("https://example.com/dsl.json")


def test_fetch_dsl_from_url_non_object_raises():
    """JSON array (not object) raises EditError."""
    mock_resp = _response()
    mock_resp.json.return_value = [1, 2, 3]
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        with pytest.raises(EditError, match="did not return a JSON object"):
            fetch_dsl_from_url("https://example.com/dsl.json")


def test_fetch_dsl_from_url_missing_meta_raises():
    """JSON without 'meta' key raises EditError."""
    mock_resp = _response()
    mock_resp.json.return_value = {"layers": []}
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        with pytest.raises(EditError, match="'meta'"):
            fetch_dsl_from_url("https://example.com/dsl.json")


def test_fetch_dsl_from_url_missing_meta_lottie_hint():
    """JSON that looks like Lottie (has v+fr but no meta) includes a Lottie hint."""
    mock_resp = _response()
    mock_resp.json.return_value = {"v": "5.9.0", "fr": 30, "layers": [], "w": 400, "h": 400}
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        with pytest.raises(EditError, match="Lottie"):
            fetch_dsl_from_url("https://example.com/lottie.json")


def test_fetch_dsl_from_url_missing_layers_raises():
    """JSON without 'layers' key raises EditError."""
    mock_resp = _response()
    mock_resp.json.return_value = {"meta": {}}
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        with pytest.raises(EditError, match="'layers'"):
            fetch_dsl_from_url("https://example.com/dsl.json")


def test_fetch_dsl_from_url_missing_layers_elements_hint():
    """JSON with 'elements' instead of 'layers' includes a helpful hint."""
    mock_resp = _response()
    mock_resp.json.return_value = {"meta": {"width": 800, "height": 600}, "elements": []}
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        with pytest.raises(EditError, match="elements"):
            fetch_dsl_from_url("https://example.com/wrong-format.json")


def test_fetch_dsl_from_url_missing_layers_lottie_hint():
    """JSON with meta+v+fr but no 'layers' includes a Lottie hint."""
    mock_resp = _response()
    mock_resp.json.return_value = {"meta": {"name": "x"}, "v": "5.9.0", "fr": 30}
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        with pytest.raises(EditError, match="Lottie"):
            fetch_dsl_from_url("https://example.com/lottie-like.json")


# ---- resolve_base tests ----

def test_resolve_base_dict(tmp_path):
    """Inline dict base_dsl works (unchanged behavior)."""
    cfg = _config(tmp_path)
    base = _base()
    inp = AgentInput(text="", edit_instruction="改", base_dsl=base)
    result = resolve_base(inp, cfg)
    assert result["meta"]["name"] == "test"
    # Should be a deep copy, not the same object
    assert result is not base


def test_resolve_base_url(tmp_path):
    """URL string base_dsl is fetched and parsed."""
    cfg = _config(tmp_path)
    dsl = _base()
    mock_resp = _response()
    mock_resp.json.return_value = dsl
    mock_resp.content = json.dumps(dsl).encode()
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        inp = AgentInput(text="", edit_instruction="改", base_dsl="https://example.com/dsl.json")
        result = resolve_base(inp, cfg)
    assert result["meta"]["name"] == "test"
    assert "layers" in result


def test_resolve_base_url_failure(tmp_path):
    """URL string base_dsl that fails to download raises EditError."""
    cfg = _config(tmp_path)
    with patch("kiwibeat.pipelines.edit_common.requests.get", side_effect=Exception("timeout")):
        inp = AgentInput(text="", edit_instruction="改", base_dsl="https://example.com/bad.json")
        with pytest.raises(EditError, match="downloading the base_dsl URL failed"):
            resolve_base(inp, cfg)


def test_resolve_base_parent_run_id(tmp_path):
    """parent_run_id fallback still works when base_dsl is None."""
    cfg = _config(tmp_path)
    base = _base()
    parent_dir = cfg.output_root / "20260101_000000_parent"
    parent_dir.mkdir(parents=True)
    (parent_dir / "dsl.json").write_text(json.dumps(base), encoding="utf-8")

    inp = AgentInput(text="", edit_instruction="改", parent_run_id="20260101_000000_parent")
    result = resolve_base(inp, cfg)
    assert result["meta"]["name"] == "test"


def test_resolve_base_nothing_raises(tmp_path):
    """No base_dsl and no parent_run_id raises EditError."""
    cfg = _config(tmp_path)
    inp = AgentInput(text="", edit_instruction="改")
    with pytest.raises(EditError, match="base_dsl"):
        resolve_base(inp, cfg)


def test_resolve_base_invalid_type_raises(tmp_path):
    """base_dsl with an invalid type (e.g. list, int) raises EditError with type info."""
    cfg = _config(tmp_path)
    inp = AgentInput(text="", edit_instruction="改", base_dsl=[1, 2, 3])
    with pytest.raises(EditError, match="invalid base_dsl type"):
        resolve_base(inp, cfg)


def test_resolve_base_dict_takes_precedence_over_parent(tmp_path):
    """Inline dict takes precedence over parent_run_id."""
    cfg = _config(tmp_path)
    # Create a parent run with a different DSL
    parent_dir = cfg.output_root / "20260101_000000_parent"
    parent_dir.mkdir(parents=True)
    parent_dsl = _base(w=100, h=100)
    (parent_dir / "dsl.json").write_text(json.dumps(parent_dsl), encoding="utf-8")

    inline_dsl = _base(w=800, h=600)
    inp = AgentInput(text="", edit_instruction="改", base_dsl=inline_dsl, parent_run_id="20260101_000000_parent")
    result = resolve_base(inp, cfg)
    # Should use inline dict (800x600), not parent (100x100)
    assert result["meta"]["width"] == 800
    assert result["meta"]["height"] == 600


def test_resolve_base_url_takes_precedence_over_parent(tmp_path):
    """URL string takes precedence over parent_run_id."""
    cfg = _config(tmp_path)
    # Create a parent run with a different DSL
    parent_dir = cfg.output_root / "20260101_000000_parent"
    parent_dir.mkdir(parents=True)
    parent_dsl = _base(w=100, h=100)
    (parent_dir / "dsl.json").write_text(json.dumps(parent_dsl), encoding="utf-8")

    url_dsl = _base(w=800, h=600)
    mock_resp = _response()
    mock_resp.json.return_value = url_dsl
    mock_resp.content = json.dumps(url_dsl).encode()
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        inp = AgentInput(
            text="", edit_instruction="改",
            base_dsl="https://example.com/dsl.json",
            parent_run_id="20260101_000000_parent",
        )
        result = resolve_base(inp, cfg)
    assert result["meta"]["width"] == 800
    assert result["meta"]["height"] == 600


# ---- normalize_for_run with URL base_dsl ----

def test_normalize_regenerate_with_url_base_dsl():
    """When base_dsl is a URL and regenerate=True, the URL is fetched so
    user asset URLs and retrieval modality can be detected."""
    dsl = _base()
    dsl["layers"][0]["asset"] = {
        "source": "user", "url": "http://x/a.png", "format": "", "prompt": "",
    }
    mock_resp = _response()
    mock_resp.json.return_value = dsl
    mock_resp.content = json.dumps(dsl).encode()
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        inp = AgentInput(
            text="原始", edit_instruction="整体放慢", regenerate=True,
            base_dsl="https://example.com/dsl.json",
        )
        norm = normalize_for_run(inp)
    assert norm.edit_instruction is None
    assert "原始" in norm.text and "整体放慢" in norm.text
    assert norm.layer_urls == ["http://x/a.png"]
    assert Router.route(norm) == PipelineName.WITH_LAYER_URLS


def test_normalize_regenerate_url_base_retrieved_enables_retrieval():
    """When base_dsl is a URL with retrieved assets, enable_retrieval is set."""
    dsl = _base()
    dsl["layers"][0]["asset"] = {
        "source": "retrieved", "url": "http://x/r.png", "format": "", "prompt": "",
    }
    mock_resp = _response()
    mock_resp.json.return_value = dsl
    mock_resp.content = json.dumps(dsl).encode()
    mock_resp.raise_for_status = MagicMock()
    with patch("kiwibeat.pipelines.edit_common.requests.get", return_value=mock_resp):
        inp = AgentInput(
            text="", edit_instruction="重做", regenerate=True,
            base_dsl="https://example.com/dsl.json",
        )
        norm = normalize_for_run(inp)
    assert norm.enable_retrieval is True


def test_normalize_non_regenerate_url_base_no_fetch():
    """When regenerate=False, base_dsl URL is NOT fetched in normalize_for_run
    (it will be fetched later in resolve_base). The dict isinstance checks
    simply skip the URL path."""
    inp = AgentInput(
        text="", edit_instruction="改",
        base_dsl="https://example.com/dsl.json",
    )
    # Should not raise — no URL fetch happens for non-regenerate path
    norm = normalize_for_run(inp)
    assert norm.edit_instruction == "改"
    assert norm.base_dsl == "https://example.com/dsl.json"


# ---- Router with URL base_dsl ----

def test_router_routes_url_base_dsl_to_edit_dsl():
    """A non-empty string base_dsl is truthy, so has_base=True → edit mode."""
    inp = AgentInput(
        text="", edit_instruction="改一下",
        base_dsl="https://example.com/dsl.json",
    )
    assert Router.route(inp) == PipelineName.EDIT_DSL


def test_router_routes_url_base_dsl_with_targets_to_edit_layers():
    """URL base_dsl + target_layers → EDIT_LAYERS."""
    inp = AgentInput(
        text="", edit_instruction="改", base_dsl="https://example.com/dsl.json",
        target_layers=["L1"],
    )
    assert Router.route(inp) == PipelineName.EDIT_LAYERS
