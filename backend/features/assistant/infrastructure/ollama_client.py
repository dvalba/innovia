"""Model-service client over the standard library (T-059, plan D2).

Speaks the Ollama native API (`/api/tags`, `/api/generate`) and, when the
base URL carries a trailing `/v1`, the OpenAI-compatible dialect
(`/v1/models`, `/v1/chat/completions`) used by vLLM servers and by Ollama's
own OpenAI endpoint.

Implements the interface consumed by the assistant use cases (mirrored by
`tests.conftest.OllamaMock` in tests):
  - `ping() -> bool`: availability probe with one transparent retry
    (RNF-3, case 3).
  - `generate(prompt) -> str`: one call to the model; on timeout, service
    error or empty/uninterpretable reply, one transparent retry and, if the
    second attempt also fails, `AssistantUnavailable` ("fallo de IA", spec
    case 14: no reply within the limit, service error, or an uninterpretable
    response).

No third-party dependencies (Constitution §6.1): only `urllib`.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from shared.exceptions.handlers import AssistantUnavailable


class _TransientOllamaError(Exception):
    """Internal: a single attempt failed in a retryable way."""


class OllamaClient:
    """Client for a local model service (plan D2).

    The service is addressed by its base URL: without a trailing `/v1` it is
    spoken with the Ollama native API; with it, with the OpenAI-compatible
    dialect (vLLM, or Ollama's own `/v1` endpoint).

    `timeout` is the per-attempt limit in seconds (default 60, RNF-3). Every
    public method performs exactly one attempt plus one transparent retry;
    the retry is never observed by the caller (case 3).
    """

    def __init__(self, base_url: str, model: str, timeout: float = 60.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self.model = model
        # A trailing `/v1` marks the OpenAI-compatible dialect; the native
        # Ollama API is addressed without it.
        self._openai_compat = self._base_url.endswith("/v1")

    def ping(self) -> bool:
        """Probes assistant availability (native `GET /api/tags` or, in the
        OpenAI dialect, `GET /models`).

        `True` only when the service answers *and* the configured model is
        present among the loaded tags; `False` after the retry fails or when
        the model is not loaded (a 27B cold load would exceed the per-attempt
        limit, so the assistant is surfaced as unavailable by default).
        """
        for _attempt in range(2):
            try:
                data = self._request("GET", self._models_path(), body=None)
                return self._model_loaded(data)
            except _TransientOllamaError:
                continue
        return False

    def _models_path(self) -> str:
        return "/models" if self._openai_compat else "/api/tags"

    def _model_loaded(self, tags_payload: dict) -> bool:
        """`True` when `self._model` matches one of the loaded model names.

        Matches the exact name or its base (the part before `:tag`) so a model
        configured with or without `:latest` is found either way.
        """
        wanted = self._model.split(":")[0]
        for name in self._loaded_names(tags_payload):
            if name == self._model or name.split(":")[0] == wanted:
                return True
        return False

    def _loaded_names(self, tags_payload: dict) -> list[str]:
        """The loaded model names, whatever the dialect's payload shape."""
        if self._openai_compat:
            entries, key = tags_payload.get("data") or [], "id"
        else:
            entries, key = tags_payload.get("models") or [], "name"
        names: list[str] = []
        for entry in entries:
            value = entry.get(key, "") if isinstance(entry, dict) else ""
            if isinstance(value, str) and value:
                names.append(value)
        return names

    def generate(self, prompt: str) -> str:
        """Generates a response; raises `AssistantUnavailable` after the retry.

        The reply is the `response` field of the `/api/generate` payload (or,
        in the OpenAI dialect, `choices[0].message.content` of
        `/v1/chat/completions`; thinking models put their reasoning in a
        separate field, so `content` keeps the JSON contract clean). An empty
        or missing field is treated as an uninterpretable reply (case 14) and
        also retried once.
        """
        last_error: Exception | None = None
        for _attempt in range(2):
            try:
                data = self._request(
                    "POST",
                    self._generate_path(),
                    body=self._generate_body(prompt),
                )
                text = self._reply_text(data)
                if isinstance(text, str) and text.strip():
                    return text
                last_error = _TransientOllamaError("respuesta vacía o no interpretable")
            except _TransientOllamaError as exc:
                last_error = exc
        raise AssistantUnavailable(
            code="ASSISTANT_UNAVAILABLE",
            message="El asistente de IA no está disponible o no respondió a tiempo.",
            details={"cause": str(last_error)},
        )

    def _generate_path(self) -> str:
        return "/chat/completions" if self._openai_compat else "/api/generate"

    def _generate_body(self, prompt: str) -> dict[str, Any]:
        if self._openai_compat:
            return {
                "model": self._model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                # The assistant always parses JSON from the reply, so thinking
                # models are asked to skip their reasoning preamble (vLLM
                # `chat_template_kwargs` driving the Qwen3 `enable_thinking`
                # template flag; ignored by servers/models that do not use it)
                # keeping the response deterministic JSON.
                "chat_template_kwargs": {"enable_thinking": False},
            }
        return {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            # The assistant always parses JSON from the reply, so thinking
            # models are asked to skip their reasoning preamble (Ollama
            # `think` flag; ignored by models that do not think) keeping the
            # response deterministic JSON.
            "think": False,
        }

    def _reply_text(self, data: dict) -> Any:
        """The assistant reply text from a model payload (either dialect)."""
        if not self._openai_compat:
            return data.get("response")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return None
        message = choices[0].get("message")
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
        request = urllib.request.Request(url, data=payload, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise _TransientOllamaError(f"error HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise _TransientOllamaError(f"error de red: {exc.reason}") from exc
        except (TimeoutError, OSError) as exc:
            raise _TransientOllamaError(f"sin respuesta dentro del límite: {exc}") from exc
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise _TransientOllamaError("respuesta del servicio no interpretable") from exc
        if not isinstance(parsed, dict):
            raise _TransientOllamaError("respuesta del servicio no interpretable")
        return parsed
