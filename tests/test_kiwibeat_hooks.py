"""kiwibeat imports on its own (stdlib, Pillow, requests); what the four hooks do when nothing is injected."""
from __future__ import annotations

import ast
import base64
import dataclasses
import importlib
import importlib.util
import io
import pkgutil
import sys
import sysconfig
from pathlib import Path

import pytest
from PIL import Image

import kiwibeat
from kiwibeat import orchestrator
from kiwibeat.config import AgentConfig
from kiwibeat.converter import default_converter
from kiwibeat.core import image_resources as image_resources_module
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import ImageResourceError, RouterError
from kiwibeat.core.image_resources import ImageResources
from kiwibeat.core.local_files import file_url_to_path
from kiwibeat.core.types import AgentInput, OutputFormat
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.splitter.base import build_splitter
from kiwibeat.splitter.mock import MockLayerSplitter

from .test_pipeline_text_only import _StubLLM, _config, _valid_dsl

PACKAGE_DIR = Path(kiwibeat.__file__).resolve().parent
# The runtime dependencies (pyproject.toml) by import name; urllib3 comes with requests.
THIRD_PARTY = {"PIL", "requests", "urllib3"}


def _is_stdlib(name: str) -> bool:
    if name in sys.builtin_module_names:
        return True
    spec = importlib.util.find_spec(name)
    if spec is None:
        return False
    if spec.origin in (None, "built-in", "frozen"):
        return True
    origin = Path(spec.origin).resolve()
    stdlib = Path(sysconfig.get_paths()["stdlib"]).resolve()
    return stdlib in origin.parents and "site-packages" not in origin.parts


def test_every_module_imports():
    imported = [info.name for info in pkgutil.walk_packages(kiwibeat.__path__, "kiwibeat.")]
    for name in imported:
        importlib.import_module(name)
    assert len(imported) >= 55


def test_modules_import_only_the_stdlib_and_the_declared_dependencies():
    offenders = []
    for path in PACKAGE_DIR.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                if top != "kiwibeat" and top not in THIRD_PARTY and not _is_stdlib(top):
                    offenders.append(f"{path.name}:{node.lineno}:{name}")
    assert offenders == []
    assert _is_stdlib("json") and not _is_stdlib("requests") and not _is_stdlib("no_such_module_here")


def test_prompt_files_ship_inside_the_package():
    cfg = AgentConfig()
    for path in (cfg.prompt_text_only, cfg.prompt_with_layers, cfg.prompt_dsl_edit, cfg.prompt_dsl_layer_edit):
        assert path.is_file() and path.resolve().parent == PACKAGE_DIR / "prompts"


# --- converter ----------------------------------------------------------------

def test_no_converter_is_built_in():
    assert default_converter() is None
    cfg = AgentConfig()
    assert PipelineDeps(llm=None, prompts=None, config=cfg).converter is None


def _run(tmp_path, output_format, **kwargs):
    llm = _StubLLM([_valid_dsl()])
    inp = AgentInput(text="t", output_format=output_format)
    return llm, orchestrator.run(inp, _config(tmp_path), llm=llm, **kwargs)


def test_ir_output_without_converter_returns_the_dsl_only(tmp_path):
    llm, out = _run(tmp_path, OutputFormat.IR)
    assert len(llm.calls) == 1
    assert out.dsl["layers"][0]["id"] == "L1"
    assert out.lottie_json == "" and out.ge_json == ""
    assert not any("DSL → IR → Lottie ok" in line for line in out.logs)


@pytest.mark.parametrize("output_format", [OutputFormat.LOTTIE, OutputFormat.GE])
def test_lottie_or_ge_without_converter_is_rejected_before_the_model(tmp_path, output_format):
    llm = _StubLLM([_valid_dsl()])
    with pytest.raises(RouterError, match="converter") as caught:
        orchestrator.run(AgentInput(text="t", output_format=output_format), _config(tmp_path), llm=llm)
    assert describe_failure(caught.value)["error_code"] == "INVALID_REQUEST"
    assert llm.calls == []   # rejected in request setup, before any model call


