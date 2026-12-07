# Design — 002 Keep tasks in Postgres

## Decisions

- Tasks live in one Postgres table `tasks` of the database the system injects (`DATABASE_URL`, falling back to libpq's `PG*` variables when `DATABASE_URL` is unset). No other env var and no new secret (spec "Notes for this repo"). ADR pending: `postgres-task-storage` (see the plan's preamble; to be created with `cplat adr add`).
- Driver: **psycopg 3** (`psycopg[binary]`, sync API). The handlers stay sync `def` endpoints in FastAPI's thread pool, so a sync driver fits without rewriting them as async; the binary wheel bundles libpq, so the `python:3.12-slim` image needs no change. No ORM: one table and three statements do not justify SQLAlchemy.
- **One short-lived connection per operation, no pool.** `psycopg.connect(conninfo, connect_timeout=2, options="-c statement_timeout=2000")` per call. A pool (psycopg_pool) reconnects in the background with exponential backoff, which makes "ready again once the database is back" (AC-002.5) slow and timing-dependent; a fresh connection per request recovers on the very next request and keeps the process stateless. The cost (a few ms per request) is acceptable at this service's load; pooling is a later, measured change behind the same `TaskStore`.
- **The service creates its schema itself, lazily and idempotently** (AC-002.2): before its first successful operation a `TaskStore` runs the DDL below in one transaction under `pg_advisory_xact_lock`, so two replicas starting together never race on `CREATE TABLE IF NOT EXISTS`. It is not run at import or startup, because the database may be down then (AC-002.5); a failed attempt leaves the "schema ready" flag false and is retried on the next operation. No migration tool for one table: the first schema change after this one introduces it in its own spec.
- **Order is a database sequence, not the timestamp** (AC-002.1 "also for tasks created in the same instant", AC-002.3): `seq BIGINT GENERATED ALWAYS AS IDENTITY`; `GET /tasks` orders by `seq`. `created_at` is still generated in Python exactly as in spec 001 and stored as `timestamptz` (microsecond precision, so the value read back equals the value returned on create).
- **Storage failures are one exception, mapped to one answer.** `db.py` turns `psycopg.OperationalError` and `psycopg.InterfaceError` (refused, timed out, connection lost, statement timeout = `QueryCanceled`) into `StorageUnavailable`; the handlers turn that into `HTTPException(503, "Task storage unavailable")`, whose body is exactly `{"detail": "Task storage unavailable"}` (AC-002.4). Other `psycopg.Error`s are bugs and stay `500`. The create runs in one transaction, so any failure before commit stores nothing (AC-002.6).
- **Time bounds** (AC-002.4): worst case for a request is connect 2 s + statement 2 s, under the 5 s limit. psycopg, like libpq, treats a `connect_timeout` below 2 s as 2 s, so `/ready` enforces its 1 s limit around the check instead: `await asyncio.wait_for(asyncio.to_thread(store.ping), timeout=1.0)`; a timeout or `StorageUnavailable` gives `503`. The abandoned thread ends by itself within 2 s.
- `/health` never touches the store. `/ready` gets the store through `Depends(get_task_store)` like the handlers, so tests point both at the same database.
- The connection string is never logged (it carries the password). A storage failure logs one `task_storage_unavailable` warning with the exception class name only.
- `TaskStore` keeps spec 001's seam: `add`, `list`, `clear` behind `get_task_store` (spec note followed). It gains a constructor argument (the conninfo) and a `ping()` for readiness; the in-memory implementation is removed, since nothing may serve tasks from process memory any more (AC-002.3).
- Tests run against a real Postgres from devbox's `postgresql` package (added to `devbox.json` packages, which template updates keep; only the template's recipes are overwritten), so `devbox run test` works the same locally and in CI with no change to the platform-owned `ci.yml`.

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard37_api/db.py` | conninfo from env, `connect()`, error translation to `StorageUnavailable`, `ensure_schema()` | new |
| `src/taskboard37_api/tasks.py` | `TaskCreate`, `Task` (unchanged); Postgres-backed `TaskStore`; `get_task_store`; router with the `503` mapping | changed |
| `src/taskboard37_api/main.py` | `/ready` checks the store with a 1 s limit | changed |
| `docs/env-vars.md` | documents `DATABASE_URL` and the `PG*` fallback | changed |

Public interface (signatures only):

```python
# db.py
class StorageUnavailable(Exception): ...

def conninfo_from_env() -> str:
    # DATABASE_URL stripped; a "postgresql+<driver>://" or "postgres+<driver>://" scheme is rewritten to
    # "postgresql://"; unset or empty -> "" (libpq then reads PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD)

@contextmanager
def connect(conninfo: str) -> Iterator[psycopg.Connection[tuple[Any, ...]]]:
    # psycopg.connect(conninfo, connect_timeout=2, options="-c statement_timeout=2000");
    # OperationalError / InterfaceError (on connect or inside the block) -> raise StorageUnavailable from it;
    # always closes the connection

def ensure_schema(conn: psycopg.Connection[tuple[Any, ...]]) -> None:
    # in one transaction: SELECT pg_advisory_xact_lock(<fixed bigint>); then the DDL under "Data"

