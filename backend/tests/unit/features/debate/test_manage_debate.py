"""Administrator debate management tests (RF-24, product owner).

Covers the three admin operations on the stored debate: the forced "close
now" (the closure pipeline — summary and AI evaluation — and the `closedBy`
audit that distinguishes it from the automatic deadline closure), the
specific closing day (date-only normalization to the end of the selected
day, the open-only guard, the 422 on a malformed date) and the reopen
(the only-closed guard, the deadline rule — kept when still ahead, re-fixed
from now with the global debate-days otherwise — and the reopen audit).
Use-case errors are exercised directly; the router-level role guards and
the AI bindings live in the API tests.
"""

import pathlib

import pytest

from features.debate.domain.debate import Debate, DebateMessage
from features.debate.infrastructure.debate_store import DebateStore
from features.debate.use_cases.manage_debate import (
    admin_close_debate,
    admin_reopen_debate,
    admin_set_deadline,
)
from shared.exceptions.handlers import DomainError, ValidationFailed
from shared.utils.persistence import JsonStore

NOW = "2026-06-10T12:00:00"
FUTURE_DEADLINE = "2026-07-01T00:00:00"
PAST_DEADLINE = "2026-06-01T00:00:00"


@pytest.fixture()
def store(tmp_path: pathlib.Path) -> DebateStore:
    return DebateStore(JsonStore(tmp_path / "debate.json"))


def _message(idea_id: str = "idea_1", text: str = "¿Cómo ves esta idea?",
             at: str = "2026-06-02T00:00:00") -> DebateMessage:
    return DebateMessage(id="debate_msg_0001", ideaId=idea_id, authorId="u1",
                          authorName="Ana", text=text, createdAt=at)


def _register(store: DebateStore, *, deadline: str = FUTURE_DEADLINE,
              closed: bool = False, with_message: bool = True,
              idea_id: str = "idea_1") -> Debate:
    debate = Debate(id=idea_id, ideaId=idea_id, deadline=deadline)
    if with_message:
        debate.add_message(_message(idea_id))
    if closed:
        debate.close(PAST_DEADLINE)
    store.set(debate)
    return debate


# -- close now -----------------------------------------------------------------

def test_admin_close_now_closes_and_audits_the_actor(store: DebateStore) -> None:
    _register(store)
    result = admin_close_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin")
    assert result["closed"] is True
    assert result["closedAt"] == NOW
    assert result["closedBy"] == "u_admin"  # the manual close is audited (RNF-11)


def test_admin_close_now_runs_the_closure_pipeline(store: DebateStore) -> None:
    _register(store)
    evaluated: list[str] = []
    result = admin_close_debate(
        store,
        idea_id="idea_1",
        now=NOW,
        actor_id="u_admin",
        summarize=lambda messages: "Resumen: se discutió la idea.",
        evaluate=evaluated.append,
    )
    assert result["summary"] == "Resumen: se discutió la idea."
    assert result["summaryAt"] == NOW
    assert evaluated == ["idea_1"]  # the evaluation runs at the manual closure (RF-26)


def test_admin_close_now_without_messages_keeps_the_summary_none(store: DebateStore) -> None:
    _register(store, with_message=False)
    result = admin_close_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin",
                                summarize=lambda messages: "Nunca.")
    assert result["closed"] is True
    assert result["summary"] is None  # case 21: no debate, no summary


def test_admin_close_now_refuses_an_already_closed_debate(store: DebateStore) -> None:
    _register(store, closed=True)
    with pytest.raises(DomainError) as excinfo:
        admin_close_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin")
    assert excinfo.value.code == "DEBATE_CLOSED"
    assert excinfo.value.status_code == 409


def test_admin_close_now_unknown_idea_is_404(store: DebateStore) -> None:
    with pytest.raises(DomainError) as excinfo:
        admin_close_debate(store, idea_id="inexistente", now=NOW, actor_id="u_admin")
    assert excinfo.value.code == "DEBATE_NOT_FOUND"
    assert excinfo.value.status_code == 404


# -- specific closing day --------------------------------------------------------

def test_admin_set_deadline_replaces_the_scheduled_deadline(store: DebateStore) -> None:
    _register(store)
    result = admin_set_deadline(store, idea_id="idea_1", deadline="2026-06-20T10:00:00")
    assert result["deadline"] == "2026-06-20T10:00:00"
    assert result["closed"] is False


def test_admin_set_deadline_date_only_becomes_end_of_day(store: DebateStore) -> None:
    _register(store)
    result = admin_set_deadline(store, idea_id="idea_1", deadline="2026-06-20")
    assert result["deadline"] == "2026-06-20T23:59:59"  # the whole selected day stays usable


