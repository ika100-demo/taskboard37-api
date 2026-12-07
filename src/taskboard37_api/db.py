"""Postgres access: connection string from env, short-lived connections, schema."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, LiteralString

import psycopg

_SCHEMA_LOCK_KEY = 7002002002  # fixed bigint for pg_advisory_xact_lock

_DDL: LiteralString = """
CREATE TABLE IF NOT EXISTS tasks (
    seq        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id         UUID        NOT NULL UNIQUE,
    title      TEXT        NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    due_date   DATE        NULL,
    created_at TIMESTAMPTZ NOT NULL
)
"""

_SCHEME_RE = re.compile(r"^(postgres(?:ql)?)\+[A-Za-z0-9_]+://")


class StorageUnavailable(Exception):  # noqa: N818  (name fixed by the design)
    """The task storage cannot be reached or did not answer in time."""


def conninfo_from_env() -> str:
    """DATABASE_URL (driver suffix dropped); empty means libpq reads the PG* variables."""
    url = os.environ.get("DATABASE_URL", "").strip()
    return _SCHEME_RE.sub("postgresql://", url)


@contextmanager
def connect(conninfo: str) -> Iterator[psycopg.Connection[tuple[Any, ...]]]:
    """Open one short-lived connection; commit on success, close always."""
    try:
        with psycopg.connect(
            conninfo, connect_timeout=2, options="-c statement_timeout=2000"
        ) as conn:
            yield conn
    except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
        raise StorageUnavailable from exc


def ensure_schema(conn: psycopg.Connection[tuple[Any, ...]]) -> None:
    """Create the tasks table if missing; serialised across instances."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK_KEY,))
        conn.execute(_DDL)