# tasks.py
class TaskStore:
    def __init__(self, conninfo: str) -> None: ...   # no I/O; _schema_ready = False, a threading.Lock for the flag
    def add(self, data: TaskCreate) -> Task: ...      # id=uuid4, created_at=now(UTC); INSERT in one transaction
    def list(self) -> list[Task]: ...                 # SELECT ... ORDER BY seq
    def clear(self) -> None: ...                      # DELETE FROM tasks (tests)
    def ping(self) -> None: ...                       # connect + ensure schema + SELECT 1; raises StorageUnavailable
    # every method: with connect(conninfo) as conn: ensure schema once (flag), then its statement

_store = TaskStore(conninfo_from_env())   # created at import, connects only when used
def get_task_store() -> TaskStore: ...    # returns _store; tests override it

# handlers: except StorageUnavailable -> raise HTTPException(status_code=503, detail="Task storage unavailable")

# main.py
@app.get("/ready", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
async def ready(store: Annotated[TaskStore, Depends(get_task_store)]) -> HealthResponse | JSONResponse: ...
    # 200 {"status": "ready"}; on StorageUnavailable or TimeoutError after 1.0 s: 503 {"status": "unavailable"}
```

Mapping a row to `Task`: `id=str(row.id)` (psycopg returns `uuid.UUID`; `str` is lowercase hyphenated), `due_date=row.due_date.isoformat()` or `None`, `created_at=row.created_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")`.

## Contract

`POST /tasks` and `GET /tasks` keep spec 001's contract unchanged (`docs/specs/001-create-and-list-tasks-in-memory/design.md`): same request body and validation, same `201`/`200` bodies, same `422`. Validation runs before any database access, so a `422` is answered even with the database down. This spec adds:

| Endpoint | Condition | Status | Body |
|---|---|---|---|
| `POST /tasks` (valid body) | database unreachable, connect or statement timeout, connection lost before commit | `503` | `{"detail": "Task storage unavailable"}`; nothing stored (AC-002.4, AC-002.6) |
| `GET /tasks` | same | `503` | `{"detail": "Task storage unavailable"}` (AC-002.4) |
| `GET /tasks` | database reachable | `200` | all tasks, oldest first by insertion order across all instances; `[]` when the table is empty (AC-002.1, AC-002.3) |
| `GET /ready` | database answers `SELECT 1` within 1 s | `200` | `{"status": "ready"}` |
| `GET /ready` | it does not | `503` | `{"status": "unavailable"}` (AC-002.4, AC-002.5) |
| `GET /health` | process runs | `200` | `{"status": "ok"}`, never touches the database (AC-002.4, AC-002.5) |

A `503` arrives within 5 seconds of the request (AC-002.4). The task object is unchanged; `id`, `title`, `due_date`, `created_at` read back are byte-identical to the create response (AC-002.1).

### For the testers

- **A real Postgres for the run.** A session fixture `postgres_url` in `tests/conftest.py`: use `TEST_DATABASE_URL` when set; otherwise start a throwaway cluster with devbox's binaries (`initdb -A trust -U postgres` into a `tmp_path_factory` dir, `pg_ctl start -o "-c listen_addresses=127.0.0.1 -p <free port> -k <dir>"`, `pg_ctl stop -m immediate` at session end). Fail (do not skip) when neither works, so a run never "passes" without the database.
- **`task_store` fixture** (used by spec 001's tests, keep its name): `store = TaskStore(postgres_url)`, `store.clear()`, then `app.dependency_overrides[get_task_store] = lambda: store`; import `taskboard37_api.tasks` inside the fixture as today. `/ready` uses the same dependency.
- **Restart / new version (AC-002.1):** a second `TaskStore(postgres_url)` behind the override stands for a restarted process; assert equal lists. Create several tasks back to back to check order within one instant.
- **Empty database (AC-002.2):** `CREATE DATABASE t_<uuid hex>` on the cluster, a `TaskStore` on it, then `POST`/`GET` must work with no manual DDL; drop the database afterwards.
- **Two instances (AC-002.3):** two `TaskStore(postgres_url)` objects; alternate the override between them for the 10 `GET`s.
- **Unreachable database (AC-002.4, AC-002.6):** a `TaskStore` on `postgresql://postgres@127.0.0.1:<a closed port>/postgres` gives refused connections. For "down, then back" (AC-002.5, AC-002.6) use one `TaskStore` behind a small toggleable TCP forwarder fixture (stdlib sockets + a thread, forwarding to the cluster; `close()` refuses and drops connections, `open()` accepts again), so the same store object sees the outage and the recovery without touching the shared cluster.
- **`tests/test_health.py::test_ready_returns_ready`** now needs a reachable database: give it the `task_store` fixture. Without it, the default store reads `DATABASE_URL`, which is unset in tests, and `/ready` correctly answers `503`.
- Smoke tests need no change: the deployed instance now persists, the existing `smoke-<uuid>` tests still hold.

## Data

```sql
CREATE TABLE IF NOT EXISTS tasks (
    seq        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id         UUID        NOT NULL UNIQUE,
    title      TEXT        NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    due_date   DATE        NULL,
    created_at TIMESTAMPTZ NOT NULL
);
```

Created by the service on first use (AC-002.2). Nothing to migrate: spec 001 kept tasks only in memory.

## Operations

- Env: `DATABASE_URL` (or `PG*`), already wired by the system's gitops part ("Provided by the system"); replicas `2` in dev are already set. No gitops change from this repo.
- Probes keep their paths; `/ready` now reflects the database, so a pod with an unreachable database leaves the Service endpoints while `/health` keeps it alive (AC-002.5).
- No Dockerfile change (`psycopg[binary]` ships libpq).