def test_admin_set_deadline_allows_a_past_date(store: DebateStore) -> None:
    """A past closing day is valid: the deadline pipeline closes the debate at
    the next read (effectively an "asap" close)."""
    _register(store)
    result = admin_set_deadline(store, idea_id="idea_1", deadline=PAST_DEADLINE)
    assert result["deadline"] == PAST_DEADLINE
    assert result["closed"] is False


def test_admin_set_deadline_refuses_a_closed_debate(store: DebateStore) -> None:
    _register(store, closed=True)
    with pytest.raises(DomainError) as excinfo:
        admin_set_deadline(store, idea_id="idea_1", deadline="2026-06-20")
    assert excinfo.value.code == "DEBATE_CLOSED"
    assert excinfo.value.status_code == 409


@pytest.mark.parametrize("bad", ["", "   ", "20/06/2026", "no-es-fecha", "2026-13-45"])
def test_admin_set_deadline_malformed_date_is_422(store: DebateStore, bad: str) -> None:
    _register(store)
    with pytest.raises(ValidationFailed) as excinfo:
        admin_set_deadline(store, idea_id="idea_1", deadline=bad)
    assert excinfo.value.code == "DEBATE_DEADLINE_INVALID"


def test_admin_set_deadline_unknown_idea_is_404(store: DebateStore) -> None:
    with pytest.raises(DomainError) as excinfo:
        admin_set_deadline(store, idea_id="inexistente", deadline="2026-06-20")
    assert excinfo.value.code == "DEBATE_NOT_FOUND"
    assert excinfo.value.status_code == 404


# -- reopen ----------------------------------------------------------------------

def test_admin_reopen_undoes_the_closure_and_audits_it(store: DebateStore) -> None:
    _register(store, closed=True)
    result = admin_reopen_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin",
                                 debate_days=30)
    assert result["closed"] is False
    assert result["open"] is True
    assert result["closedAt"] is None
    assert result["closedBy"] is None
    assert result["reopenedAt"] == NOW
    assert result["reopenedBy"] == "u_admin"
    # the thread and the summary survive the reopen
    assert len(result["messages"]) == 1


def test_admin_reopen_re_fixes_a_past_deadline_with_the_global_days(store: DebateStore) -> None:
    """Closure by deadline: the stored deadline is in the past, so the reopen
    re-fixes it from now with the global debate-days in force."""
    _register(store, deadline=PAST_DEADLINE, closed=True)
    result = admin_reopen_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin",
                                 debate_days=5)
    assert result["deadline"] == "2026-06-15T12:00:00"  # now + 5 days


def test_admin_reopen_keeps_a_deadline_that_is_still_ahead(store: DebateStore) -> None:
    """A manual close before the scheduled day: the reopen returns the debate
    to its schedule (the deadline is untouched)."""
    _register(store, deadline=FUTURE_DEADLINE, closed=True)
    result = admin_reopen_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin",
                                 debate_days=5)
    assert result["deadline"] == FUTURE_DEADLINE


def test_admin_reopen_refuses_an_open_debate(store: DebateStore) -> None:
    _register(store)
    with pytest.raises(DomainError) as excinfo:
        admin_reopen_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin", debate_days=30)
    assert excinfo.value.code == "DEBATE_OPEN"
    assert excinfo.value.status_code == 409


def test_admin_reopen_unknown_idea_is_404(store: DebateStore) -> None:
    with pytest.raises(DomainError) as excinfo:
        admin_reopen_debate(store, idea_id="inexistente", now=NOW, actor_id="u_admin",
                            debate_days=30)
    assert excinfo.value.code == "DEBATE_NOT_FOUND"
    assert excinfo.value.status_code == 404


def test_admin_reopen_allows_a_second_cycle(store: DebateStore) -> None:
    """Close -> reopen -> close now -> reopen: the audit fields track the last
    reopen and the closure/audit alternation never corrupts the record."""
    _register(store)
    admin_close_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin")
    first = admin_reopen_debate(store, idea_id="idea_1", now=NOW, actor_id="u_admin", debate_days=30)
    assert first["reopenedAt"] == NOW
    admin_close_debate(store, idea_id="idea_1", now="2026-06-11T00:00:00", actor_id="u_admin")
    second = admin_reopen_debate(store, idea_id="idea_1", now="2026-06-11T00:00:00",
                                 actor_id="u_admin", debate_days=30)
    assert second["closed"] is False
    assert second["reopenedBy"] == "u_admin"
    assert len(second["messages"]) == 1
