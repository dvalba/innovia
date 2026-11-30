"""Public-idea debate router (T-073, RF-24, RF-25, plan §3.1).

Endpoints, all guarded to an active session (401 without one):
  GET  /catalog/{idea_id}/debate     -> 200 the debate (messages, deadline,
                                         closure, summary, trace); the first read
                                         at/after the deadline closes it once,
                                         generates the summary, generates the
                                         AI evaluation (RF-26) and retries a
                                         pending `@asistant` request (cases 18-21)
   POST /catalog/{idea_id}/debate     -> 201 the posted message (and the
                                         assistant's reply, when the text is a
                                         valid `@asistant` invocation — the
                                         token plus a non-blank request, the
                                         linked message being optional context,
                                         v2.5); 409 when the debate is closed,
                                         400 when the provided link is dangling

The deadline of a debate is fixed at opening from the global debate-days
setting (RF-24, v2.4, T-089); the v2.3 per-idea duration adjustment
(`PUT /admin/ideas/{idea_id}/debate/deadline`) is gone, but the administrator
keeps explicit per-debate controls (product owner, RF-24) — all 403 for the
other roles:
   POST /catalog/{idea_id}/debate/admin/close     -> 200 the closed debate
                                                     (the closure pipeline runs:
                                                     summary + AI evaluation),
                                                     409 when already closed
   PUT  /catalog/{idea_id}/debate/admin/deadline  -> 200 the debate with the
                                                     scheduled closing day
                                                     (`deadline`, date-only
                                                     `YYYY-MM-DD` or ISO;
                                                     end of the selected day),
                                                     409 on a closed debate,
                                                     422 on a malformed date
   POST /catalog/{idea_id}/debate/admin/reopen    -> 200 the reopened debate
                                                     (the deadline is kept when
                                                     still ahead, re-fixed from
                                                     now with the global days
                                                     otherwise), 409 when open

The AI pieces (the `@asistant` reply, the closure summary, the closure
evaluation) and the company context / idea fields are read at request time
and injected into the use cases (RF-22); a down assistant degrades the
operation gracefully (RNF-1, cases 20-22). Pydantic schemas live in this
layer only (plan D8).
"""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from app.deps import (
    AssistantClientDep,
    CalibrationEmitterDep,
    DebateDaysStoreDep,
    DebateStoreDep,
    IdeaLedgerDep,
    OrgStoreDep,
    SessionDep,
    UserDirectoryDep,
    role_dependency,
)
from features.debate.use_cases.assist import make_evaluate, make_summarize
from features.debate.use_cases.debate_days import get_debate_days
from features.debate.use_cases.manage_debate import (
    admin_close_debate,
    admin_reopen_debate,
    admin_set_deadline,
)
from features.debate.use_cases.post_debate import post_debate_message
from features.debate.use_cases.read_debate import read_debate
from features.org.use_cases.get_context import get_context
from shared.contracts.user_directory import UserDirectory

debate_router = APIRouter(tags=["debate"])

AdminDep = role_dependency("admin")


class DebateMessageRequest(BaseModel):
    """One debate message (plan §3.2); `linkedMessageId` is the optional context
    message of an `@asistant` invocation (RF-25, v2.5) or the reply reference of
    a plain message."""

    text: str = ""
    linkedMessageId: str | None = None


class DebateDeadlineRequest(BaseModel):
    """The administrator's closing day (kept loose so the domain decides what
    is a valid date: a blank or malformed one is a 422 `DEBATE_DEADLINE_INVALID`,
    not a FastAPI 422)."""

    deadline: str = ""


def _author_name(directory: UserDirectory, session) -> str:
    user = directory.get(session.user_id)
    if user is None:
        return ""
    # `name` is optional on a user (it can be created blank); fall back to the
    # `username` (always present) so a bubble is never left without an author,
    # mirroring the layout's `name || username` convention.
    return str(user.get("name") or "").strip() or str(user.get("username") or "").strip()


def _now() -> str:
    return datetime.now().isoformat()


