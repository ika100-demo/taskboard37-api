---
spec_id: 002-keep-tasks-in-postgres
shape: service-python
spec_hash: 35a4f6afe4b8
summary: Store tasks in the system's Postgres (psycopg 3, self-created schema) with 503 and DB-aware readiness
tasks:
  - id: t1
    title: Add psycopg and a test Postgres to the manifests
    files: [pyproject.toml, uv.lock, devbox.json, devbox.lock]
    covers: []
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Postgres-backed TaskStore, 503 on storage failure, database-aware /ready
    files: [src/taskboard37_api/db.py, src/taskboard37_api/tasks.py, src/taskboard37_api/main.py, docs/env-vars.md]
    covers: [AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6]
    parallel_safe: true
    depends_on: [t1]
    done: true
---

# Plan — 002 Keep tasks in Postgres

Design: [design.md](design.md). Two tasks: the manifests first (the acceptance tests import `psycopg` and start a Postgres from devbox's binaries), then one task for the store, the `503` mapping and `/ready`, because every criterion goes through HTTP and the store, the handlers and the probe only pass together.

ADR pending: the orchestrator creates `cplat adr add postgres-task-storage --decision "Tasks are stored in the system's Postgres through psycopg 3 with one connection per operation and a schema the service creates itself"` and fills it from design.md's Decisions (the architect run had no shell to call `cplat`).

## t1 — Add psycopg and a test Postgres to the manifests

**Files:** pyproject.toml, uv.lock, devbox.json, devbox.lock
**Covers:** none (prerequisite)
**Goal:** The runtime driver and a local Postgres for the test run are available, so the acceptance tests can import `psycopg` and start a throwaway cluster in `devbox run test`, locally and in CI.

**Implementation notes:**
- `pyproject.toml` `[project] dependencies`: add `"psycopg[binary]>=3.2"`. No psycopg_pool, no SQLAlchemy (design: one connection per operation).
- Refresh `uv.lock` through devbox (`devbox shell` / `devbox run test-fast` runs the init hook `uv sync`, which relocks); never `uv add` or `pip` directly.
- `devbox.json` `packages`: add `"postgresql@17"` (provides `initdb`, `pg_ctl`, `postgres`); do not touch the template's `scripts`. Let devbox update `devbox.lock`.
- Check: `devbox run quality` and `devbox run audit` are green; `initdb --version` works inside `devbox shell`.

**Done when:** `uv.lock` pins psycopg and psycopg-binary, `devbox run audit` passes, and the existing tests still pass.

## t2 — Postgres-backed TaskStore, 503 on storage failure, database-aware /ready

**Files:** src/taskboard37_api/db.py, src/taskboard37_api/tasks.py, src/taskboard37_api/main.py, docs/env-vars.md
**Covers:** AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6
**Goal:** Tasks are stored in and read from Postgres in insertion order, the service creates its table itself, a storage failure answers `503 {"detail": "Task storage unavailable"}` within 5 s without storing anything, and `/ready` follows the database while `/health` ignores it, exactly as design.md's Contract states.

**Implementation notes:**
- New `db.py`: `StorageUnavailable`, `conninfo_from_env()` (DATABASE_URL, `+driver` scheme normalised, empty means libpq's PG* vars), `connect()` context manager with `connect_timeout=2` and `options="-c statement_timeout=2000"` that turns `psycopg.OperationalError`/`InterfaceError` into `StorageUnavailable`, and `ensure_schema()` (advisory xact lock + the DDL of design.md "Data").
- `tasks.py`: keep `TaskCreate` and `Task` unchanged; replace the in-memory `TaskStore` with `TaskStore(conninfo)` offering `add`, `list`, `clear`, `ping`; no I/O in `__init__`; schema ensured once per instance under a lock, retried after a failure.
- `add`: generate `id` and `created_at` as in spec 001, insert in one transaction, return the `Task` built from those values. `list`: `ORDER BY seq`, map rows as in design.md (UUID to `str`, date `isoformat()`, `created_at` to UTC with the `%Y-%m-%dT%H:%M:%S.%fZ` format).
- `_store = TaskStore(conninfo_from_env())`, `get_task_store()` unchanged in shape; the app must import and `/health` must answer with no database configured.
- Handlers: catch `StorageUnavailable`, log `task_storage_unavailable` (exception class only, never the conninfo), raise `HTTPException(503, "Task storage unavailable")`. Validation (`422`) stays before any database access.
- `main.py`: `/ready` becomes `async`, takes `Depends(get_task_store)`, runs `asyncio.wait_for(asyncio.to_thread(store.ping), 1.0)`; `200 {"status": "ready"}`, else `503 {"status": "unavailable"}`. `/health` untouched.
- `docs/env-vars.md`: a "Database" section with `DATABASE_URL` and the `PG*` fallback, both injected by the system.
- Keep mypy strict and ruff clean; bandit must not flag the SQL (static statements, parameters bound by psycopg, never string formatting).

**Done when:** the acceptance tests for AC-002.1 to AC-002.6 pass, spec 001's tests pass against Postgres through the `task_store` fixture, and `devbox run ci` is green.
