import json
import logging

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import EditError, LLMSchemaError
from kiwibeat.llm.client import LLMClient
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.observability import (
    PipelineLog,
    count_layers,
    json_structure_balance,
    summarize_agent_input,
    summarize_request_dict,
)
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.edit_layers import (
    EditLayersPipeline,
    _resolve_target_ids,
    _target_candidates,
)
from kiwibeat.core.types import AgentInput


def _base_with_secret() -> dict:
    return {
        "meta": {
            "name": "demo",
            "duration": 2,
            "fps": 30,
            "width": 400,
            "height": 400,
        },
        "layers": [
            {
                "id": "ge_layer_0_text_image",
                "name": "示例按钮",
                "type": "layer",
                "asset": {
                    "source": "llm_svg",
                    "svg": "INLINE_DSL_SECRET_SHOULD_NOT_BE_LOGGED",
                },
            }
        ],
    }


def test_request_summaries_keep_user_fields_and_urls_but_not_inline_dsl():
    base = _base_with_secret()
    req = {
        "edit_instruction": "给按钮做剧烈晃动",
        "base_dsl": base,
        "ref_image_url": "https://example.com/ref.png",
        "layer_urls": ["https://example.com/layer.png"],
        "replacement_assets": {"ge_layer_0_text_image": "https://example.com/new.png"},
        "decomposition_spec": "拆出背景、标题和商品主体",
    }

    raw_summary = summarize_request_dict(req)
    agent_summary = summarize_agent_input(
        AgentInput(
            edit_instruction=req["edit_instruction"],
            base_dsl=base,
            ref_image_url=req["ref_image_url"],
            layer_urls=req["layer_urls"],
            replacement_assets=req["replacement_assets"],
        )
    )
    rendered = json.dumps([raw_summary, agent_summary], ensure_ascii=False)

    assert req["edit_instruction"] in rendered
    assert req["ref_image_url"] in rendered
    assert req["layer_urls"][0] in rendered
    assert req["replacement_assets"]["ge_layer_0_text_image"] in rendered
    assert raw_summary["decomposition_spec"] == req["decomposition_spec"]
    assert "decomposition_spec_chars" not in raw_summary
    assert "INLINE_DSL_SECRET_SHOULD_NOT_BE_LOGGED" not in rendered
    assert raw_summary["inline_base"]["recursive_layers"] == 1
    assert raw_summary["inline_base"]["sha256"]


def test_pipeline_log_emits_immediately_even_without_response_debug(caplog):
    logger = logging.getLogger("tests.pipeline_log")
    caplog.set_level(logging.INFO, logger=logger.name)
    logs = PipelineLog(logger, "trace-1", "edit_dsl")

    logs.append("LLM 编辑中")

    assert logs == ["LLM 编辑中"]
    assert any(
        '"event":"pipeline_progress"' in record.message
        and '"trace_id":"trace-1"' in record.message
        for record in caplog.records
    )


def test_target_candidates_diagnose_text_image_without_relaxing_exact_match():
    base = _base_with_secret()

    with pytest.raises(EditError):
        _resolve_target_ids(base, ["TEXT_IMAGE"])

    assert _target_candidates(base, ["TEXT_IMAGE"]) == [
        {
            "id": "ge_layer_0_text_image",
            "name": "示例按钮",
            "reason": "suffix_id",
        }
    ]


def test_target_resolution_failure_logs_candidates(tmp_path, caplog):
    cfg = AgentConfig(output_root=tmp_path / "runs")
    deps = PipelineDeps(
        llm=object(),
        prompts=PromptRegistry(cfg),
        config=cfg,
        debug=False,
        run_id="target-trace",
    )
    caplog.set_level(logging.INFO, logger="kiwibeat.pipelines.edit_layers")

    with pytest.raises(EditError):
        EditLayersPipeline().run(
            AgentInput(
                edit_instruction="让按钮剧烈晃动",
                base_dsl=_base_with_secret(),
                target_layers=["TEXT_IMAGE"],
            ),
            deps,
        )

    event = next(
        json.loads(record.message)
        for record in caplog.records
        if '"event":"target_resolution_failed"' in record.message
    )
    assert event["trace_id"] == "target-trace"
    assert event["requested_targets"] == ["TEXT_IMAGE"]
    assert event["candidates"][0]["id"] == "ge_layer_0_text_image"
    assert "INLINE_DSL_SECRET_SHOULD_NOT_BE_LOGGED" not in json.dumps(event)


def test_malformed_model_json_records_truncation_metadata_without_output_text():
    client = LLMClient(AgentConfig())
    raw = '{"meta":{"name":"demo"},"layers":[{"id":"L1"}'
    client.last_call_meta = {"finish_reason": "stop"}

    with pytest.raises(LLMSchemaError):
        client._parse_model_json(raw)

    meta = client.last_call_meta
    assert meta["finish_reason"] == "stop"
    assert meta["parse_ok"] is False
    assert meta["model_output_chars"] == len(raw)
    assert meta["json_error_position"] > 0
    assert meta["json_balance"] == {
        "brace_delta": 1,
        "bracket_delta": 1,
        "unterminated_string": 0,
    }
    assert raw not in json.dumps(meta, ensure_ascii=False)


