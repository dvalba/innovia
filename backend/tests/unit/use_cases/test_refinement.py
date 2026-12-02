"""Ideas refinement use cases tests (T-024, RF-8, RF-13, plan §4.5).

Covers the `improve_idea` orchestration with the assistant client injected:
with the IA a PENDIENTE version with `requestedBy=improvement` is registered,
the idea marks `reviewedByAI`/`generando` and manual editing blocks (RF-9);
without the IA (ping down, generation failing or an uninterpretable reply)
the instruction is saved as a pending request with the case-10 notice and no
error is raised (case 10). The `decide_version` and `adjust_in_chat` contracts
completing the RF-8/RF-13 block: accepting applies the version as VIGENTE
keeping EN_DESARROLLO, discarding keeps the current one, and the adjustment
offers the pre-contextualized conversation or falls back to manual editing.
"""

import pathlib

import pytest

from features.assistant.use_cases.check_availability import check_availability
from features.assistant.use_cases.refine_manual import refine_manual
from features.assistant.use_cases.run_refinement_queue import run_refinement_queue
from features.ideas.infrastructure.idea_store import IdeaStore
from features.ideas.use_cases.adjust_in_chat import adjust_in_chat
from features.ideas.use_cases.create_idea import create_idea
from features.ideas.use_cases.decide_version import decide_version
from features.ideas.use_cases.edit_idea import edit_idea
from features.ideas.use_cases.improve_idea import improve_idea
from shared.exceptions.handlers import AssistantUnavailable, DomainError
from shared.utils.persistence import JsonStore
from tests.conftest import AssistantMock


def _fields(**overrides: object) -> dict:
    base: dict = {
        "title": "Optimización del proceso de aprobación de proveedores",
        "proponent": {"name": "Ana Torres", "area": "Compras", "contact": "ana.torres@innov-ia.local"},
        "description": "Digitalizar la validación de proveedores eliminando la revisión manual duplicada.",
        "problem": "Tres revisiones manuales independientes que duplican esfuerzo.",
        "expectedBenefit": "Ahorro de 120 horas mensuales de personal.",
        "strategicAlignment": "Agilizar la cadena de suministro de la empresa.",
    }
    base.update(overrides)
    return base


def _improved_json(**overrides: object) -> str:
    """A strict-JSON reply with the 7 fields, as the assistant would produce it."""
    import json

    return json.dumps(_fields(**overrides))


@pytest.fixture()
def store(tmp_path: pathlib.Path) -> IdeaStore:
    return IdeaStore(
        JsonStore(tmp_path / "ideas.json"),
        JsonStore(tmp_path / "versions.json"),
    )


def _created(store: IdeaStore, owner_id: str = "u_ana") -> dict:
    payload = create_idea(store, owner_id=owner_id, origin="manual", fields=_fields())
    assert payload["state"] == "EN_DESARROLLO"
    return payload


# -- improve_idea with the IA (RF-8) --------------------------------------------


def test_improve_with_ia_registers_a_pending_improvement_version(store: IdeaStore,
                                                                 assistant_mock: AssistantMock) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: _improved_json(
        expectedBenefit="Ahorro de 180 horas mensuales de personal cuantificado."
    )

    result = improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                          instruction="Cuantifica el beneficio")

    version = result["version"]
    assert version["requestedBy"] == "improvement"
    assert version["status"] == "PENDIENTE"
    assert version["ideaId"] == created["id"]
    assert version["fields"]["expectedBenefit"].startswith("Ahorro de 180 horas")
    assert assistant_mock.prompts, "the improvement prompt must be generated for the IA"
    assert "Cuantifica el beneficio" in assistant_mock.prompts[0]

    idea = result["idea"]
    assert idea["reviewedByAI"] is True
    assert idea["generando"] is True
    assert idea["improvementRequest"] is None
    assert store.get(created["id"]) == idea


