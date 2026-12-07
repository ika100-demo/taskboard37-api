"""Shared pytest fixtures."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from taskboard37_api.main import app


@pytest.fixture()
def task_store() -> Iterator[object]:
    """A fresh, empty task store wired into the app for one test (spec 001)."""
    from taskboard37_api.tasks import TaskStore, get_task_store

    store = TaskStore()
    app.dependency_overrides[get_task_store] = lambda: store
    try:
        yield store
    finally:
        app.dependency_overrides.pop(get_task_store, None)


@pytest.fixture()
def client() -> TestClient:
    """A TestClient for the FastAPI application."""
    return TestClient(app)