@debate_router.get("/catalog/{idea_id}/debate")
def read_debate_endpoint(idea_id: str, session: SessionDep, store: DebateStoreDep,
                          ledger: IdeaLedgerDep, assistant: AssistantClientDep,
                          org_store: OrgStoreDep, calibration: CalibrationEmitterDep) -> dict:
    """Returns the debate of a published idea after the read-time rules run
    (closure at the deadline, summary, evaluation at closure, pending
    `@asistant` retry)."""
    idea_payload = ledger.get(idea_id) or {}
    context = get_context(org_store)
    return read_debate(
        store,
        idea_id=idea_id,
        summary=make_summarize(assistant, idea_payload, context),
        assistant=assistant,
        idea_fields=idea_payload,
        company_context=context,
        evaluate=make_evaluate(assistant, ledger, context, idea_id,
                               on_generated=calibration),
        now=_now(),
    )


@debate_router.post("/catalog/{idea_id}/debate", status_code=201)
def post_debate_endpoint(idea_id: str, payload: DebateMessageRequest, session: SessionDep,
                          store: DebateStoreDep, ledger: IdeaLedgerDep,
                          assistant: AssistantClientDep, org_store: OrgStoreDep,
                          directory: UserDirectoryDep, calibration: CalibrationEmitterDep) -> dict:
    """Posts a message in the open debate (201); a valid `@asistant` invocation
    also returns the assistant's reply; a closed debate is a 409 and a dangling
    link a 400 (cases 18-20)."""
    idea_payload = ledger.get(idea_id) or {}
    context = get_context(org_store)
    return post_debate_message(
        store,
        idea_id=idea_id,
        author_id=session.user_id,
        author_name=_author_name(directory, session),
        text=payload.text,
        linked_message_id=payload.linkedMessageId,
        summary=make_summarize(assistant, idea_payload, context),
        assistant=assistant,
        idea_fields=idea_payload,
        company_context=context,
        evaluate=make_evaluate(assistant, ledger, context, idea_id,
                               on_generated=calibration),
        now=_now(),
    )


@debate_router.post("/catalog/{idea_id}/debate/admin/close")
def admin_close_debate_endpoint(idea_id: str, session: AdminDep, store: DebateStoreDep,
                                ledger: IdeaLedgerDep, assistant: AssistantClientDep,
                                org_store: OrgStoreDep, calibration: CalibrationEmitterDep) -> dict:
    """The administrator closes the debate now: the closure pipeline (summary +
    AI evaluation) runs exactly as at the deadline, with `closedBy` auditing
    the manual close (RNF-11)."""
    idea_payload = ledger.get(idea_id) or {}
    context = get_context(org_store)
    return admin_close_debate(
        store,
        idea_id=idea_id,
        now=_now(),
        actor_id=session.user_id,
        summarize=make_summarize(assistant, idea_payload, context),
        evaluate=make_evaluate(assistant, ledger, context, idea_id,
                               on_generated=calibration),
    )


@debate_router.put("/catalog/{idea_id}/debate/admin/deadline")
def admin_set_deadline_endpoint(idea_id: str, payload: DebateDeadlineRequest,
                                session: AdminDep, store: DebateStoreDep) -> dict:
    """The administrator schedules a specific closing day for the debate
    (date-only or ISO; a past date closes it at the next read)."""
    return admin_set_deadline(store, idea_id=idea_id, deadline=payload.deadline)


@debate_router.post("/catalog/{idea_id}/debate/admin/reopen")
def admin_reopen_debate_endpoint(idea_id: str, session: AdminDep, store: DebateStoreDep,
                                 days_store: DebateDaysStoreDep) -> dict:
    """The administrator reopens a closed debate: the deadline is kept when
    still ahead, re-fixed from now with the global debate-days otherwise."""
    days = get_debate_days(days_store)
    return admin_reopen_debate(
        store,
        idea_id=idea_id,
        now=_now(),
        actor_id=session.user_id,
        debate_days=int(days.get("debateDays", 30)),
    )
