"""Tasks: models, Postgres-backed store and router."""

from __future__ import annotations

import re
import threading
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

import psycopg
import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictStr, StringConstraints, field_validator

from .db import StorageUnavailable, connect, conninfo_from_env, ensure_schema

logger = structlog.get_logger()

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class TaskCreate(BaseModel):
    """Request body for creating a task; unknown fields are ignored."""

    title: Annotated[
        StrictStr,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    due_date: str | None = None

    @field_validator("due_date", mode="before")
    @classmethod
    def _check_due_date(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("due_date must be a string in YYYY-MM-DD format")
        if not _DATE_RE.fullmatch(value):
            raise ValueError("due_date must match YYYY-MM-DD")
        date.fromisoformat(value)  # raises ValueError for impossible dates
        return value


class Task(BaseModel):
    """A stored task."""

    id: str
    title: str
    due_date: str | None
    created_at: str


_TS_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


class TaskStore:
    """Postgres-backed task storage in insertion order (one connection per operation)."""

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo
        self._schema_ready = False
        self._lock = threading.Lock()

    def _ensure(self, conn: psycopg.Connection[tuple[Any, ...]]) -> None:
        with self._lock:
            if not self._schema_ready:
                ensure_schema(conn)
                self._schema_ready = True

    def add(self, data: TaskCreate) -> Task:
        task_id = uuid.uuid4()
        created = datetime.now(UTC)
        with connect(self._conninfo) as conn:
            self._ensure(conn)
            conn.execute(
                "INSERT INTO tasks (id, title, due_date, created_at) VALUES (%s, %s, %s, %s)",
                (
                    task_id,
                    data.title,
                    date.fromisoformat(data.due_date) if data.due_date else None,
                    created,
                ),
            )
        return Task(
            id=str(task_id),
            title=data.title,
            due_date=data.due_date,
            created_at=created.strftime(_TS_FORMAT),
        )

    def list(self) -> list[Task]:
        with connect(self._conninfo) as conn:
            self._ensure(conn)
            rows = conn.execute(
                "SELECT id, title, due_date, created_at FROM tasks ORDER BY seq"
            ).fetchall()
        return [
            Task(
                id=str(row[0]),
                title=row[1],
                due_date=row[2].isoformat() if row[2] is not None else None,
                created_at=row[3].astimezone(UTC).strftime(_TS_FORMAT),
            )
            for row in rows
        ]

    def clear(self) -> None:
        with connect(self._conninfo) as conn:
            self._ensure(conn)
            conn.execute("DELETE FROM tasks")

    def ping(self) -> None:
        with connect(self._conninfo) as conn:
            self._ensure(conn)
            conn.execute("SELECT 1")


_store = TaskStore(conninfo_from_env())


def get_task_store() -> TaskStore:
    return _store


router = APIRouter()


def _unavailable(exc: StorageUnavailable) -> HTTPException:
    cause = exc.__cause__
    logger.warning(
        "task_storage_unavailable", error=type(cause).__name__ if cause else type(exc).__name__
    )
    return HTTPException(status_code=503, detail="Task storage unavailable")


@router.post("/tasks", status_code=201, response_model=Task)
def create_task(body: TaskCreate, store: Annotated[TaskStore, Depends(get_task_store)]) -> Task:
    try:
        task = store.add(body)
    except StorageUnavailable as exc:
        raise _unavailable(exc) from exc
    logger.info("task_created", task_id=task.id)
    return task


@router.get("/tasks", response_model=list[Task])
def list_tasks(store: Annotated[TaskStore, Depends(get_task_store)]) -> list[Task]:
    try:
        return store.list()
    except StorageUnavailable as exc:
        raise _unavailable(exc) from exc
