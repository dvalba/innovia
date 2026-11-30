"""Administrator controls for a published-idea debate (RF-24, product owner).

Three per-debate operations, all guarded to the `admin` role at the router
(non-admins get a 403 before reaching here; 404 for an idea without debate):

  - `admin_close_debate`: closes the debate *now* — the same closure pipeline
    as the deadline closure (the AI summary when there were messages, the AI
    evaluation at closure, RNF-1/cases 21-22), but forced: the deadline is
    irrelevant. The administrator id is stamped in `closedBy` (audit, RNF-11)
    to distinguish the manual close from the automatic one (`closedBy=None`).
  - `admin_set_deadline`: schedules a specific closing day for the debate,
    overriding the deadline fixed at opening (v2.4 removed the per-idea
    *adjustment*; this is an explicit closing date, not a duration change).
    Only on an open debate; a date-only payload (`YYYY-MM-DD`) is normalized
    to the end of that day so the whole selected day stays usable. A past
    date is allowed: the debate closes at the next read (the regular
    deadline pipeline), so it is effectively an "asap" close.
  - `admin_reopen_debate`: reopens a closed debate (the closure is undone,
    the thread and the summary are kept, the reopen is audited in
    `reopenedAt`/`reopenedBy`). Deadline rule: the scheduled deadline is kept
    when it is still in the future (the debate simply returns to its
    schedule); when it has already passed (closure by deadline) it is
    re-fixed from now with the global debate-days setting in force.

A manual close followed by a reopen does not erase the closure effects: the
summary stays in the record and an already-generated evaluation is untouched
(the guard in `generate_evaluation` keeps it; a `PENDING` one is retried at
the next closure, case 22).
"""

from collections.abc import Callable
from datetime import datetime

from features.debate.domain.debate_rules import deadline_after_days
from features.debate.infrastructure.debate_store import DebateStore
from features.debate.use_cases.close_debate import _try_evaluation, _try_summary
from shared.exceptions.handlers import DomainError, ValidationFailed

_DATE_ONLY_LENGTH = 10  # an ISO `YYYY-MM-DD` date, no time part


def _require_debate(store: DebateStore, idea_id: str):
    """The stored debate of the idea, or a 404 (the idea has no debate)."""
    debate = store.get_debate(idea_id)
    if debate is None:
        raise DomainError("DEBATE_NOT_FOUND", "La idea aún no tiene debate abierto.", status_code=404)
    return debate


def _normalize_deadline(value) -> str:
    """The closing date as an ISO datetime (a date-only value becomes the end
    of that day); a blank or malformed value is a 422 `DEBATE_DEADLINE_INVALID`."""
    text = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        raise ValidationFailed(
            code="DEBATE_DEADLINE_INVALID",
            message="La fecha de cierre del debate no es válida.",
            details={"deadline": text},
        ) from None
    if len(text) == _DATE_ONLY_LENGTH:
        return parsed.replace(hour=23, minute=59, second=59).isoformat()
    return parsed.isoformat()


def admin_close_debate(
    store: DebateStore,
    *,
    idea_id: str,
    now: str,
    actor_id: str,
    summarize: Callable[[list], str | None] | None = None,
    evaluate: Callable[[str], None] | None = None,
) -> dict:
    """Closes the debate immediately (administrator), running the closure
    pipeline: the AI summary when there were messages (case 21) and the AI
    evaluation (RF-26, case 22; a down assistant keeps both pending and they
    are retried at the next interaction).

    Returns the updated debate payload. 404 for an idea without debate; 409
    `DEBATE_CLOSED` when the debate is already closed (idempotent refusal:
    nothing to do, the state is returned by a read).
    """
    debate = _require_debate(store, idea_id)
    if debate.closed:
        raise DomainError("DEBATE_CLOSED", "El debate ya está cerrado.", status_code=409)
    debate.close(now, by_user=actor_id)
    _try_summary(debate, now, summarize)
    _try_evaluation(debate, evaluate)
    return store.set(debate)


def admin_set_deadline(store: DebateStore, *, idea_id: str, deadline) -> dict:
    """Schedules a specific closing day for an open debate (administrator).

    Returns the updated debate payload. 404 for an idea without debate; 409
    `DEBATE_CLOSED` on a closed debate (use the reopen first); 422
    `DEBATE_DEADLINE_INVALID` on a blank or malformed date. A past date is
    valid: the deadline pipeline closes the debate at the next read.
    """
    debate = _require_debate(store, idea_id)
    if debate.closed:
        raise DomainError(
            "DEBATE_CLOSED",
            "El debate está cerrado: reábrelo antes de programar una fecha de cierre.",
            status_code=409,
        )
    debate.set_deadline(_normalize_deadline(deadline))
    return store.set(debate)


def admin_reopen_debate(
    store: DebateStore,
    *,
    idea_id: str,
    now: str,
    actor_id: str,
    debate_days: int,
) -> dict:
    """Reopens a closed debate (administrator).

    The closure is undone (thread and summary kept), the reopen is audited in
    `reopenedAt`/`reopenedBy` and the deadline is kept when it is still in
    the future, re-fixed from now with `debate_days` (the global setting in
    force, passed in so the use case stays pure) otherwise.

    Returns the updated debate payload. 404 for an idea without debate; 409
    `DEBATE_OPEN` when the debate is still open (nothing to reopen).
    """
    debate = _require_debate(store, idea_id)
    if not debate.closed:
        raise DomainError("DEBATE_OPEN", "El debate sigue abierto: no hay nada que reabrir.", status_code=409)
    try:
        deadline_is_ahead = datetime.fromisoformat(now) < datetime.fromisoformat(debate.deadline)
    except ValueError:
        deadline_is_ahead = False
    new_deadline = debate.deadline if deadline_is_ahead else deadline_after_days(now, debate_days)
    debate.reopen(now, new_deadline, by_user=actor_id)
    return store.set(debate)