def test_improve_with_ia_blocks_manual_editing_until_decided(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: _improved_json()
    improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                 instruction="Mejora el beneficio")

    with pytest.raises(DomainError) as error:
        edit_idea(store, idea_id=created["id"], owner_id="u_ana",
                  fields=_fields(title="Edición concurrente"))
    assert error.value.code == "GENERATION_IN_PROGRESS"


def test_improve_does_not_overwrite_the_current_fields(store: IdeaStore,
                                                       assistant_mock: AssistantMock) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: _improved_json(title="Título mejorado por la IA")
    improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                 instruction="Mejora el título")

    # The proposal is a version; it is never applied automatically (RF-8).
    assert store.get(created["id"])["title"] == created["title"]


# -- improve_idea without the IA (case 10) ---------------------------------------


def test_improve_without_ia_saves_the_pending_request_and_returns_the_notice(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.available = False

    result = improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                          instruction="Cuantifica el beneficio")

    assert result["notice"] == "IA no disponible; tu solicitud quedará registrada."
    assert result["improvementRequest"]["instruction"] == "Cuantifica el beneficio"
    assert result["improvementRequest"]["requestedBy"] == "u_ana"
    assert result["improvementRequest"]["requestedAt"]

    stored = store.get(created["id"])
    assert stored["improvementRequest"]["instruction"] == "Cuantifica el beneficio"
    assert stored["reviewedByAI"] is False
    assert stored["generando"] is False
    assert stored["state"] == "EN_DESARROLLO"
    assert store.versions_of(created["id"]) == []
    assert assistant_mock.prompts == [], "no generation is attempted without the IA"


def test_improve_when_the_generation_fails_falls_back_to_case_10(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)

    def _fail(prompt: str) -> str:
        raise AssistantUnavailable("ASSISTANT_UNAVAILABLE", "El asistente no respondió.")

    assistant_mock.respond = _fail

    result = improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                          instruction="Cuantifica el beneficio")

    assert result["notice"] == "IA no disponible; tu solicitud quedará registrada."
    assert store.get(created["id"])["improvementRequest"]["instruction"] == "Cuantifica el beneficio"
    assert store.get(created["id"])["reviewedByAI"] is False
    assert store.versions_of(created["id"]) == []


def test_improve_with_an_uninterpretable_reply_falls_back_to_case_10(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: "no hay JSON aquí"

    result = improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                          instruction="Cuantifica el beneficio")

    assert result["notice"] == "IA no disponible; tu solicitud quedará registrada."
    assert store.get(created["id"])["improvementRequest"]["requestedBy"] == "u_ana"
    assert store.versions_of(created["id"]) == []


def test_improve_clears_a_previous_pending_request_on_success(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.available = False
    improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                 instruction="Primera solicitud")
    assert store.get(created["id"])["improvementRequest"] is not None

    assistant_mock.available = True
    assistant_mock.respond = lambda prompt: _improved_json()
    improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                 instruction="Segunda solicitud")

    assert store.get(created["id"])["improvementRequest"] is None
    assert store.get(created["id"])["reviewedByAI"] is True


# -- improve_idea guards (RNF-7, RF-8, RF-9) -------------------------------------


def test_improve_of_a_missing_idea_is_404(store: IdeaStore, assistant_mock: AssistantMock) -> None:
    with pytest.raises(DomainError) as error:
        improve_idea(store, assistant_mock, idea_id="nope", owner_id="u_ana", instruction="X")
    assert error.value.status_code == 404
    assert error.value.code == "IDEA_NOT_FOUND"


def test_improve_by_a_non_owner_is_403(store: IdeaStore, assistant_mock: AssistantMock) -> None:
    created = _created(store, owner_id="u_ana")
    with pytest.raises(DomainError) as error:
        improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_otro", instruction="X")
    assert error.value.status_code == 403
    assert error.value.code == "NOT_IDEA_OWNER"
    assert store.versions_of(created["id"]) == []