def test_llm_http_logging_never_dumps_full_request_or_response(monkeypatch, caplog):
    class FakeResponse:
        status_code = 200
        headers = {"Content-Type": "application/json"}
        text = json.dumps(
            {"choices": [{"message": {"content": "MODEL_RESPONSE_SECRET"}}]}
        )
        content = text.encode()

        def raise_for_status(self):
            return None

    class Session:  # the non-stream transport posts through the pooled session
        def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    caplog.set_level(logging.DEBUG, logger="kiwibeat.llm.client")
    client = LLMClient(AgentConfig())
    client.last_call_meta = {}

    result = client._post_and_extract_text(
        "https://example.com/v1/chat/completions",
        {"Authorization": "Bearer TOKEN_SECRET"},
        {"messages": [{"role": "user", "content": "ASSEMBLED_PROMPT_SECRET"}]},
        provider_name="test-provider",
        model="test-model",
    )

    assert result == "MODEL_RESPONSE_SECRET"
    rendered_logs = "\n".join(record.message for record in caplog.records)
    assert "ASSEMBLED_PROMPT_SECRET" not in rendered_logs
    assert "MODEL_RESPONSE_SECRET" not in rendered_logs
    assert "TOKEN_SECRET" not in rendered_logs


def test_sse_metadata_records_done_finish_reason_and_usage(monkeypatch):
    chunks = [
        {
            "choices": [
                {"delta": {"content": '{"meta":{"name":"demo"},'}, "finish_reason": None}
            ]
        },
        {
            "choices": [
                {"delta": {"content": '"layers":[]}'}, "finish_reason": "stop"}
            ],
            "usage": {"completion_tokens": 12, "total_tokens": 34},
        },
    ]
    lines = [f"data: {json.dumps(chunk)}".encode() for chunk in chunks]
    lines.append(b"data: [DONE]")

    class FakeStreamResponse:
        status_code = 200
        headers = {"Content-Type": "text/event-stream"}

        def raise_for_status(self):
            return None

        def iter_lines(self, decode_unicode=False):
            return iter(lines)

        def close(self):
            return None

    class FakeSession:
        def post(self, *args, **kwargs):
            return FakeStreamResponse()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    client = LLMClient(AgentConfig(connect_timeout=1, read_timeout=1))
    client.last_call_meta = {}

    raw = client._post_stream_and_extract_text(
        "https://example.com/v1/chat/completions",
        {"Cookie": "COOKIE_SECRET"},
        {"messages": [{"content": "PROMPT_SECRET"}]},
        provider_name="test",
        model="model-test",
    )

    assert json.loads(raw) == {"meta": {"name": "demo"}, "layers": []}
    assert client.last_call_meta["done_received"] is True
    assert client.last_call_meta["finish_reason"] == "stop"
    assert client.last_call_meta["usage"] == {
        "completion_tokens": 12,
        "total_tokens": 34,
    }
    assert client.last_call_meta["undecodable_data_lines"] == 0


def test_json_structure_balance_ignores_delimiters_inside_strings():
    assert json_structure_balance('{"text":"[not structural]","x":[1]}') == {
        "brace_delta": 0,
        "bracket_delta": 0,
        "unterminated_string": 0,
    }


def test_count_layers_handles_deep_and_cyclic_diagnostic_input():
    root = {"id": "0", "children": []}
    cursor = root
    for idx in range(1, 1500):
        child = {"id": str(idx), "children": []}
        cursor["children"].append(child)
        cursor = child
    cursor["children"].append(root)

    assert count_layers([root]) == 1500


def test_log_event_adds_caller_trace_id_only_when_bound(caplog):
    from kiwibeat.observability import bind_caller_trace, current_caller_trace, log_event

    log = logging.getLogger("test.observability.caller_trace")
    caplog.set_level(logging.INFO, logger=log.name)

    log_event(log, "before", trace_id="run-a")
    with bind_caller_trace("caller-x"):
        assert current_caller_trace() == "caller-x"
        log_event(log, "inside", trace_id="run-a")
        with bind_caller_trace(""):
            log_event(log, "blank", trace_id="run-b")
    log_event(log, "after", trace_id="run-a")

    events = {e["event"]: e for e in (json.loads(r.getMessage()) for r in caplog.records)}
    assert "caller_trace_id" not in events["before"]
    assert events["inside"]["caller_trace_id"] == "caller-x" and events["inside"]["trace_id"] == "run-a"
    assert "caller_trace_id" not in events["blank"]
    assert "caller_trace_id" not in events["after"]
    assert current_caller_trace() == ""
