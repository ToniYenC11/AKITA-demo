"""
config.py — Runtime configuration resolved from the environment.
Centralises settings that differ between a developer machine and a deployed
node. Secrets are read from the environment, never from source or pyproject.

Usage:
    from akita.config import get_dsn
"""

from __future__ import annotations
from urllib.parse import quote_plus

import os

DSN_ENV_VAR = "AKITA_DSN"
REQUIRED_PARTS = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")

DEFAULT_HOST = "localhost"
DEFAULT_PORT = "5432"


def get_dsn() -> str:
    """Return the Postgres connection string.

    Prefers AKITA_DSN when set, so a deployed node can point at a managed
    database without the component variables. Otherwise assembles the DSN from
    the same POSTGRES_* variables that configure the local container, keeping
    one source of truth for the credentials.

    Returns:
        A libpq connection string.

    Raises:
        RuntimeError: If neither AKITA_DSN nor the required parts are set.
            The message names the missing variables but never their values.
    """
    dsn = os.environ.get(DSN_ENV_VAR)
    if dsn:
        return dsn

    missing = [name for name in REQUIRED_PARTS if not os.environ.get(name)]
    if missing:
        raise RuntimeError(
            f"Database not configured. Set {DSN_ENV_VAR}, or these: {', '.join(missing)}. "
            "Copy .env.example to .env and fill it in."
        )

    user = quote_plus(os.environ["POSTGRES_USER"])
    password = quote_plus(os.environ["POSTGRES_PASSWORD"])
    database = os.environ["POSTGRES_DB"]
    host = os.environ.get("POSTGRES_HOST", DEFAULT_HOST)
    port = os.environ.get("POSTGRES_PORT", DEFAULT_PORT)

    return f"postgresql://{user}:{password}@{host}:{port}/{database}"