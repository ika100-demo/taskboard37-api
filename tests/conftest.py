"""Shared pytest fixtures."""

from __future__ import annotations

import inspect
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from taskboard37_api.main import app


def free_port() -> int:
    """A TCP port on 127.0.0.1 nothing listens on right now."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def closed_port_url() -> str:
    """A conninfo whose connections are refused (nothing listens on its port)."""
    return f"postgresql://postgres@127.0.0.1:{free_port()}/postgres"


def make_store(conninfo: str) -> Any:
    """Build a Postgres-backed TaskStore; fails clearly while the store has no conninfo."""
    from taskboard37_api.tasks import TaskStore

    params = inspect.signature(TaskStore).parameters
    assert params, "TaskStore must take a Postgres conninfo (spec 002): it takes no argument"
    return TaskStore(conninfo)


class _MissingStore:
    """Stand-in for a TaskStore that cannot take a conninfo yet: every use fails."""

    def __init__(self, message: str) -> None:
        self._message = message

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(self._message)


@pytest.fixture(scope="session")
def postgres_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Conninfo of a real Postgres: TEST_DATABASE_URL, else a throwaway cluster.

    Fails (never skips) when neither is available, so a run cannot pass without
    the database.
    """
    external = os.environ.get("TEST_DATABASE_URL", "").strip()
    if external:
        yield external
        return

    data_dir = tmp_path_factory.mktemp("pgdata") / "cluster"
    # unix socket paths are length limited, so keep the socket directory short
    socket_dir = Path(tempfile.mkdtemp(prefix="pgs"))
    port = free_port()
    started = False
    try:
        subprocess.run(
            ["initdb", "-A", "trust", "-U", "postgres", "-D", str(data_dir)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                "pg_ctl",
                "start",
                "-w",
                "-t",
                "60",
                "-D",
                str(data_dir),
                "-l",
                str(data_dir.parent / "postgres.log"),
                "-o",
                f"-c listen_addresses=127.0.0.1 -p {port} -k {socket_dir}",
            ],
            check=True,
            capture_output=True,
        )
        started = True
        yield f"postgresql://postgres@127.0.0.1:{port}/postgres"
    finally:
        if started:
            subprocess.run(
                ["pg_ctl", "stop", "-m", "immediate", "-D", str(data_dir)],
                check=False,
                capture_output=True,
            )
        shutil.rmtree(socket_dir, ignore_errors=True)


@pytest.fixture()
def task_store(postgres_url: str) -> Iterator[object]:
    """A fresh, empty Postgres-backed task store wired into the app for one test."""
    from taskboard37_api.tasks import get_task_store

    try:
        store = make_store(postgres_url)
    except AssertionError as missing:
        # Keep the failure inside the test body (not in setup): the store is a stand-in
        # that fails with the same assertion as soon as the app or the test uses it.
        store = _MissingStore(str(missing))
    else:
        store.clear()
    app.dependency_overrides[get_task_store] = lambda: store
    try:
        yield store
    finally:
        app.dependency_overrides.pop(get_task_store, None)


@pytest.fixture()
def use_store() -> Iterator[Callable[[object], None]]:
    """Point the app at a given store; the override is removed on teardown."""
    from taskboard37_api.tasks import get_task_store

    def _use(store: object) -> None:
        app.dependency_overrides[get_task_store] = lambda: store

    try:
        yield _use
    finally:
        app.dependency_overrides.pop(get_task_store, None)


@pytest.fixture()
def empty_database_url(postgres_url: str) -> Iterator[str]:
    """Conninfo of a freshly created, empty database on the test cluster."""
    name = f"t_{os.urandom(8).hex()}"
    with psycopg.connect(postgres_url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    try:
        yield make_conninfo(postgres_url, dbname=name)
    finally:
        with psycopg.connect(postgres_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


class Forwarder:
    """A TCP forwarder in front of the test cluster that can refuse connections."""

    def __init__(self, target_host: str, target_port: int) -> None:
        self.port = free_port()
        self.url = f"postgresql://postgres@127.0.0.1:{self.port}/postgres"
        self._target = (target_host, target_port)
        self._listener: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._sockets: list[socket.socket] = []

    def open(self) -> None:
        if self._listener is not None:
            return
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", self.port))
        listener.listen(16)
        listener.settimeout(0.05)
        self._listener = listener
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._accept_loop, args=(listener, self._stop), daemon=True
        )
        self._thread.start()

    def close(self) -> None:
        """Refuse new connections and drop the existing ones."""
        listener, thread = self._listener, self._thread
        self._listener = None
        self._thread = None
        self._stop.set()
        if thread is not None:
            thread.join(timeout=2)
        if listener is not None:
            listener.close()
        with self._lock:
            sockets, self._sockets = self._sockets, []
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def _accept_loop(self, listener: socket.socket, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                client, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            try:
                upstream = socket.create_connection(self._target, timeout=5)
            except OSError:
                client.close()
                continue
            upstream.settimeout(None)
            client.settimeout(None)
            with self._lock:
                self._sockets.extend([client, upstream])
            for src, dst in ((client, upstream), (upstream, client)):
                threading.Thread(target=self._pump, args=(src, dst), daemon=True).start()

    @staticmethod
    def _pump(src: socket.socket, dst: socket.socket) -> None:
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for sock in (src, dst):
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


@pytest.fixture()
def pg_forwarder(postgres_url: str) -> Iterator[Forwarder]:
    """A forwarder to the test cluster, listening (open) at first."""
    params = psycopg.conninfo.conninfo_to_dict(postgres_url)
    host = params.get("host") or "127.0.0.1"
    if str(host).startswith("/"):
        host = "127.0.0.1"
    try:
        make_store(postgres_url).clear()  # no tasks left over from an earlier test
    except AssertionError:
        pass  # the store is not built yet: the test itself fails on it
    forwarder = Forwarder(str(host), int(params.get("port") or 5432))
    forwarder.open()
    try:
        yield forwarder
    finally:
        forwarder.close()
        time.sleep(0)


@pytest.fixture()
def client() -> TestClient:
    """A TestClient for the FastAPI application."""
    return TestClient(app)
