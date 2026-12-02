"""Native client for the LLM inference service (T-059, plan D2).

The application is not bound to a specific engine: it consumes any
**OpenAI-compatible** inference service — a local server (vLLM, Ollama,
llama.cpp) or an online provider — through the same two endpoints:
  - availability via ``GET /v1/models`` (the configured model must be listed),
  - generation via ``POST /v1/chat/completions`` (OpenAI chat shape), reading
    the answer from ``choices[0].message.content``.

Switching engine or model is a configuration change (the ``INNOV_ASSISTANT_*``
variables in `shared/config/settings.py`), never a code change: the base URL
and the model name are injected, and an optional `api_key` (online providers)
and an optional `extra_body` (engine-specific tuning, e.g. vLLM's
``chat_template_kwargs.enable_thinking``) are passed straight into the request.

Implements the `AssistantClient` contract (mirrored by
`tests.conftest.AssistantMock` in tests):
  - `ping() -> bool`: availability probe with one transparent retry
    (RNF-3, case 3).
  - `generate(prompt) -> str`: one call to `/v1/chat/completions`; on timeout,
    service error or empty/uninterpretable reply, one transparent retry and,
    if the second attempt also fails, `AssistantUnavailable` ("fallo de IA",
    spec case 14: no reply within the limit, service error, or an
    uninterpretable response).

No third-party dependencies (Constitution §6.1): only `urllib`.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from shared.exceptions.handlers import AssistantUnavailable


class _TransientError(Exception):
    """Internal: a single attempt failed in a retryable way."""


class HttpAssistantClient:
    """Client for an OpenAI-compatible inference service (local or online, plan D2).

    `timeout` is the per-attempt limit in seconds (default 60, RNF-3). Every
    public method performs exactly one attempt plus one transparent retry;
    the retry is never observed by the caller (case 3).

    `api_key`, when set, is sent as a `Bearer` token (online providers).
    `extra_body`, when set, is merged into the chat-completion request body
    (engine-specific parameters — the client itself stays engine-agnostic).
    """

    def __init__(self, base_url: str, model: str, timeout: float = 60.0,
                 api_key: str | None = None, extra_body: dict | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._api_key = api_key
        self._extra_body = dict(extra_body) if extra_body else {}
        self.model = model

    def ping(self) -> bool:
        """Probes assistant availability (`GET /v1/models`).

        `True` only when the service answers *and* the configured model is
        listed among the served models; `False` after the retry fails or when
        the model is not loaded (a large model's cold load would exceed the
        per-attempt limit, so the assistant is surfaced as unavailable by default).
        """
        for _attempt in range(2):
            try:
                data = self._request("GET", "/v1/models", body=None)
                return self._model_loaded(data)
            except _TransientError:
                continue
        return False

    def _model_loaded(self, models_payload: dict) -> bool:
        """`True` when `self._model` matches one of the served model names.

        Tolerates both the OpenAI/vLLM list shape (`data[].id`) and the Ollama
        shape (`models[].name`), and matches the exact name or its base (the
        part before `:tag`) so a model configured with or without a tag is found
        either way.
        """
        wanted = self._model.split(":")[0]
        entries: list = []
        for key in ("data", "models"):
            value = models_payload.get(key)
            if isinstance(value, list):
                entries = value
                break
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = entry.get("id") or entry.get("name") or ""
            if name == self._model or name.split(":")[0] == wanted:
                return True
        return False

    def generate(self, prompt: str) -> str:
        """Generates a response; raises `AssistantUnavailable` after the retry.

        Sends an OpenAI-compatible chat completion and reads the answer from
        `choices[0].message.content`. An empty or missing field is treated as an
        uninterpretable reply (case 14) and also retried once.
        """
        last_error: Exception | None = None
        for _attempt in range(2):
            try:
                body: dict[str, Any] = {
                    "model": self._model,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                }
                # Engine-specific tuning (e.g. vLLM's
                # `chat_template_kwargs.enable_thinking`) is deployment
                # configuration, not client behavior: it is supplied through
                # the composed `extra_body` and sent only when configured.
                body.update(self._extra_body)
                data = self._request("POST", "/v1/chat/completions", body=body)
                text = self._extract_content(data)
                if isinstance(text, str) and text.strip():
                    return text
                last_error = _TransientError("respuesta vacía o no interpretable")
            except _TransientError as exc:
                last_error = exc
        raise AssistantUnavailable(
            code="ASSISTANT_UNAVAILABLE",
            message="El asistente de IA no está disponible o no respondió a tiempo.",
            details={"cause": str(last_error)},
        )

    @staticmethod
    def _extract_content(completion: dict) -> str | None:
        """Reads the answer from an OpenAI chat-completion payload.

        Returns `choices[0].message.content` when present, else `None`. A
        thinking model may return an empty `content` alongside its reasoning,
        which the caller treats as an uninterpretable reply.
        """
        choices = completion.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        first = choices[0]
        message = first.get("message") if isinstance(first, dict) else None
        if not isinstance(message, dict):
            return None
        return message.get("content")

    def _request(self, method: str, path: str, body: dict[str, Any] | None) -> dict:
        url = self._base_url + path
        payload: bytes | None = None
        headers: dict[str, str] = {}
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        request = urllib.request.Request(url, data=payload, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise _TransientError(f"error HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise _TransientError(f"error de red: {exc.reason}") from exc
        except (TimeoutError, OSError) as exc:
            raise _TransientError(f"sin respuesta dentro del límite: {exc}") from exc
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise _TransientError("respuesta del servicio no interpretable") from exc
        if not isinstance(parsed, dict):
            raise _TransientError("respuesta del servicio no interpretable")
        return parsed
