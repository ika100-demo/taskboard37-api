"""In-memory tasks: models, store and router."""

from __future__ import annotations

import re
import threading
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends
from pydantic import BaseModel, StrictStr, StringConstraints, field_validator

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


class TaskStore:
    """Process-local, thread-safe task list in creation order."""

    def __init__(self) -> None:
        self._tasks: list[Task] = []
        self._lock = threading.Lock()

    def add(self, data: TaskCreate) -> Task:
        task = Task(
            id=str(uuid.uuid4()),
            title=data.title,
            due_date=data.due_date,
            created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        )
        with self._lock:
            self._tasks.append(task)
        return task

    def list(self) -> list[Task]:
        with self._lock:
            return self._tasks.copy()

    def clear(self) -> None:
        with self._lock:
            self._tasks.clear()


_store = TaskStore()


def get_task_store() -> TaskStore:
    return _store


router = APIRouter()


@router.post("/tasks", status_code=201, response_model=Task)
def create_task(body: TaskCreate, store: Annotated[TaskStore, Depends(get_task_store)]) -> Task:
    task = store.add(body)
    logger.info("task_created", task_id=task.id)
    return task


@router.get("/tasks", response_model=list[Task])
def list_tasks(store: Annotated[TaskStore, Depends(get_task_store)]) -> list[Task]:
    return store.list()
