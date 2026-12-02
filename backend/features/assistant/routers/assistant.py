"""Assistant router (T-062, RF-11, plan §3.1; v2.6 RF-30).

Endpoints:
  POST  /assistant/check  -> 200 the verification summary (the assistant
                              availability is checked and the queue is
                              processed on demand: the number of refined
                              ideas and the failures)
  POST  /assistant/chat   -> 200 `{"reply"}` the free-conversation reply
                              (RF-30, outside the capture flow)

`/check` is guarded to an active `proponente` session (401 without session,
403 for other roles). A direct call runs the verification inline, so the
response reflects the real pass; the internal on-demand triggers (login,
capture start, improvement request — plan §4.5) execute the same check in
the background without blocking their main response (RF-11). `/chat` accepts
ANY active session (no role guard, v2.6) and persists nothing (D24).
"""

from fastapi import APIRouter
from pydantic import BaseModel

from app.deps import (
    AssistantCheckDep,
    AssistantClientDep,
    OrgStoreDep,
    SessionDep,
    role_dependency,
)
from features.assistant.use_cases.free_chat import free_chat
from features.org.use_cases.get_context import get_context

assistant_router = APIRouter(prefix="/assistant", tags=["assistant"])

ProponentDep = role_dependency("proponente")


@assistant_router.post("/check")
def check_endpoint(session: ProponentDep, check: AssistantCheckDep) -> dict:
    """Verifies the assistant and processes the queue on demand (RF-11).

    Returns the pass summary `{"status", "refined", "failed", "pending"}`;
    `status` is `UNAVAILABLE` when the assistant is down (case 5: the ideas
    keep operating and the whole queue is processed at the next trigger,
    without expiration).
    """
    return check()


class ChatRequest(BaseModel):
    """The client-owned conversation so far (RF-30; never persisted, D24).

    `messages` are the turns `{author: "usuario"|"asistente", text: str}`,
    first to last; the domain use case validates them (422
    `details.problems`) and grounds the prompt on the company context.
    """

    messages: list


@assistant_router.post("/chat")
def chat_endpoint(
    payload: ChatRequest,
    session: SessionDep,
    assistant: AssistantClientDep,
    org_store: OrgStoreDep,
) -> dict:
    """Free conversation with the assistant (RF-30, v2.6).

    Any active session may chat (proponente/especialista/admin, no role
    guard). The reply is a natural-language Spanish text grounded on the
    current company context (RF-22, case 24) and the conversation so far.
    Nothing is persisted: no capture conversation, idea or draft (D24); a
    down assistant is a 503 (RNF-1, case 32) so the client can retry without
    losing the conversation.
    """
    return free_chat(
        assistant,
        messages=payload.messages,
        company_context=get_context(org_store),
    )
