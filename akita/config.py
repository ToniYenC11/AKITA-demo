"""
config.py — Runtime configuration resolved from the environment.
Centralises settings that differ between a developer machine and a deployed
node. Secrets are read from the environment, never from source or pyproject.

Usage:
    from akita.config import get_dsn, get_generation_settings
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import quote_plus

DSN_ENV_VAR = "AKITA_DSN"
DATABASE_VAR = "POSTGRES_DB"
TEST_DATABASE_VAR = "POSTGRES_TEST_DB"
SERVER_PARTS = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST", "POSTGRES_PORT")


def get_dsn(database_var: str = DATABASE_VAR) -> str:
    """Return the Postgres connection string.

    Prefers AKITA_DSN when set, so a deployed node can point at a managed
    database without the component variables. Otherwise assembles the DSN from
    the same POSTGRES_* variables that configure the local container, keeping
    one source of truth for the credentials. AKITA_DSN applies only to the
    main database, so a test run can never fall through to it.

    Args:
        database_var: Variable that names the database.

    Returns:
        A libpq connection string.

    Raises:
        RuntimeError: If neither AKITA_DSN nor the required parts are set.
            The message names the missing variables but never their values.
    """
    dsn = os.environ.get(DSN_ENV_VAR)
    if dsn and database_var == DATABASE_VAR:
        return dsn

    required = (*SERVER_PARTS, database_var)
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError(
            f"Database not configured. Set these: {', '.join(missing)}. "
            "Copy .env.example to .env and fill it in."
        )

    user = quote_plus(os.environ["POSTGRES_USER"])
    password = quote_plus(os.environ["POSTGRES_PASSWORD"])
    host = os.environ["POSTGRES_HOST"]
    port = os.environ["POSTGRES_PORT"]
    database = os.environ[database_var]

    return f"postgresql://{user}:{password}@{host}:{port}/{database}"

OLLAMA_URL_VAR = "OLLAMA_URL"
GENERATION_MODEL_VAR = "GENERATION_MODEL_ID"


@dataclass(frozen=True)
class GenerationSettings:
    """Where and with which model to generate."""

    url: str
    model: str


def get_generation_settings() -> GenerationSettings:
    """Return the generation server settings.

    Read at call time, not import time, so that a caller's load_dotenv()
    always takes effect.

    Raises:
        RuntimeError: If a variable is not set.
    """
    required = (OLLAMA_URL_VAR, GENERATION_MODEL_VAR)
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError(
            f"Generation not configured. Set these: {', '.join(missing)}. "
            "Copy .env.example to .env and fill it in."
        )
    return GenerationSettings(
        url=os.environ[OLLAMA_URL_VAR].rstrip("/"),
        model=os.environ[GENERATION_MODEL_VAR],
    )
