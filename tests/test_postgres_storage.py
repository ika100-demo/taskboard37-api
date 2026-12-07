"""Acceptance tests for spec 002: keep tasks in Postgres."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from fastapi.testclient import TestClient

from tests.conftest import closed_port_url, make_store

UNAVAILABLE = {"detail": "Task storage unavailable"}


def _create(client: TestClient, title: str, due_date: str | None = None) -> dict:
    response = client.post("/tasks", json={"title": title, "due_date": due_date})
    assert response.status_code == 201
    return response.json()


def _list(client: TestClient) -> list[dict]:
    response = client.get("/tasks")
    assert response.status_code == 200
    return response.json()


def test_tasks_survive_restart_in_order(client, task_store, postgres_url, use_store):  # AC-002.1
    created = [
        _create(client, "A", "2027-01-01"),
        _create(client, "B"),
        _create(client, "C", "2027-03-03"),
    ]
    use_store(make_store(postgres_url))  # a restarted / replaced process
    assert _list(client) == created


def test_back_to_back_tasks_keep_order(client, task_store, postgres_url, use_store):  # AC-002.1
    created = [_create(client, f"task {i}") for i in range(15)]
    use_store(make_store(postgres_url))
    listed = _list(client)
    assert listed == created
    assert [t["title"] for t in listed] == [f"task {i}" for i in range(15)]


def test_no_task_stored_lists_empty(client, task_store, postgres_url, use_store):  # AC-002.1
    assert _list(client) == []
    use_store(make_store(postgres_url))
    assert _list(client) == []


def test_creates_storage_in_empty_database(client, empty_database_url, use_store):  # AC-002.2
    use_store(make_store(empty_database_url))
    assert _list(client) == []
    created = _create(client, "  First  ", "2027-05-05")
    assert created["title"] == "First"
    assert created["due_date"] == "2027-05-05"
    assert _list(client) == [created]
    assert client.post("/tasks", json={"title": ""}).status_code == 422
    assert client.post("/tasks", json={"title": "x", "due_date": "2027-02-30"}).status_code == 422
    assert _list(client) == [created]


def test_storage_created_on_first_write(client, empty_database_url, use_store):  # AC-002.2
    use_store(make_store(empty_database_url))
    created = _create(client, "Written first")
    assert _list(client) == [created]


def test_two_instances_share_tasks(client, task_store, postgres_url, use_store):  # AC-002.3
    instances = [make_store(postgres_url), make_store(postgres_url)]
    use_store(instances[0])
    created = _create(client, "shared")
    for i in range(10):
        use_store(instances[i % 2])
        assert created in _list(client)


def test_unreachable_database_gives_503_on_post(client, use_store):  # AC-002.4
    use_store(make_store(closed_port_url()))
    started = time.monotonic()
    response = client.post("/tasks", json={"title": "Buy milk"})
    assert time.monotonic() - started < 5
    assert response.status_code == 503
    assert response.json() == UNAVAILABLE


def test_unreachable_database_gives_503_on_get(client, use_store):  # AC-002.4
    use_store(make_store(closed_port_url()))
    started = time.monotonic()
    response = client.get("/tasks")
    assert time.monotonic() - started < 5
    assert response.status_code == 503
    assert response.json() == UNAVAILABLE


def test_unreachable_database_ready_503_health_200(client, use_store):  # AC-002.4
    use_store(make_store(closed_port_url()))
    assert client.get("/ready").status_code == 503
    assert client.get("/health").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}


def test_reachable_database_ready_200(client, task_store):  # AC-002.4
    task_store.ping()  # the database answers
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_down_at_start_then_up_no_restart(client, pg_forwarder, use_store):  # AC-002.5
    pg_forwarder.close()
    store = make_store(pg_forwarder.url)  # the process starts while the database is down
    use_store(store)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 503
    assert client.get("/health").status_code == 200

    pg_forwarder.open()  # the database becomes reachable, same store object
    assert client.get("/ready").status_code == 200
    created = _create(client, "after the outage")
    assert created in _list(client)


_START_CHILD = """
import json, sys
from fastapi.testclient import TestClient
from taskboard37_api.main import app

with TestClient(app) as c:  # real startup, default store from DATABASE_URL, no override
    print(json.dumps([c.get("/health").status_code, c.get("/ready").status_code]), flush=True)
    sys.stdin.readline()
    ready = c.get("/ready").status_code
    created = c.post("/tasks", json={"title": "after"}).status_code
    titles = [t["title"] for t in c.get("/tasks").json()]
    print(json.dumps([ready, created, titles]), flush=True)
"""


def test_real_startup_with_unreachable_database_url(pg_forwarder):  # AC-002.5
    pg_forwarder.close()
    env = {**os.environ, "DATABASE_URL": pg_forwarder.url}
    child = subprocess.Popen(
        [sys.executable, "-c", _START_CHILD],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        line = child.stdout.readline()
        assert line, "the process must start and keep running with the database down"
        health, ready = json.loads(line)
        assert health == 200
        assert ready == 503

        pg_forwarder.open()  # the database becomes reachable, no restart
        child.stdin.write("go\n")
        child.stdin.flush()
        line = child.stdout.readline()
        assert line, "the process must keep running"
        ready, created, titles = json.loads(line)
        assert ready == 200
        assert created == 201
        assert titles == ["after"]
    finally:
        child.kill()
        child.wait()


def test_failed_create_is_not_stored(client, pg_forwarder, use_store):  # AC-002.6
    store = make_store(pg_forwarder.url)
    use_store(store)
    store.clear()
    kept = _create(client, "kept")

    pg_forwarder.close()
    response = client.post("/tasks", json={"title": "lost", "due_date": "2027-01-01"})
    assert response.status_code == 503
    assert response.json() == UNAVAILABLE

    pg_forwarder.open()
    listed = _list(client)
    assert listed == [kept]
    assert "lost" not in [t["title"] for t in listed]