def test_improve_outside_en_desarrollo_is_409(store: IdeaStore, assistant_mock: AssistantMock) -> None:
    for state in ("SOLICITANDO_PUBLICACION", "VALIDADA_PUBLICA"):
        created = _created(store, owner_id="u_" + state[:3])
        store.update(created["id"], {"state": state})
        with pytest.raises(DomainError) as error:
            improve_idea(store, assistant_mock, idea_id=created["id"],
                         owner_id=f"u_{state[:3]}", instruction="X")
        assert error.value.status_code == 409
        assert error.value.code == "IDEA_NOT_IMPROVABLE"
        assert store.versions_of(created["id"]) == []


def test_improve_while_a_generation_is_in_flight_is_409(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    store.add_version(idea_id=created["id"], fields=_fields(title="Candidate"),
                      requested_by="improvement", generating=True)

    with pytest.raises(DomainError) as error:
        improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                     instruction="Otra mejora")
    assert error.value.status_code == 409
    assert error.value.code == "GENERATION_IN_PROGRESS"
    assert len(store.versions_of(created["id"])) == 1
    assert assistant_mock.prompts == []


# -- decide_version (RF-8, RF-13, decision once) ----------------------------------


def test_decide_accept_applies_the_version_and_keeps_en_desarrollo(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: _improved_json(title="Título vigente")
    version = improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                           instruction="Mejora el título")["version"]

    idea = decide_version(store, idea_id=created["id"], version_id=version["id"],
                          owner_id="u_ana", accept=True)

    assert idea["currentVersionId"] == version["id"]
    assert idea["title"] == "Título vigente"
    assert idea["reviewedByAI"] is True
    assert idea["state"] == "EN_DESARROLLO"
    assert idea["generando"] is False
    assert store.get_version(created["id"], version["id"])["status"] == "VIGENTE"


def test_decide_discard_keeps_the_current_fields(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: _improved_json(title="Candidata")
    version = improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                           instruction="Mejora")["version"]

    idea = decide_version(store, idea_id=created["id"], version_id=version["id"],
                          owner_id="u_ana", accept=False)

    assert idea["currentVersionId"] is None
    assert idea["title"] == created["title"]
    assert idea["reviewedByAI"] is True  # set by the improvement, kept on discard
    assert idea["generando"] is False
    assert store.get_version(created["id"], version["id"])["status"] == "DESCARTADA"


def test_decide_releases_the_generating_flag_for_manual_editing(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: _improved_json()
    version = improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                           instruction="Mejora")["version"]

    decide_version(store, idea_id=created["id"], version_id=version["id"],
                   owner_id="u_ana", accept=False)

    updated = edit_idea(store, idea_id=created["id"], owner_id="u_ana",
                        fields=_fields(title="Edición tras decidir"))
    assert updated["title"] == "Edición tras decidir"


