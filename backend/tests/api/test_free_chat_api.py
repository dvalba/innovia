"""Free-chat endpoint tests (T-091, RF-30; v2.6, D24).

Covers `POST /assistant/chat`: 200 `{"reply"}` with a live assistant for ANY
active session (no role guard — tested with an `especialista`), 401 without a
session, 422 for a malformed conversation (`details.problems`), 503 when the
assistant is down (RNF-1, case 32) and the company-context grounding (RF-22,
case 24). Nothing is persisted (D24): no capture conversation, idea or draft.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import deps as deps_module
from app.main import app as main_app
from features.auth.infrastructure.token_store import TokenStore
from features.capture.infrastructure.conversation_store import ConversationStore
from features.org.infrastructure.org_store import OrgStore
from shared.utils.password import hash_password
from tests.conftest import AssistantMock, InMemoryDirectory, InMemoryStore

USER = "u_luis"

REPLY = "Puedes explorar una idea de teletrabajo con jornada flexible."


@pytest.fixture()
def env():
    directory = InMemoryDirectory()
    directory.create({
        "id": USER,
        "username": "luis",
        "name": "Luis Ruiz",
        "area": "Operaciones",
        "contact": "luis.ruiz@innov-ia.local",
        # NOT a proponente and NOT an admin: proves the endpoint has no role
        # guard (RF-30: any active session).
        "roles": ["especialista"],
        "active": True,
        "passwordHash": hash_password("clave123"),
        "shouldChangePassword": False,
    })
    mock = AssistantMock()
    mock.respond = lambda prompt: REPLY
    token_store = TokenStore(InMemoryStore(), ttl_minutes=480, now_factory=datetime.now)
    conversation_store = ConversationStore(InMemoryStore())
    org_store = OrgStore(InMemoryStore())
    main_app.dependency_overrides[deps_module.get_user_directory] = lambda: directory
    main_app.dependency_overrides[deps_module.get_token_store] = lambda: token_store
    main_app.dependency_overrides[deps_module.get_assistant_client] = lambda: mock
    main_app.dependency_overrides[deps_module.get_conversation_store] = (
        lambda: conversation_store
    )
    main_app.dependency_overrides[deps_module.get_org_store] = lambda: org_store
    return SimpleNamespace(
        directory=directory, mock=mock, token_store=token_store,
        conversation_store=conversation_store, org_store=org_store,
    )


@pytest.fixture()
def api_client(env) -> TestClient:
    return TestClient(main_app)


def _headers(env, user_id: str) -> dict:
    session = env.token_store.issue(
        user_id, tuple(env.directory.get(user_id)["roles"]), now=datetime.now()
    )
    return {"Authorization": f"Bearer {session.token}"}


def _payload() -> dict:
    return {
        "messages": [
            {"author": "asistente", "text": "¿En qué puedo ayudarte?"},
            {"author": "usuario", "text": "Sugiere una idea de innovación."},
        ]
    }


# -- access --------------------------------------------------------------------


def test_chat_without_session_is_401(env, api_client: TestClient) -> None:
    assert api_client.post("/assistant/chat", json=_payload()).status_code == 401


# -- happy path: any active session (RF-30, no role guard) ----------------------


def test_chat_with_an_especialista_session_returns_the_reply(
    env, api_client: TestClient
) -> None:
    response = api_client.post("/assistant/chat", json=_payload(), headers=_headers(env, USER))

    assert response.status_code == 200
    assert response.json() == {"reply": "Puedes explorar una idea de teletrabajo con jornada flexible."}
    prompt = env.mock.prompts[0]
    # The conversation so far travels in the prompt, first to last.
    assert "¿En qué puedo ayudarte?" in prompt
    assert "Sugiere una idea de innovación." in prompt
    # RF-22 / case 24: no company context defined -> the notice is injected.
    assert "(sin contexto de empresa definido)" in prompt


def test_chat_is_grounded_on_the_company_context(
    env, api_client: TestClient
) -> None:
    env.org_store.put({
        "profile": {
            "name": "Acme Logística",
            "sector": "Logística",
            "description": "Transporte de mercancías.",
            "mission": "Optimizar la cadena de suministro.",
            "strategicObjectives": ["Digitalizar operaciones"],
        },
        "guideText": "Prioriza la eficiencia operativa.",
        "updatedAt": "2026-01-01T00:00:00",
    })

    response = api_client.post("/assistant/chat", json=_payload(), headers=_headers(env, USER))

    assert response.status_code == 200
    prompt = env.mock.prompts[0]
    assert "Acme Logística" in prompt
    assert "Prioriza la eficiencia operativa." in prompt
    assert "(sin contexto de empresa definido)" not in prompt


# -- validation: 422 (details.problems) -----------------------------------------


def test_chat_with_an_empty_conversation_is_422(env, api_client: TestClient) -> None:
    response = api_client.post(
        "/assistant/chat", json={"messages": []}, headers=_headers(env, USER)
    )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "INVALID_CHAT"
    assert body["error"]["details"]["problems"] == ["messages debe ser una lista no vacía."]
    assert env.mock.prompts == []


def test_chat_with_an_invalid_author_is_422(env, api_client: TestClient) -> None:
    response = api_client.post(
        "/assistant/chat",
        json={"messages": [{"author": "admin", "text": "Hola"}]},
        headers=_headers(env, USER),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_CHAT"
    assert env.mock.prompts == []


def test_chat_with_oversized_text_is_422(env, api_client: TestClient) -> None:
    response = api_client.post(
        "/assistant/chat",
        json={"messages": [{"author": "usuario", "text": "a" * 2001}]},
        headers=_headers(env, USER),
    )

    assert response.status_code == 422
    assert any(
        "supera los 2000 caracteres" in problem
        for problem in response.json()["error"]["details"]["problems"]
    )


# -- assistant down: 503 (RNF-1, case 32) ----------------------------------------


def test_chat_with_a_down_assistant_is_503(env, api_client: TestClient) -> None:
    env.mock.available = False

    response = api_client.post("/assistant/chat", json=_payload(), headers=_headers(env, USER))

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ASSISTANT_UNAVAILABLE"
    assert env.mock.prompts == []


# -- no persistence (D24) ---------------------------------------------------------


def test_chat_persists_nothing(env, api_client: TestClient) -> None:
    response = api_client.post("/assistant/chat", json=_payload(), headers=_headers(env, USER))

    assert response.status_code == 200
    # D24: no capture conversation, idea or draft is created by the chat.
    assert env.conversation_store.list() == []
    assert env.org_store.get() is None
