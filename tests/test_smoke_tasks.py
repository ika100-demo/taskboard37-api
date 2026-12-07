"""Smoke tests for spec 001 (AC-001.1, AC-001.5): reach the service only via SMOKE_BASE_URL."""

from __future__ import annotations

import json
import urllib.request
import uuid

import pytest


def _request(base: str, method: str, body: dict | None = None) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base + "/tasks",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        return response.status, json.load(response)


@pytest.mark.smoke
def test_smoke_list_tasks_returns_array(smoke_base_url: str) -> None:  # AC-001.5
    status, body = _request(smoke_base_url, "GET")
    assert status == 200
    assert isinstance(body, list)


@pytest.mark.smoke
@pytest.mark.writes
def test_smoke_create_task(smoke_base_url: str) -> None:  # AC-001.1
    title = f"smoke-{uuid.uuid4()}"
    status, task = _request(smoke_base_url, "POST", {"title": title, "due_date": "2027-01-15"})
    assert status == 201
    assert task["title"] == title
    assert task["due_date"] == "2027-01-15"
    assert str(uuid.UUID(task["id"])) == task["id"]
    assert task["created_at"].endswith("Z")
    _, listed = _request(smoke_base_url, "GET")
    assert task in listed


@pytest.mark.smoke
@pytest.mark.writes
def test_smoke_list_keeps_creation_order(smoke_base_url: str) -> None:  # AC-001.5
    created = []
    for _ in range(3):
        status, task = _request(smoke_base_url, "POST", {"title": f"smoke-{uuid.uuid4()}"})
        assert status == 201
        created.append(task)
    status, listed = _request(smoke_base_url, "GET")
    assert status == 200
    ids = [t["id"] for t in listed]
    positions = [ids.index(t["id"]) for t in created]
    assert positions == sorted(positions)
    by_id = {t["id"]: t for t in listed}
    for task in created:
        assert by_id[task["id"]] == task