def test_output_defaults_to_the_dsl(tmp_path):
    assert AgentInput(text="t").output_format == OutputFormat.IR
    llm, out = _run(tmp_path, AgentInput(text="t").output_format)
    assert out.output_format == OutputFormat.IR and out.lottie_json == ""


def test_injected_converter_is_used(tmp_path):
    calls = []

    class Converter:
        def dsl_to_lottie(self, dsl, **kwargs):
            calls.append(kwargs)
            return None, {"v": "5", "w": 100, "h": 100, "layers": []}

        def lottie_to_ge(self, lottie, *, work_dir):
            raise AssertionError("not asked for GE")

    _, out = _run(tmp_path, OutputFormat.LOTTIE, converter=Converter())
    assert len(calls) == 1 and '"layers": []' in out.lottie_json


# --- asset retrieval ------------------------------------------------------------

def test_retrieval_without_a_resolver_is_refused_before_the_model(tmp_path):
    cfg = dataclasses.replace(_config(tmp_path), retrieve_images=True)
    llm = _StubLLM([_valid_dsl()])
    with pytest.raises(RouterError, match="asset_resolver"):
        orchestrator.run(AgentInput(text="t", enable_retrieval=True, output_format=OutputFormat.IR), cfg, llm=llm)
    assert llm.calls == []


def test_retrieval_flags_alone_do_not_need_a_resolver(tmp_path):
    # retrieve_images (e.g. set by a deployment's configuration) without enable_retrieval in the request
    cfg = dataclasses.replace(_config(tmp_path), retrieve_images=True)
    llm = _StubLLM([_valid_dsl()])
    orchestrator.run(AgentInput(text="t", output_format=OutputFormat.IR), cfg, llm=llm)
    cfg = dataclasses.replace(cfg, retrieve_images=False)
    llm = _StubLLM([_valid_dsl()])
    orchestrator.run(AgentInput(text="t", enable_retrieval=True, output_format=OutputFormat.IR), cfg, llm=llm)


def test_injected_resolver_is_called_like_the_internal_one(tmp_path):
    cfg = dataclasses.replace(_config(tmp_path), retrieve_images=True)
    seen = []

    def resolver(dsl, *, topk):
        seen.append(topk)
        return [{"layer_id": "L1", "query": "q", "url": "https://assets.example.com/a.png", "fallback": False}]

    out = orchestrator.run(AgentInput(text="t", enable_retrieval=True, output_format=OutputFormat.IR), cfg,
                           llm=_StubLLM([_valid_dsl()]), asset_resolver=resolver)
    assert seen == [cfg.retrieve_topk]
    assert any("layer=L1" in line for line in out.logs)


# --- image upload ----------------------------------------------------------------

def _png_data_uri():
    buffer = io.BytesIO()
    Image.new("RGBA", (2, 2), (255, 0, 0, 255)).save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def test_without_an_uploader_publishing_fails_as_an_upload_error(monkeypatch):
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", None)
    with pytest.raises(ImageResourceError) as caught:
        ImageResources().url(_png_data_uri())
    assert isinstance(caught.value.__cause__, ValueError)


def test_run_without_an_uploader_falls_back_to_the_local_store(monkeypatch, tmp_path):
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", None)
    built = []
    real = ImageResources
    monkeypatch.setattr(orchestrator, "ImageResources", lambda *a, **kw: built.append(real(*a, **kw)) or built[-1])
    orchestrator.run(AgentInput(text="t"), AgentConfig(output_root=tmp_path), llm=_StubLLM([_valid_dsl()]))
    url = built[0].url(_png_data_uri())
    assert url.startswith("file://")
    assert file_url_to_path(url).parent == (tmp_path / "assets").resolve()


def test_default_uploader_is_read_at_call_time(monkeypatch):
    resources = ImageResources()
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", lambda data, name: "https://assets.example.com/x.png")
    assert resources.url(_png_data_uri()) == "https://assets.example.com/x.png"


# --- splitter ----------------------------------------------------------------------

def test_only_the_mock_splitter_is_built_in():
    assert isinstance(build_splitter(AgentConfig(splitter_impl="mock")), MockLayerSplitter)
    for impl in (None, "", "http", "unknown"):
        assert build_splitter(AgentConfig(splitter_impl=impl)) is None
