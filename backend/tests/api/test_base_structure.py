"""Backend base structure tests (T-001)."""

import pathlib
import sys

FEATURES = ["auth", "capture", "ideas", "assistant", "validation", "users", "notifications", "org"]
LAYERS = ["domain", "use_cases", "infrastructure", "routers"]

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _ensure_backend_on_path() -> None:
    root = str(BACKEND_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)


def test_directory_structure_exists() -> None:
    for feature in FEATURES:
        for layer in LAYERS:
            package = BACKEND_ROOT / "features" / feature / layer
            assert (package / "__init__.py").is_file(), f"Missing {package}/__init__.py"
    for package in [
        "app",
        "shared",
        "shared/config",
        "shared/exceptions",
        "shared/utils",
        "shared/contracts",
    ]:
        assert (BACKEND_ROOT / package / "__init__.py").is_file(), f"Missing {package}/__init__.py"


def test_app_fastapi_instance_and_health() -> None:
    _ensure_backend_on_path()
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_settings_reads_environment_variables(monkeypatch) -> None:
    _ensure_backend_on_path()
    from shared.config.settings import Settings

    # Engine-agnostic variables: the same keys point at any OpenAI-compatible
    # endpoint (a local server or an online provider).
    monkeypatch.setenv("INNOV_ASSISTANT_BASE_URL", "http://inference.internal:8000")
    monkeypatch.setenv("INNOV_ASSISTANT_MODEL", "test-model")
    monkeypatch.setenv("INNOV_ASSISTANT_TIMEOUT", "45")
    monkeypatch.setenv("INNOV_ASSISTANT_API_KEY", "sk-test")
    monkeypatch.setenv(
        "INNOV_ASSISTANT_CHAT_EXTRA", '{"chat_template_kwargs": {"enable_thinking": false}}'
    )
    settings = Settings()
    assert settings.assistant_base_url == "http://inference.internal:8000"
    assert settings.assistant_model == "test-model"
    assert settings.assistant_timeout == 45
    assert settings.assistant_api_key == "sk-test"
    assert settings.assistant_chat_extra == {"chat_template_kwargs": {"enable_thinking": False}}


def test_settings_chat_extra_is_none_when_unset_or_invalid(monkeypatch) -> None:
    _ensure_backend_on_path()
    import shared.config.settings as settings_module
    from shared.config.settings import Settings

    monkeypatch.setattr(settings_module, "_ENV_FILE_VALUES", {})
    monkeypatch.delenv("INNOV_ASSISTANT_CHAT_EXTRA", raising=False)
    assert Settings().assistant_chat_extra is None
    monkeypatch.setenv("INNOV_ASSISTANT_CHAT_EXTRA", "not-json")
    assert Settings().assistant_chat_extra is None
    monkeypatch.setenv("INNOV_ASSISTANT_CHAT_EXTRA", "[1, 2]")
    assert Settings().assistant_chat_extra is None


def test_settings_default_values(monkeypatch) -> None:
    _ensure_backend_on_path()
    import shared.config.settings as settings_module
    from shared.config.settings import Settings

    # The code defaults under test are independent of the local backend/.env.
    monkeypatch.setattr(settings_module, "_ENV_FILE_VALUES", {})
    settings = Settings()
    assert settings.assistant_timeout == 60
    assert settings.assistant_base_url.endswith(":8000")
    assert isinstance(settings.assistant_model, str)
    assert settings.assistant_api_key is None
