"""LLM client tests over a simulated HTTP server (T-059, plan §6.3).

The client targets a vLLM (OpenAI-compatible) inference service. Covers: ping
OK; timeout with exactly one transparent retry; service error leading to
contingency; and the uninterpretable-reply case (case 14).
"""

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from features.assistant.infrastructure.http_assistant_client import HttpAssistantClient
from shared.exceptions.handlers import AssistantUnavailable


class _Handler(BaseHTTPRequestHandler):
    behavior: Callable[[str, bytes | None], tuple[int, dict | None]] = staticmethod(
        lambda path, body: (200, {"ok": True})
    )
    last_auth: str | None = None

    def _respond(self, code: int, payload: dict | None) -> None:
        raw = b"" if payload is None else json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        code, payload = type(self).behavior(self.path, None)
        self._respond(code, payload)

    def do_POST(self) -> None:  # noqa: N802 (http.server API)
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else None
        type(self).last_auth = self.headers.get("Authorization")
        code, payload = type(self).behavior(self.path, body)
        self._respond(code, payload)

    def log_message(self, *args: Any) -> None:
        return


@pytest.fixture()
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_address[1]
    yield f"http://127.0.0.1:{port}"
    httpd.shutdown()
    httpd.server_close()


def test_ping_ok_when_the_configured_model_is_loaded(server: str) -> None:
    _Handler.behavior = staticmethod(
        lambda path, body: (200, {"data": [{"id": "test-model:latest"}]})
    )
    client = HttpAssistantClient(server, "test-model", timeout=2)
    assert client.ping() is True


def test_ping_ok_matches_the_model_base_ignoring_the_tag(server: str) -> None:
    # A model configured without `:latest` still matches the tagged name.
    _Handler.behavior = staticmethod(
        lambda path, body: (200, {"data": [{"id": "test-model:latest"}]})
    )
    client = HttpAssistantClient(server, "test-model:latest", timeout=2)
    assert client.ping() is True


def test_ping_false_when_the_model_is_not_loaded(server: str) -> None:
    # The service answers but the assistant model is absent: unavailable.
    _Handler.behavior = staticmethod(
        lambda path, body: (200, {"data": [{"id": "another-model"}]})
    )
    client = HttpAssistantClient(server, "test-model", timeout=2)
    assert client.ping() is False


def test_generate_returns_content_field(server: str) -> None:
    def behavior(path: str, body: bytes | None):
        if path != "/v1/chat/completions":
            return 200, {"data": []}
        payload = json.loads(body)
        assert payload["model"] == "test-model"
        assert payload["messages"] == [{"role": "user", "content": "hola"}]
        return 200, {"choices": [{"message": {"role": "assistant", "content": "Hola, título propuesto"}}]}

    _Handler.behavior = staticmethod(behavior)
    client = HttpAssistantClient(server, "test-model", timeout=2)
    assert client.generate("hola") == "Hola, título propuesto"


def test_generate_is_engine_agnostic_by_default(server: str) -> None:
    """Without `extra_body` the request body is the plain OpenAI chat shape —
    no engine-specific fields — so the same client works against any
    OpenAI-compatible endpoint (local or online)."""

    captured: dict = {}

    def behavior(path: str, body: bytes | None):
        if path != "/v1/chat/completions":
            return 200, {"data": []}
        captured.update(json.loads(body))
        return 200, {"choices": [{"message": {"content": '{"title": "T"}'}}]}

    _Handler.behavior = staticmethod(behavior)
    client = HttpAssistantClient(server, "test-model", timeout=2)
    client.generate("hola")
    assert "chat_template_kwargs" not in captured
    assert captured["model"] == "test-model"
    assert captured["stream"] is False
    assert captured["messages"] == [{"role": "user", "content": "hola"}]


