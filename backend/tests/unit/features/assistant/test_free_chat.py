"""Free-chat use case tests (T-091, RF-30, RF-22; v2.6, D16).

Covers: the pure validation of the conversation (422 `details.problems`:
empty list, more than 40 messages, invalid `author`, blank/oversized `text`),
the 503 when the assistant is down (no client, `ping()` false, failure in
`generate`, RNF-1, case 32), the prompt grounded on the company context and
the conversation (RF-22) — with the no-context notice and the no-invention
instruction when the context is empty (case 24 / case 33) — and the
no-persistence rule (D16): the use case takes no store, so nothing can be
written.
"""

import pytest

from features.assistant.domain.prompts import NO_CONTEXT_NOTICE, free_chat_prompt
from features.assistant.use_cases.free_chat import MAX_MESSAGES, free_chat
from shared.exceptions.handlers import AssistantUnavailable, ValidationFailed

REPLY = "Puedes explorar una idea de teletrabajo con jornada flexible."

CONTEXT = {
    "profile": {
        "name": "Acme Logística",
        "sector": "Logística",
        "description": "Transporte de mercancías.",
        "mission": "Optimizar la cadena de suministro.",
        "strategicObjectives": ["Digitalizar operaciones"],
    },
    "guideText": "Prioriza la eficiencia operativa.",
    "updatedAt": "2026-01-01T00:00:00",
}


class FakeAssistant:
    def __init__(self, available: bool = True, reply: str = REPLY):
        self.available = available
        self.reply = reply
        self.prompts: list[str] = []

    def ping(self) -> bool:
        return self.available

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.available:
            raise AssistantUnavailable(
                "ASSISTANT_UNAVAILABLE", "El asistente de IA no está disponible."
            )
        return self.reply


def _messages(n: int = 2) -> list[dict]:
    turns = [
        {"author": "asistente", "text": "¿En qué puedo ayudarte?"},
        {"author": "usuario", "text": "Sugiere una idea de innovación."},
    ]
    if n <= len(turns):
        return turns[:n]
    extra = [{"author": "usuario", "text": f"Pregunta extra {i}"} for i in range(n - 2)]
    return turns + extra


# -- the happy path ------------------------------------------------------------


def test_valid_conversation_returns_the_natural_reply() -> None:
    assistant = FakeAssistant()
    result = free_chat(assistant, messages=_messages(), company_context=CONTEXT)

    assert result == {"reply": REPLY}
    prompt = assistant.prompts[0]
    # RF-22: the company context is injected in the prompt.
    assert "Acme Logística" in prompt
    assert "Prioriza la eficiencia operativa." in prompt
    # The conversation so far travels in the prompt, first to last.
    assert "¿En qué puedo ayudarte?" in prompt
    assert "Sugiere una idea de innovación." in prompt
    assert prompt.index("¿En qué puedo ayudarte?") < prompt.index(
        "Sugiere una idea de innovación."
    )
    # RF-30: a natural-language reply (no JSON contract in the prompt).
    assert "JSON" not in prompt


def test_blank_reply_degrades_to_503() -> None:
    assistant = FakeAssistant(reply="   ")

    with pytest.raises(AssistantUnavailable):
        free_chat(assistant, messages=_messages(1), company_context=None)


# -- validation: 422 with details.problems -------------------------------------


def test_empty_messages_is_422() -> None:
    with pytest.raises(ValidationFailed) as excinfo:
        free_chat(FakeAssistant(), messages=[], company_context=None)
    assert excinfo.value.code == "INVALID_CHAT"
    assert excinfo.value.details["problems"] == ["messages debe ser una lista no vacía."]


def test_non_list_messages_is_422() -> None:
    with pytest.raises(ValidationFailed) as excinfo:
        free_chat(FakeAssistant(), messages="hola", company_context=None)
    assert excinfo.value.details["problems"] == ["messages debe ser una lista no vacía."]


def test_more_than_40_messages_is_422() -> None:
    with pytest.raises(ValidationFailed) as excinfo:
        free_chat(FakeAssistant(), messages=_messages(MAX_MESSAGES + 1), company_context=None)
    assert any("40" in problem for problem in excinfo.value.details["problems"])


def test_invalid_author_is_422() -> None:
    messages = [{"author": "admin", "text": "Hola"}]
    with pytest.raises(ValidationFailed) as excinfo:
        free_chat(FakeAssistant(), messages=messages, company_context=None)
    assert any("author inválido" in problem for problem in excinfo.value.details["problems"])


def test_blank_text_is_422() -> None:
    messages = [{"author": "usuario", "text": "   "}]
    with pytest.raises(ValidationFailed) as excinfo:
        free_chat(FakeAssistant(), messages=messages, company_context=None)
    assert any("text vacío" in problem for problem in excinfo.value.details["problems"])


def test_text_over_2000_characters_is_422() -> None:
    messages = [{"author": "usuario", "text": "a" * 2001}]
    with pytest.raises(ValidationFailed) as excinfo:
        free_chat(FakeAssistant(), messages=messages, company_context=None)
    assert any("supera los 2000 caracteres" in problem for problem in excinfo.value.details["problems"])


def test_every_problem_is_reported_together() -> None:
    messages = [
        {"author": "nadie", "text": ""},
        "no soy un objeto",
        {"author": "usuario", "text": "a" * 2001},
    ]
    with pytest.raises(ValidationFailed) as excinfo:
        free_chat(FakeAssistant(), messages=messages, company_context=None)
    assert len(excinfo.value.details["problems"]) == 4


# -- assistant down: 503 (RNF-1, case 32) ---------------------------------------


def test_no_client_is_503() -> None:
    with pytest.raises(AssistantUnavailable) as excinfo:
        free_chat(None, messages=_messages(), company_context=None)
    assert excinfo.value.code == "ASSISTANT_UNAVAILABLE"
    assert "reintentar" in excinfo.value.message


def test_ping_false_is_503() -> None:
    assistant = FakeAssistant(available=False)
    with pytest.raises(AssistantUnavailable):
        free_chat(assistant, messages=_messages(), company_context=None)
    assert assistant.prompts == [], "no prompt is sent when the ping fails"


def test_generate_failure_is_503() -> None:
    assistant = FakeAssistant()

    def _down(prompt: str) -> str:
        raise AssistantUnavailable(
            "ASSISTANT_UNAVAILABLE", "El asistente de IA no está disponible."
        )

    assistant.generate = _down  # type: ignore[method-assign]
    with pytest.raises(AssistantUnavailable):
        free_chat(assistant, messages=_messages(), company_context=None)


# -- the prompt: context and no-context (RF-22, cases 24/33) ---------------------


def test_empty_context_injects_the_notice_and_forbids_inventing() -> None:
    prompt = free_chat_prompt(messages=_messages(), company_context=None)
    assert NO_CONTEXT_NOTICE in prompt
    assert "NO inventes datos de la empresa" in prompt


def test_empty_profile_and_guide_is_the_no_context_case() -> None:
    prompt = free_chat_prompt(
        messages=_messages(),
        company_context={"profile": {}, "guideText": "", "updatedAt": ""},
    )
    assert NO_CONTEXT_NOTICE in prompt


def test_the_prompt_is_a_natural_language_conversation() -> None:
    prompt = free_chat_prompt(messages=_messages(), company_context=CONTEXT)
    assert "conversación libre" in prompt
    assert "usuario" in prompt and "asistente" in prompt