def test_decide_is_once_409_on_the_second_attempt(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: _improved_json()
    version = improve_idea(store, assistant_mock, idea_id=created["id"], owner_id="u_ana",
                           instruction="Mejora")["version"]

    decide_version(store, idea_id=created["id"], version_id=version["id"],
                   owner_id="u_ana", accept=True)
    with pytest.raises(DomainError) as error:
        decide_version(store, idea_id=created["id"], version_id=version["id"],
                       owner_id="u_ana", accept=False)
    assert error.value.status_code == 409
    assert error.value.code == "VERSION_ALREADY_DECIDED"


def test_decide_of_an_unknown_version_or_idea_is_404(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    for kwargs in (
        {"idea_id": created["id"], "version_id": "ver_nope_99"},
        {"idea_id": "idea_nadie", "version_id": "ver_nadie_01"},
    ):
        with pytest.raises(DomainError) as error:
            decide_version(store, owner_id="u_ana", accept=True, **kwargs)
        assert error.value.status_code == 404


def test_decide_by_a_non_owner_is_403(store: IdeaStore) -> None:
    created = _created(store, owner_id="u_ana")
    version = store.add_version(idea_id=created["id"], fields=_fields(title="Candidata"),
                                requested_by="improvement")
    with pytest.raises(DomainError) as error:
        decide_version(store, idea_id=created["id"], version_id=version["id"],
                       owner_id="u_otro", accept=True)
    assert error.value.status_code == 403
    assert error.value.code == "NOT_IDEA_OWNER"
    assert store.get_version(created["id"], version["id"])["status"] == "PENDIENTE"


# -- adjust_in_chat (RF-13, RF-2, RF-9) --------------------------------------------


def test_adjust_with_the_ia_offers_the_precontextualized_conversation(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)

    result = adjust_in_chat(store, assistant_mock, idea_id=created["id"], owner_id="u_ana")

    assert result["mode"] == "chat"
    assert result["ideaId"] == created["id"]
    assert result["newCapture"] is False
    assert result["fields"] == _fields()
    assert store.versions_of(created["id"]) == [], "no version is created yet (RF-13)"


def test_adjust_without_the_ia_falls_back_to_manual_editing(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.available = False

    result = adjust_in_chat(store, assistant_mock, idea_id=created["id"], owner_id="u_ana")

    assert result["mode"] == "manual"
    assert result["ideaId"] == created["id"]
    assert result["fields"] == _fields()
    assert store.versions_of(created["id"]) == []
    assert assistant_mock.prompts == []


def test_adjust_of_a_missing_idea_is_404(store: IdeaStore, assistant_mock: AssistantMock) -> None:
    with pytest.raises(DomainError) as error:
        adjust_in_chat(store, assistant_mock, idea_id="nope", owner_id="u_ana")
    assert error.value.status_code == 404
    assert error.value.code == "IDEA_NOT_FOUND"


def test_adjust_by_a_non_owner_is_403(store: IdeaStore, assistant_mock: AssistantMock) -> None:
    created = _created(store, owner_id="u_ana")
    with pytest.raises(DomainError) as error:
        adjust_in_chat(store, assistant_mock, idea_id=created["id"], owner_id="u_otro")
    assert error.value.status_code == 403
    assert error.value.code == "NOT_IDEA_OWNER"


def test_adjust_outside_en_desarrollo_is_409(store: IdeaStore, assistant_mock: AssistantMock) -> None:
    for state in ("SOLICITANDO_PUBLICACION", "VALIDADA_PUBLICA"):
        created = _created(store, owner_id="u_" + state[:3])
        store.update(created["id"], {"state": state})
        with pytest.raises(DomainError) as error:
            adjust_in_chat(store, assistant_mock, idea_id=created["id"],
                           owner_id=f"u_{state[:3]}")
        assert error.value.status_code == 409
        assert error.value.code == "IDEA_NOT_ADJUSTABLE"


# -- check_availability (T-061, RF-7) -------------------------------------------------


def test_check_availability_reports_ok_when_the_ia_is_up(assistant_mock: AssistantMock) -> None:
    assert check_availability(assistant_mock) == {"status": "OK"}


def test_check_availability_reports_unavailable_when_the_ia_is_down(
    assistant_mock: AssistantMock,
) -> None:
    assistant_mock.available = False
    assert check_availability(assistant_mock) == {"status": "UNAVAILABLE"}


# -- refine_manual (T-061, RF-11/RF-12) -------------------------------------------------


def test_refine_manual_registers_a_pending_refinement_version(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: _improved_json(title="Título refinado por la IA")
    emitted: list[dict] = []

    updated = refine_manual(
        store, assistant_mock, idea_id=created["id"],
        emit=lambda payload: emitted.append(payload),
    )

    assert updated is not None and updated["id"] == created["id"]
    version = store.versions_of(created["id"])[0]
    assert version["requestedBy"] == "refinement"
    assert version["status"] == "PENDIENTE"
    assert version["fields"]["title"] == "Título refinado por la IA"
    idea = store.get(created["id"])
    assert idea["reviewedByAI"] is True
    assert idea["generando"] is False, "the idea keeps operating (RF-11)"
    assert idea["state"] == "EN_DESARROLLO"
    assert idea["title"] == created["title"], "the current fields are never overwritten"
    assert emitted == [idea], "the RF-12 emitter receives the updated idea"


def test_refine_manual_of_a_missing_idea_is_404(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    with pytest.raises(DomainError) as error:
        refine_manual(store, assistant_mock, idea_id="nope")
    assert error.value.status_code == 404
    assert error.value.code == "IDEA_NOT_FOUND"
    assert assistant_mock.prompts == []


def test_refine_manual_without_the_ia_changes_nothing(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.available = False
    emitted: list[dict] = []

    assert (
        refine_manual(
            store, assistant_mock, idea_id=created["id"],
            emit=lambda payload: emitted.append(payload),
        )
        is None
    )
    assert store.versions_of(created["id"]) == []
    assert store.get(created["id"])["reviewedByAI"] is False
    assert emitted == []
    assert assistant_mock.prompts == []


def test_refine_manual_when_the_generation_fails_changes_nothing(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)

    def _fail(prompt: str) -> str:
        raise AssistantUnavailable("ASSISTANT_UNAVAILABLE", "Caída durante la generación.")

    assistant_mock.respond = _fail

    assert refine_manual(store, assistant_mock, idea_id=created["id"]) is None
    assert store.versions_of(created["id"]) == []
    assert store.get(created["id"])["reviewedByAI"] is False


def test_refine_manual_with_an_uninterpretable_reply_changes_nothing(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    created = _created(store)
    assistant_mock.respond = lambda prompt: "sin JSON en la respuesta"

    assert refine_manual(store, assistant_mock, idea_id=created["id"]) is None
    assert store.versions_of(created["id"]) == []
    assert store.get(created["id"])["reviewedByAI"] is False
    assert assistant_mock.prompts, "the generation was attempted before the reply failed"


# -- run_refinement_queue (T-061, RF-11) -------------------------------------------------


def test_the_queue_is_empty_when_there_is_nothing_pending(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    assert run_refinement_queue(store, assistant_mock) == {
        "status": "OK", "refined": 0, "failed": 0, "pending": 0,
    }
    assert assistant_mock.prompts == []


def test_the_queue_reports_unavailable_without_touching_the_ideas(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    idea_a = create_idea(store, owner_id="u_a", origin="manual",
                         fields=_fields(title="Idea en cola una"))
    idea_b = create_idea(store, owner_id="u_b", origin="manual",
                         fields=_fields(title="Idea en cola dos"))
    assistant_mock.available = False
    improve_idea(store, assistant_mock, idea_id=idea_a["id"], owner_id="u_a",
                 instruction="Cuídame cuando vuelvas")

    assert run_refinement_queue(store, assistant_mock) == {
        "status": "UNAVAILABLE", "refined": 0, "failed": 0, "pending": 2,
    }
    assert assistant_mock.prompts == []
    assert store.versions_of(idea_a["id"]) == []
    assert store.versions_of(idea_b["id"]) == []
    assert store.get(idea_a["id"])["improvementRequest"] is not None


def test_the_queue_refines_the_manual_ideas_oldest_first(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    idea_a = create_idea(store, owner_id="u_a", origin="manual",
                         fields=_fields(title="Idea antigua"))
    idea_b = create_idea(store, owner_id="u_b", origin="manual",
                         fields=_fields(title="Idea reciente"))
    idea_c = create_idea(store, owner_id="u_c", origin="asistida",
                         fields=_fields(title="Idea asistida"))
    store.update(idea_a["id"], {"createdAt": "2026-01-01T00:00:00"})
    store.update(idea_b["id"], {"createdAt": "2026-01-02T00:00:00"})
    assistant_mock.respond = lambda prompt: _improved_json()

    emitted: list[dict] = []
    summary = run_refinement_queue(
        store, assistant_mock, emit=lambda payload: emitted.append(payload),
    )

    assert summary == {"status": "OK", "refined": 2, "failed": 0, "pending": 0}
    assert idea_a["title"] in assistant_mock.prompts[0], "the oldest idea goes first (RF-11)"
    assert idea_b["title"] in assistant_mock.prompts[1]
    for idea in (idea_a, idea_b):
        version = store.versions_of(idea["id"])[0]
        assert version["requestedBy"] == "refinement"
        assert version["status"] == "PENDIENTE"
        assert store.get(idea["id"])["reviewedByAI"] is True
    assert store.versions_of(idea_c["id"]) == [], "assisted ideas are out of the queue"
    assert [payload["id"] for payload in emitted] == [idea_a["id"], idea_b["id"]]

    again = run_refinement_queue(store, assistant_mock)
    assert again == {"status": "OK", "refined": 0, "failed": 0, "pending": 0}, \
        "a second pass is idempotent"


def test_the_queue_keeps_a_failed_idea_pending_and_retries_the_next_pass(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    idea_a = create_idea(store, owner_id="u_a", origin="manual",
                         fields=_fields(title="Idea que fallará"))
    idea_b = create_idea(store, owner_id="u_b", origin="manual",
                         fields=_fields(title="Idea exitosa"))
    store.update(idea_a["id"], {"createdAt": "2026-01-01T00:00:00"})
    store.update(idea_b["id"], {"createdAt": "2026-01-02T00:00:00"})

    def _fail_for_a(prompt: str) -> str:
        if idea_a["title"] in prompt:
            return "respuesta sin JSON"
        return _improved_json()

    assistant_mock.respond = _fail_for_a

    assert run_refinement_queue(store, assistant_mock) == {
        "status": "OK", "refined": 1, "failed": 1, "pending": 1,
    }
    assert store.versions_of(idea_b["id"]) != [], "case 6: the processed is kept"
    assert store.versions_of(idea_a["id"]) == [], "case 6: the failed stays pending"
    assert store.get(idea_a["id"])["state"] == "EN_DESARROLLO"

    assistant_mock.respond = lambda prompt: _improved_json()
    again = run_refinement_queue(store, assistant_mock)
    assert again == {"status": "OK", "refined": 1, "failed": 0, "pending": 0}
    assert store.versions_of(idea_a["id"])[0]["requestedBy"] == "refinement"


def test_the_queue_converts_the_stored_improvement_request(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    idea = create_idea(store, owner_id="u_req", origin="manual",
                       fields=_fields(title="Idea con solicitud guardada"))
    other = create_idea(store, owner_id="u_oth", origin="manual",
                        fields=_fields(title="Idea que espera en cola"))
    store.update(idea["id"], {"createdAt": "2026-01-01T00:00:00"})
    store.update(other["id"], {"createdAt": "2026-01-02T00:00:00"})
    assistant_mock.available = False
    improve_idea(store, assistant_mock, idea_id=idea["id"], owner_id="u_req",
                 instruction="Cuantifica el ahorro")

    assistant_mock.available = True
    assistant_mock.respond = lambda prompt: _improved_json(
        expectedBenefit="Ahorro de 200 horas mensuales cuantificado."
    )
    emitted: list[dict] = []

    summary = run_refinement_queue(
        store, assistant_mock, emit=lambda payload: emitted.append(payload),
    )

    # One assistant action per idea per pass: the conversion takes this pass,
    # the idea's own refinement is deferred to the next (no expiration).
    assert summary == {"status": "OK", "refined": 2, "failed": 0, "pending": 1}
    version = store.versions_of(idea["id"])[0]
    assert version["requestedBy"] == "improvement", "case 10 keeps the improvement"
    assert version["status"] == "PENDIENTE"
    assert "Cuantifica el ahorro" in assistant_mock.prompts[0], \
        "the stored instruction drives the conversion"
    payload = store.get(idea["id"])
    assert payload["improvementRequest"] is None, "the stored request is consumed"
    assert payload["reviewedByAI"] is True
    assert payload["generando"] is True, \
        "the improvement blocks manual editing until the version is decided (RF-9)"
    assert store.versions_of(other["id"])[0]["requestedBy"] == "refinement"
    assert [item["id"] for item in emitted] == [idea["id"], other["id"]]


def test_the_queue_retries_a_failed_conversion_and_later_refines_the_idea(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    idea = create_idea(store, owner_id="u_req", origin="manual",
                       fields=_fields(title="Idea con solicitud guardada"))
    assistant_mock.available = False
    improve_idea(store, assistant_mock, idea_id=idea["id"], owner_id="u_req",
                 instruction="Mejora el alcance")

    assistant_mock.available = True
    assistant_mock.respond = lambda prompt: "sin JSON en la respuesta"
    assert run_refinement_queue(store, assistant_mock) == {
        "status": "OK", "refined": 0, "failed": 1, "pending": 1,
    }
    assert store.get(idea["id"])["improvementRequest"] is not None, \
        "the request stays saved for the next pass"
    assert store.versions_of(idea["id"]) == []

    assistant_mock.respond = lambda prompt: _improved_json()
    assert run_refinement_queue(store, assistant_mock) == {
        "status": "OK", "refined": 1, "failed": 0, "pending": 1,
    }
    assert store.versions_of(idea["id"])[0]["requestedBy"] == "improvement"
    assert store.get(idea["id"])["improvementRequest"] is None

    # The conversion is not a refinement: one action per idea per pass, the
    # refinement follows and the queue converges.
    assert run_refinement_queue(store, assistant_mock) == {
        "status": "OK", "refined": 1, "failed": 0, "pending": 0,
    }
    assert [v["requestedBy"] for v in store.versions_of(idea["id"])] == [
        "improvement", "refinement",
    ]


def test_the_queue_converts_a_pending_request_of_an_assisted_idea(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    idea = create_idea(store, owner_id="u_asis", origin="asistida",
                       fields=_fields(title="Idea asistida con solicitud"))
    store.update(idea["id"], {"createdAt": "2026-01-01T00:00:00"})
    assistant_mock.available = False
    improve_idea(store, assistant_mock, idea_id=idea["id"], owner_id="u_asis",
                 instruction="Amplía los recursos")

    assistant_mock.available = True
    assistant_mock.respond = lambda prompt: _improved_json()

    assert run_refinement_queue(store, assistant_mock) == {
        "status": "OK", "refined": 1, "failed": 0, "pending": 0,
    }
    version = store.versions_of(idea["id"])[0]
    assert version["requestedBy"] == "improvement"
    assert "Amplía los recursos" in assistant_mock.prompts[0]


def test_a_pending_request_outside_en_desarrollo_is_ignored(
    store: IdeaStore, assistant_mock: AssistantMock
) -> None:
    idea = create_idea(store, owner_id="u_soli", origin="manual",
                       fields=_fields(title="Idea ya en publicación"))
    store.update(idea["id"], {"state": "SOLICITANDO_PUBLICACION", "improvementRequest": {
        "instruction": "Mejora tardía",
        "requestedBy": "u_soli",
        "requestedAt": "2026-01-01T00:00:00",
    }})

    assert run_refinement_queue(store, assistant_mock) == {
        "status": "OK", "refined": 0, "failed": 0, "pending": 0,
    }
    assert store.versions_of(idea["id"]) == []
    assert store.get(idea["id"])["improvementRequest"] is not None, "never touched"


# -- contracts sanity ---------------------------------------------------------------


def test_the_assistant_mock_and_client_satisfy_the_assistant_contract() -> None:
    from features.assistant.infrastructure.http_assistant_client import HttpAssistantClient
    from shared.contracts.assistant_client import AssistantClient

    mock = AssistantMock(available=False)
    real = HttpAssistantClient("http://localhost:8000", "test-model")
    assert isinstance(mock, AssistantClient)
    assert isinstance(real, AssistantClient)
