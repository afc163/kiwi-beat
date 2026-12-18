"""kiwibeat unit tests: no network, no model settings from the environment, an
in-memory image store."""

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test that reaches for a real host fails at once instead of sending a
    request (a stub that no longer covers the transport shows up here).
    Loopback and Unix sockets stay usable."""
    import socket

    real_connect = socket.socket.connect

    def connect(self, address):
        host = address[0] if isinstance(address, tuple) else None
        if host is not None and host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"kiwibeat tests must not open network connections (to {host!r})")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.fixture(autouse=True)
def no_model_env(monkeypatch):
    """Tests never see the developer's model endpoint or other KIWIBEAT_* settings."""
    import os

    for name in list(os.environ):
        if name.startswith("KIWIBEAT_") or name in ("OPENAI_BASE_URL", "OPENAI_API_KEY"):
            monkeypatch.delenv(name, raising=False)


def stub_config(**fields):
    """AgentConfig for tests that inject a stub model client: one ready
    provider ``test`` serving ``model-a`` (the animator model)."""
    from kiwibeat.config import AgentConfig, LLMProviderConfig

    fields.setdefault("llm_providers", [
        LLMProviderConfig(name="test", url="http://stub", models=["model-a"], tokens=["test-key"]),
    ])
    fields.setdefault("default_animator_model", "model-a")
    return AgentConfig(**fields)


@pytest.fixture(autouse=True)
def uploaded_images(monkeypatch):
    uploads = []

    def upload(data, filename, kind="image"):
        url = f"https://assets.example.test/{len(uploads)}/{filename}"
        uploads.append((data, filename, url))
        return url

    monkeypatch.setattr("kiwibeat.core.image_resources.DEFAULT_UPLOADER", upload)
    return uploads


@pytest.fixture
def client_clock(monkeypatch):
    """Fake ``time.monotonic`` for kiwibeat.llm.client only.

    Returns ``(deadline, expire)``: ``deadline`` is 60 s ahead of the fake
    clock, ``expire()`` moves the clock an hour past it. ``time.sleep`` keeps
    whatever is installed when the fixture runs (e.g. a recording stub).
    """
    from types import SimpleNamespace
    import kiwibeat.llm.client as module

    clock = [1000.0]
    real = module.time
    monkeypatch.setattr(module, "time", SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda seconds: real.sleep(seconds),
    ))

    def expire():
        clock[0] += 3600.0

    return clock[0] + 60.0, expire


@pytest.fixture
def deadline_passes_after_first_post(monkeypatch, client_clock):
    """A deadline still ahead for the first HTTP request and passed as soon as
    ``post`` returns (before any stream body is read). Call ``wrap_sessions()``
    after the test has installed its fake ``_http_session``."""
    import kiwibeat.llm.client as module

    deadline, expire = client_clock

    def wrap_sessions():
        make = module._http_session

        class Expiring:
            def post(self, *args, **kwargs):
                try:
                    return make().post(*args, **kwargs)
                finally:
                    expire()

        monkeypatch.setattr(module, "_http_session", Expiring)

    return deadline, wrap_sessions, expire
