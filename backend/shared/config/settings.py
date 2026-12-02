"""Application settings: reads environment variables via the standard library (Constitution §6.1).

Precedence per variable (highest wins):
  1. the real process environment (`os.environ`),
  2. `backend/.env` when present (a minimal `KEY=VALUE` file: `#` comments, blank
     lines, optional quotes — no dependency),
  3. the built-in default.

The `.env` file keeps local deployment configuration (the LLM inference service
address/model, the admin seed, CORS) so the application runs on any machine
without exporting variables; the real environment (and the test
`monkeypatch`/subprocess envs) always wins over it.

The inference-service variables (`INNOV_ASSISTANT_*`) are engine-agnostic: they
point at any OpenAI-compatible endpoint (a local server or an online provider),
so switching model or engine never requires a code change.
"""

import json
import os
import pathlib

# `backend/.env` resolved from this file (…/shared/config/settings.py → backend/).
_ENV_FILE = pathlib.Path(__file__).resolve().parents[2] / ".env"


def _read_env_file(path: pathlib.Path) -> dict[str, str]:
    """Parses a minimal `KEY=VALUE` `.env` file into a dict (stdlib only)."""
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


_ENV_FILE_VALUES = _read_env_file(_ENV_FILE)


def _lookup(name: str) -> str | None:
    """The non-empty value of `name`: real environment first, then `.env`."""
    raw = os.environ.get(name)
    if raw is not None and raw.strip() != "":
        return raw
    file_raw = _ENV_FILE_VALUES.get(name)
    if file_raw is not None and file_raw.strip() != "":
        return file_raw
    return None


def _read_int(name: str, default: int) -> int:
    raw = _lookup(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _read_str(name: str, default: str) -> str:
    return _lookup(name) if _lookup(name) is not None else default


def _read_json(name: str) -> dict | None:
    """An optional JSON object from the environment (e.g. engine-specific
    chat-completion parameters); `None` when unset or not a JSON object."""
    raw = _lookup(name)
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


class Settings:
    """Typed configuration values.

    The no-argument constructor reads the environment (default: a local
    inference service at `http://localhost:8000`). Any field can be explicitly
    overridden for tests and initialization.
    """

    def __init__(
        self,
        assistant_base_url: str | None = None,
        assistant_model: str | None = None,
        assistant_timeout: int | None = None,
        assistant_api_key: str | None = None,
        assistant_chat_extra: dict | None = None,
        data_dir: str | None = None,
        cors_origins: list[str] | None = None,
        session_ttl_minutes: int | None = None,
        admin_username: str | None = None,
        admin_password: str | None = None,
        org_name: str | None = None,
        org_sector: str | None = None,
        org_description: str | None = None,
        org_mission: str | None = None,
        org_objectives: str | None = None,
    ) -> None:
        # Engine-agnostic inference-service configuration: any OpenAI-compatible
        # endpoint (local server or online provider). Switching model/engine is
        # a change here (or in `backend/.env`), never in code.
        self.assistant_base_url = assistant_base_url if assistant_base_url is not None else _read_str(
            "INNOV_ASSISTANT_BASE_URL", "http://localhost:8000"
        )
        self.assistant_model = assistant_model if assistant_model is not None else _read_str(
            "INNOV_ASSISTANT_MODEL", ""
        )
        self.assistant_timeout = assistant_timeout if assistant_timeout is not None else _read_int(
            "INNOV_ASSISTANT_TIMEOUT", 60
        )
        # Optional `Bearer` token, only needed by online providers.
        self.assistant_api_key = assistant_api_key if assistant_api_key is not None else _lookup(
            "INNOV_ASSISTANT_API_KEY"
        )
        # Optional engine-specific chat-completion parameters (a JSON object),
        # e.g. vLLM's `{"chat_template_kwargs": {"enable_thinking": false}}`.
        self.assistant_chat_extra = assistant_chat_extra if assistant_chat_extra is not None else _read_json(
            "INNOV_ASSISTANT_CHAT_EXTRA"
        )
        self.data_dir = pathlib.Path(data_dir) if data_dir is not None else pathlib.Path(
            _read_str("INNOV_DATA_DIR", "data")
        )
        if cors_origins is not None:
            self.cors_origins = cors_origins
        else:
            raw = _read_str("CORS_ORIGINS", "")
            self.cors_origins = [o.strip() for o in raw.split(",") if o.strip()]
        self.session_ttl_minutes = session_ttl_minutes if session_ttl_minutes is not None else _read_int(
            "INNOV_SESSION_TTL_MINUTES", 480
        )
        self.admin_username = admin_username if admin_username is not None else _read_str("INNOV_ADMIN_USERNAME", "admin")
        # Optional: only used at first initialization (plan T-011). Unlike the
        # others it has no default — when unset the seed is a no-op.
        self.admin_password = admin_password if admin_password is not None else _lookup("INNOV_ADMIN_PASSWORD")
        # Organization profile (knowledge source for the per-turn quick
        # options, decision D7 replacement). Seed values: only read at first
        # initialization — when none is set the profile starts empty and the
        # administrator fills it in through the panel.
        self.org_name = org_name if org_name is not None else _read_str("INNOV_ORG_NAME", "")
        self.org_sector = org_sector if org_sector is not None else _read_str("INNOV_ORG_SECTOR", "")
        self.org_description = org_description if org_description is not None else _read_str(
            "INNOV_ORG_DESCRIPTION", ""
        )
        self.org_mission = org_mission if org_mission is not None else _read_str("INNOV_ORG_MISSION", "")
        raw_objectives = org_objectives if org_objectives is not None else _lookup("INNOV_ORG_OBJECTIVES")
        self.org_objectives = [
            objective.strip() for objective in (raw_objectives or "").split(",") if objective.strip()
        ]


settings = Settings()
