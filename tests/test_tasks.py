"""Acceptance tests for spec 001: create and list tasks in memory."""

from __future__ import annotations

import re
import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

TASK_FIELDS = {"id", "title", "due_date", "created_at"}


def _locs(response) -> list[list]:
    return [item["loc"] for item in response.json()["detail"]]


def _list(client: TestClient) -> list[dict]:
    response = client.get("/tasks")
    assert response.status_code == 200
    return response.json()


def test_create_task_returns_201_with_task(client, task_store):  # AC-001.1
    response = client.post("/tasks", json={"title": "Buy milk", "due_date": "2027-01-15"})
    assert response.status_code == 201
    body = response.json()
    assert set(body) == TASK_FIELDS
    assert str(uuid.UUID(body["id"])) == body["id"]
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2027-01-15"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z", body["created_at"])
    datetime.fromisoformat(body["created_at"].replace("Z", "+00:00"))


def test_create_task_ignores_client_id(client, task_store):  # AC-001.1
    forced = str(uuid.uuid4())
    response = client.post("/tasks", json={"title": "x", "id": forced, "created_at": "2000-01-01"})
    assert response.status_code == 201
    assert response.json()["id"] != forced
    assert not response.json()["created_at"].startswith("2000")


@pytest.mark.parametrize("payload", [{"title": "No date"}, {"title": "No date", "due_date": None}])
def test_create_without_due_date(client, task_store, payload):  # AC-001.2
    response = client.post("/tasks", json=payload)
    assert response.status_code == 201
    assert response.json()["due_date"] is None


BAD_TITLES = [
    pytest.param({}, id="missing"),
    pytest.param({"title": 123}, id="number"),
    pytest.param({"title": True}, id="boolean"),
    pytest.param({"title": None}, id="null"),
    pytest.param({"title": ["a"]}, id="array"),
    pytest.param({"title": ""}, id="empty"),
    pytest.param({"title": "   \t "}, id="whitespace"),
    pytest.param({"title": "a" * 201}, id="201-chars"),
    pytest.param({"title": "  " + "a" * 201 + "  "}, id="201-chars-padded"),
]


@pytest.mark.parametrize("payload", BAD_TITLES)
def test_invalid_title_is_422_and_not_stored(client, task_store, payload):  # AC-001.3
    response = client.post("/tasks", json=payload)
    assert response.status_code == 422
    assert ["body", "title"] in _locs(response)
    assert _list(client) == []


def test_title_of_200_chars_after_trim_is_accepted(client, task_store):  # AC-001.3
    response = client.post("/tasks", json={"title": " " + "a" * 200 + " "})
    assert response.status_code == 201
    assert response.json()["title"] == "a" * 200


BAD_DATES = [
    "15.01.2027",
    "2027-02-30",
    "2027-01-15T10:00:00",
    "2027-01-15T00:00:00",
    "",
    1736899200,
]


@pytest.mark.parametrize("due_date", BAD_DATES)
def test_invalid_due_date_is_422_and_not_stored(client, task_store, due_date):  # AC-001.4
    response = client.post("/tasks", json={"title": "Buy milk", "due_date": due_date})
    assert response.status_code == 422
    assert ["body", "due_date"] in _locs(response)
    assert _list(client) == []


def test_list_returns_tasks_in_creation_order(client, task_store):  # AC-001.5
    created = []
    for title, due in [("A", "2027-01-01"), ("B", None), ("C", "2027-03-03")]:
        response = client.post("/tasks", json={"title": title, "due_date": due})
        assert response.status_code == 201
        created.append(response.json())
    response = client.get("/tasks")
    assert response.status_code == 200
    assert response.json() == created
    assert [t["title"] for t in response.json()] == ["A", "B", "C"]


def test_list_is_empty_when_nothing_created(client, task_store):  # AC-001.6
    response = client.get("/tasks")
    assert response.status_code == 200
    assert response.json() == []


def test_title_is_trimmed(client, task_store):  # AC-001.7
    response = client.post("/tasks", json={"title": "  Buy milk  "})
    assert response.status_code == 201
    assert response.json()["title"] == "Buy milk"
    assert _list(client)[0]["title"] == "Buy milk"