def test_generate_sends_configured_extra_body(server: str) -> None:
    """Engine-specific tuning is deployment configuration, not client behavior:
    when composed with `extra_body` (e.g. vLLM's
    `chat_template_kwargs.enable_thinking: false`, needed so thinking models
    return clean JSON — G15 real-model smoke) the client merges it into the
    chat-completion body."""

    captured: dict = {}

    def behavior(path: str, body: bytes | None):
        if path != "/v1/chat/completions":
            return 200, {"data": []}
        captured.update(json.loads(body))
        return 200, {"choices": [{"message": {"content": '{"title": "T"}'}}]}

    _Handler.behavior = staticmethod(behavior)
    client = HttpAssistantClient(
        server, "test-model", timeout=2,
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    client.generate("hola")
    assert captured["chat_template_kwargs"] == {"enable_thinking": False}
    assert captured["stream"] is False
    assert captured["messages"] == [{"role": "user", "content": "hola"}]


def test_generate_sends_the_bearer_token_when_configured(server: str) -> None:
    """An `api_key` (online providers) is sent as a `Bearer` header."""

    def behavior(path: str, body: bytes | None):
        if path != "/v1/chat/completions":
            return 200, {"data": []}
        return 200, {"choices": [{"message": {"content": "ok"}}]}

    _Handler.behavior = staticmethod(behavior)
    _Handler.last_auth = None
    client = HttpAssistantClient(server, "test-model", timeout=2, api_key="sk-test")
    client.generate("hola")
    assert _Handler.last_auth == "Bearer sk-test"


def test_generate_sends_no_auth_header_when_unconfigured(server: str) -> None:
    """Local services need no credentials: without `api_key` no Authorization
    header is sent."""

    def behavior(path: str, body: bytes | None):
        if path != "/v1/chat/completions":
            return 200, {"data": []}
        return 200, {"choices": [{"message": {"content": "ok"}}]}

    _Handler.behavior = staticmethod(behavior)
    _Handler.last_auth = "stale"
    client = HttpAssistantClient(server, "test-model", timeout=2)
    client.generate("hola")
    assert _Handler.last_auth is None


def test_ping_down_returns_false_after_single_retry(server: str) -> None:
    calls = {"n": 0}

    def behavior(_path: str, body: bytes | None):
        calls["n"] += 1
        return 500, None

    _Handler.behavior = staticmethod(behavior)
    client = HttpAssistantClient(server, "test-model", timeout=2)
    assert client.ping() is False
    assert calls["n"] == 2  # one attempt plus exactly one retry


def test_timeout_retries_once_then_raises_contingency(server: str) -> None:
    calls = {"n": 0}

    def behavior(path: str, _body: bytes | None):
        if path == "/v1/chat/completions":
            calls["n"] += 1
            import time

            time.sleep(1.5)
            return 200, {"choices": [{"message": {"content": "tarde de más"}}]}
        return 200, {"data": []}

    _Handler.behavior = staticmethod(behavior)
    client = HttpAssistantClient(server, "test-model", timeout=0.3)
    with pytest.raises(AssistantUnavailable) as excinfo:
        client.generate("hola")
    assert excinfo.value.code == "ASSISTANT_UNAVAILABLE"
    assert calls["n"] == 2  # the single transparent retry is exhausted before failing


def test_service_error_leads_to_contingency(server: str) -> None:
    calls = {"n": 0}

    def behavior(_path: str, _body: bytes | None):
        calls["n"] += 1
        return 502, None

    _Handler.behavior = staticmethod(behavior)
    client = HttpAssistantClient(server, "test-model", timeout=2)
    with pytest.raises(AssistantUnavailable) as excinfo:
        client.generate("hola")
    assert excinfo.value.code == "ASSISTANT_UNAVAILABLE"
    assert calls["n"] == 2


def test_uninterpretable_reply_is_a_failure(server: str) -> None:
    def behavior(_path: str, _body: bytes | None):
        return 200, {"choices": [{"message": {"content": ""}}]}

    _Handler.behavior = staticmethod(behavior)
    client = HttpAssistantClient(server, "test-model", timeout=2)
    with pytest.raises(AssistantUnavailable):
        client.generate("hola")


def test_unreachable_service_is_contingency() -> None:
    # Nothing listens on this port: the connection fails immediately.
    client = HttpAssistantClient("http://127.0.0.1:1", "test-model", timeout=0.5)
    assert client.ping() is False
    with pytest.raises(AssistantUnavailable):
        client.generate("hola")
