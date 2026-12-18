"""``kiwibeat enrich``: the vision summaries of ``generate`` added to a
prepared context; the rebuilt user message is the one ``generate`` sends.

The model is a stub; all inputs are built here.
"""
from __future__ import annotations

import hashlib
import json

from kiwibeat import cli
from kiwibeat.commands.enrich import enrich
from kiwibeat.config import load_config

from .test_cmd_prepare import ScriptedModel, generate, layers_answer, layers_request, prepare, text_request


class SummaryModel(ScriptedModel):
    """Vision summaries that depend only on the image sent (the contrast
    preview or the URL), so ``generate`` and ``enrich`` get the same ones."""

    last_call_meta = {"finish_reason": "stop"}

    def __init__(self, *answers):
        super().__init__(*answers)
        self.images = []

    def generate_text(self, system_prompt, user_prompt, **kwargs):
        image = kwargs["image_url"]
        self.images.append(image)
        return f"图层 {hashlib.sha256(image.encode()).hexdigest()[:8]}；无文字"


def test_enrich_adds_the_summaries_generate_uses(tmp_path, capsys):
    request = layers_request(tmp_path)
    out = tmp_path / "ctx"
    assert prepare(capsys, request, out)[0] == 0
    before = (out / "user_message.md").read_text(encoding="utf-8")
    model = SummaryModel()
    result = enrich(out, llm=model, config=load_config())
    assert result == {"ok": True, "context": str(out.resolve() / "context.json"), "pipeline": "with_layer_urls",
                      "summaries": 3, "failed": []}
    context = json.loads((out / "context.json").read_text(encoding="utf-8"))
    assert context["enriched"] is True
    assert all(row["summary"].startswith("图层 ") for row in context["layers"])
    assert all(row["meta"]["extra"]["summary"] == row["summary"] for row in context["layers"])
    # Transparent images were sent as their contrast preview, the opaque one as its URL.
    assert model.images[0] == context["layers"][0]["slot_url"]
    assert all(image.startswith("data:image/png;base64,") for image in model.images[1:])
    message = (out / "user_message.md").read_text(encoding="utf-8")
    assert message != before and "summary='图层 " in message

    generating = SummaryModel(layers_answer(context["request"]["layer_urls"]))
    generate(request, tmp_path, generating)
    assert message == generating.calls[0]["user"]
    assert (out / "system_prompt.md").read_text(encoding="utf-8") == generating.calls[0]["system"]

    # check still accepts answers against the enriched context.
    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps(layers_answer(context["request"]["layer_urls"])), encoding="utf-8")
    code = cli.main(["check", "--context", str(out), "--input", str(raw), "--output", str(tmp_path / "f.json"),
                     "--no-bridge"])
    assert code == 0, capsys.readouterr().out


def test_enrich_without_layers_changes_nothing_and_needs_a_model_otherwise(tmp_path, capsys):
    out = tmp_path / "t"
    assert prepare(capsys, text_request(tmp_path), out)[0] == 0
    assert enrich(out, llm=SummaryModel())["summaries"] == 0

    out = tmp_path / "l"
    assert prepare(capsys, layers_request(tmp_path), out)[0] == 0
    code = cli.main(["enrich", "--context", str(out)])
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and result["error_code"] == "MODEL_NOT_CONFIGURED"
    assert json.loads((out / "context.json").read_text(encoding="utf-8"))["enriched"] is False
