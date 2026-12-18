import json

import pytest

from kiwibeat.llm.parsing import (
    extract_json_text,
    find_model_text,
    is_environment_connection_error,
    parse_json_response,
)


def test_extract_fenced_json():
    raw = "```json\n{\"a\": 1}\n```"
    assert json.loads(extract_json_text(raw)) == {"a": 1}


def test_extract_unfenced_object():
    raw = "Some thoughts...\n{\"a\": 2}\nmore text"
    assert json.loads(extract_json_text(raw)) == {"a": 2}


def test_extract_unfenced_array():
    raw = "[1, 2, 3]"
    assert json.loads(extract_json_text(raw)) == [1, 2, 3]


def test_empty_raises():
    with pytest.raises(ValueError):
        extract_json_text("")


def test_parse_json_response_directly():
    assert parse_json_response('{"x": 5}') == {"x": 5}


def test_find_model_text_unwraps_gateway_response():
    """Simulate gateway envelope with nested choices/message/content."""
    api = {
        "choices": [
            {"message": {"content": '{"meta": {"name": "demo"}, "layers": []}'}}
        ]
    }
    extracted = find_model_text(json.dumps(api))
    assert json.loads(extracted) == {"meta": {"name": "demo"}, "layers": []}


def test_find_model_text_handles_thinking_wrapped():
    """When the gateway returns text with <think>...</think> + json fenced block."""
    text = "<think>plan…</think>\n```json\n{\"a\": 1}\n```"
    api = {"choices": [{"message": {"content": text}}]}
    extracted = find_model_text(json.dumps(api))
    # extracted is the inner string; extract_json_text then unwraps the fence
    assert json.loads(extract_json_text(extracted)) == {"a": 1}


def test_find_model_text_falls_back_to_raw_when_not_json():
    raw = "not json at all"
    assert find_model_text(raw) == raw


def test_find_model_text_ignores_metadata_id():
    api = {
        "id": "id",
        "object": "chat.completion",
        "model": "some-model",
        "choices": [
            {"message": {"role": "assistant", "content": "一颗星星轻轻闪烁后划过夜空"}}
        ],
    }
    assert find_model_text(json.dumps(api, ensure_ascii=False)) == "一颗星星轻轻闪烁后划过夜空"


def test_find_model_text_handles_content_parts():
    api = {
        "id": "id",
        "choices": [
            {
                "message": {
                    "content": [
                        {"type": "text", "text": "一枚金币从上方落下并弹跳两次"}
                    ]
                }
            }
        ],
    }
    assert find_model_text(json.dumps(api, ensure_ascii=False)) == "一枚金币从上方落下并弹跳两次"


def test_environment_error_detection_strings():
    class _E(Exception):
        pass
    assert is_environment_connection_error(_E("Network is unreachable"))
    assert is_environment_connection_error(_E("Failed to establish a new connection"))
    assert is_environment_connection_error(_E("Connection refused"))
    assert not is_environment_connection_error(_E("HTTP 500 internal error"))
