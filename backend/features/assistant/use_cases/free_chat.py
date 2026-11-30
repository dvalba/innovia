"""Free conversation with the assistant (RF-30, RF-22; v2.6, D16).

`free_chat` is the single IA call behind `POST /assistant/chat`: the user
chats with the assistant OUTSIDE the capture flow (idea suggestions, help to
develop them, questions about how to use the platform). The conversation
(`messages`) travels in the request, is validated by pure rules and grounds
the prompt together with the company-context document (RF-22, case 24). The
reply is a natural-language Spanish text.

NOTHING is persisted (D16): no capture conversation, no idea, no draft — the
conversation lives only in the client's view and the use case takes no store.
When the assistant is down (no client, `ping()` false or
`AssistantUnavailable` in `generate`) it raises `AssistantUnavailable`
(503, RNF-1, case 32) so the client can keep the conversation and retry.
"""

from typing import Any

from features.assistant.domain.prompts import free_chat_prompt
from shared.contracts.assistant_client import AssistantClient
from shared.exceptions.handlers import AssistantUnavailable, ValidationFailed

# Conversation limits (task T-091): the conversation is short-lived and
# client-owned; the limits only protect the prompt from oversized input.
MAX_MESSAGES = 40
MAX_TEXT_LEN = 2000
_AUTHORS = ("usuario", "asistente")

_UNAVAILABLE_CODE = "ASSISTANT_UNAVAILABLE"
_UNAVAILABLE_MESSAGE = (
    "El asistente de IA no está disponible ahora mismo. No has perdido la "
    "conversación: puedes reintentar en un momento."
)


def _validate_messages(messages: Any) -> list[dict[str, str]]:
    """Pure validation of the conversation (422 with `details.problems`).

    Returns the sanitised turns (whitespace-collapsed, non-blank) in order;
    raises `ValidationFailed` when any rule fails, accumulating every problem
    so the client can fix them all at once.
    """
    problems: list[str] = []
    clean: list[dict[str, str]] = []
    if not isinstance(messages, list) or not messages:
        problems.append("messages debe ser una lista no vacía.")
    else:
        if len(messages) > MAX_MESSAGES:
            problems.append(
                f"La conversación admite como máximo {MAX_MESSAGES} mensajes."
            )
        for index, message in enumerate(messages, start=1):
            if not isinstance(message, dict):
                problems.append(
                    f"El mensaje {index} debe ser un objeto con author y text."
                )
                continue
            author = str(message.get("author") or "").strip()
            text = " ".join(str(message.get("text") or "").split())
            if author not in _AUTHORS:
                problems.append(
                    f"El mensaje {index} tiene un author inválido "
                    "(esperado: usuario o asistente)."
                )
            if not text:
                problems.append(f"El mensaje {index} tiene un text vacío.")
            elif len(text) > MAX_TEXT_LEN:
                problems.append(
                    f"El text del mensaje {index} supera los {MAX_TEXT_LEN} caracteres."
                )
            if author in _AUTHORS and text and len(text) <= MAX_TEXT_LEN:
                clean.append({"author": author, "text": text})
    if problems:
        raise ValidationFailed(
            "INVALID_CHAT", "La conversación no es válida.", {"problems": problems}
        )
    return clean


def free_chat(
    assistant: AssistantClient | None, *, messages: Any, company_context: dict | None
) -> dict:
    """Answers the free conversation and returns `{"reply": <text>}`.

    Raises `ValidationFailed` (422) for a malformed conversation and
    `AssistantUnavailable` (503, Spanish message) when the assistant cannot be
    reached or returns nothing (RNF-1, case 32). Never touches any store (D16).
    """
    clean = _validate_messages(messages)
    if assistant is None:
        raise AssistantUnavailable(_UNAVAILABLE_CODE, _UNAVAILABLE_MESSAGE)
    if not assistant.ping():
        raise AssistantUnavailable(_UNAVAILABLE_CODE, _UNAVAILABLE_MESSAGE)
    reply = assistant.generate(
        free_chat_prompt(messages=clean, company_context=company_context)
    )
    reply = " ".join(str(reply).split()).strip()
    if not reply:
        raise AssistantUnavailable(_UNAVAILABLE_CODE, _UNAVAILABLE_MESSAGE)
    return {"reply": reply}
