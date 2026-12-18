"""Bounded parallel layer enrichment and per-thread LLM call metadata."""

import json
import logging
import random
import threading
import time

import pytest

from kiwibeat.config import AgentConfig, LLMProviderConfig, load_config
from kiwibeat.llm.client import LLMClient
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.core.types import AgentInput

LOGGER = "kiwibeat.pipelines.with_layer_urls"


def _urls(n):
    return [f"https://example.invalid/layer{i}.png" for i in range(n)]


def _config(workers):
    return AgentConfig(
        llm_providers=[LLMProviderConfig(name="test", url="http://unused", models=["test"], tokens=["unused"])],
        default_general_model="test", default_animator_model="test",
        layer_enrich_workers=workers,
    )


def _client(cfg, monkeypatch, *, sleep, finish_reason_for):
    """Real LLMClient whose transport sleeps and stamps per-URL metadata."""
    llm = LLMClient(cfg)
    threads = []

    def raw(provider, model, system, user, *, max_tokens, image_urls, **_kw):
        url = image_urls[0]
        threads.append(threading.current_thread().name)
        time.sleep(sleep())
        llm.last_call_meta["finish_reason"] = finish_reason_for(url)
        llm.last_call_meta["url_marker"] = url
        return f"摘要 {url.rsplit('/', 1)[-1]}；无文字"

    monkeypatch.setattr(llm, "_generate_raw_text", raw)
    return llm, threads


def _events(caplog):
    out = []
    for record in caplog.records:
        msg = record.getMessage()
        if msg.startswith("{") and '"layer_enrichment_completed"' in msg:
            out.append(json.loads(msg))
    return out


def _run(cfg, llm, urls):
    logs = []
    pipeline = WithLayerUrlsPipeline()
    deps = PipelineDeps(llm=llm, prompts=None, config=cfg, run_id="trace-par")
    metas = pipeline._enrich_layer_metas(AgentInput(text="x", layer_urls=urls), deps, logs)
    return metas, logs


@pytest.fixture(autouse=True)
def _fake_size(monkeypatch):
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._read_image_size", lambda url, **_kw: (100, 50))


def test_parallel_enrichment_is_faster_than_sequential(monkeypatch):
    cfg = _config(4)
    llm, threads = _client(cfg, monkeypatch, sleep=lambda: 0.2, finish_reason_for=lambda u: "stop")
    started = time.monotonic()
    metas, _ = _run(cfg, llm, _urls(6))
    elapsed = time.monotonic() - started
    assert elapsed < 0.2 * 6 * 0.75  # 2 waves of 0.2 s, far below 1.2 s serial
    assert all(m.extra["summary"].startswith("摘要 layer") for m in metas)
    assert len(set(threads)) > 1


def test_order_and_per_layer_llm_metadata_survive_random_scheduling(monkeypatch, caplog):
    rng = random.Random(7)
    cfg = _config(4)
    urls = _urls(8)
    reasons = {url: ("length" if i % 3 == 0 else "stop") for i, url in enumerate(urls)}
    llm, _ = _client(cfg, monkeypatch, sleep=lambda: rng.uniform(0.0, 0.05),
                     finish_reason_for=reasons.__getitem__)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        metas, logs = _run(cfg, llm, urls)

    events = _events(caplog)
    assert [e["layer_index"] for e in events] == list(range(len(urls)))
    for i, (event, meta) in enumerate(zip(events, metas)):
        assert event["layer_url"] == urls[i]
        assert event["llm"]["url_marker"] == urls[i]
        assert event["llm"]["finish_reason"] == reasons[urls[i]]
        assert event["summary_truncated"] is (reasons[urls[i]] == "length")
        assert meta.extra["summary"] == f"摘要 layer{i}.png；无文字"
        assert list(meta.extra)[:2] == ["idx", "image_width"]
    assert logs == []


def test_workers_one_matches_parallel_and_stays_on_caller_thread(monkeypatch, caplog):
    urls = _urls(5)
    reasons = {url: ("length" if i == 2 else "stop") for i, url in enumerate(urls)}
    results = {}
    for workers in (1, 4):
        cfg = _config(workers)
        llm, threads = _client(cfg, monkeypatch, sleep=lambda: 0.0, finish_reason_for=reasons.__getitem__)
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=LOGGER):
            metas, logs = _run(cfg, llm, urls)
        results[workers] = ([m.extra for m in metas], logs, _events(caplog))
        if workers == 1:
            assert set(threads) == {threading.current_thread().name}
    assert results[1] == results[4]


def test_worker_exception_only_affects_its_layer(monkeypatch, caplog):
    cfg = _config(4)
    urls = _urls(6)
    bad_size, bad_summary = urls[1], urls[4]

    def size(url, **_kw):
        if url == bad_size:
            raise OSError("boom size")
        return (100, 50)

    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._read_image_size", size)
    llm, _ = _client(cfg, monkeypatch, sleep=lambda: 0.01, finish_reason_for=lambda u: "stop")
    original = llm._generate_raw_text

    def raw(provider, model, system, user, *, max_tokens, image_urls, **kw):
        if image_urls[0] == bad_summary:
            raise RuntimeError("boom summary")
        return original(provider, model, system, user, max_tokens=max_tokens, image_urls=image_urls, **kw)

    monkeypatch.setattr(llm, "_generate_raw_text", raw)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        metas, logs = _run(cfg, llm, urls)

    assert logs == [
        "  layer[1] size read failed: OSError: boom size",
        "  layer[4] summary failed: RuntimeError: boom summary",
    ]
    assert "image_width" not in metas[1].extra and metas[1].extra["summary"]
    assert "summary" not in metas[4].extra and metas[4].extra["image_width"] == 100
    for i in (0, 2, 3, 5):
        assert metas[i].extra["summary"] == f"摘要 layer{i}.png；无文字"
    assert [e["layer_index"] for e in _events(caplog)] == list(range(6))


def test_last_call_meta_is_per_thread():
    client = LLMClient(AgentConfig())
    client.last_call_meta = {"finish_reason": "main"}
    seen = {}

    def worker(name):
        assert client.last_call_meta == {}
        client.last_call_meta = {"finish_reason": name}
        client.last_call_meta["extra"] = name
        time.sleep(0.01)
        seen[name] = dict(client.last_call_meta)

    threads = [threading.Thread(target=worker, args=(f"t{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == {f"t{i}": {"finish_reason": f"t{i}", "extra": f"t{i}"} for i in range(4)}
    assert client.last_call_meta == {"finish_reason": "main"}


def test_layer_enrich_workers_env_and_override(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LAYER_ENRICH_WORKERS", "2")
    assert load_config().layer_enrich_workers == 2
    monkeypatch.setenv("KIWIBEAT_LAYER_ENRICH_WORKERS", "junk")
    assert load_config().layer_enrich_workers == 4
    monkeypatch.setenv("KIWIBEAT_LAYER_ENRICH_WORKERS", "0")
    assert load_config().layer_enrich_workers == 1
    assert load_config({"layer_enrich_workers": 3}).layer_enrich_workers == 3
