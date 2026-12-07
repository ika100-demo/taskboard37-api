# Design — 001 Create and list tasks in memory

## Decisions

- One new module `src/taskboard37_api/tasks.py` holds the request/response models, the in-memory store and an `APIRouter`; `main.py` only includes the router. This follows the existing flat module layout (`metrics.py`, `tracing.py`) and keeps the feature out of the entry point.
- The store is reached through a FastAPI dependency (`get_task_store`), never as a global imported by the handlers. Tests get an empty store per test through `app.dependency_overrides` (AC-001.6), and the later persistence spec swaps the implementation behind the same three methods without touching the handlers.
- The store is a list guarded by a `threading.Lock`: the handlers are sync `def` endpoints that FastAPI runs in a thread pool, so concurrent creates must not interleave. A list keeps creation order for free (AC-001.5, A6). No cap (A6), no sharing between replicas (A7).
- `due_date` is validated as a **string** first, then as a date, instead of declaring it `datetime.date`: pydantic's lax `date` parsing accepts Unix timestamps (`1736899200`) and zero-time datetimes (`"2027-01-15T00:00:00"`), which AC-001.4 must reject. The response carries the same `YYYY-MM-DD` string.
- `title` is declared strict `str` (no coercion from numbers or booleans) with whitespace stripping and length 1..200 applied after stripping (AC-001.3, AC-001.7, A4).
- Validation errors keep FastAPI's standard 422 body (A5); no custom exception handler. Feature-local for now: it follows the spec's assumption and the framework default, so no ADR; an API-wide error format, if ever needed, gets its own spec.
- Unknown body fields are ignored (pydantic default `extra="ignore"`, A8); `id` or `created_at` sent by a client are ignored the same way (A2).
- No new dependency: FastAPI, pydantic and the standard library (`uuid`, `datetime`, `threading`) cover it.

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard37_api/tasks.py` | `TaskCreate`, `Task` models; `TaskStore`; `get_task_store` dependency; `router` with `POST /tasks`, `GET /tasks` | new |
| `src/taskboard37_api/main.py` | `app.include_router(tasks.router)` | changed |

Public interface of `tasks.py` (signatures only):

```python
class TaskCreate(BaseModel):          # request body; extra fields ignored
    title: Annotated[StrictStr, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    due_date: str | None = None       # field_validator(mode="before"): None passes; else must be a str
                                      # matching ^\d{4}-\d{2}-\d{2}$ AND date.fromisoformat() must accept it

class Task(BaseModel):                # response item
    id: str                           # str(uuid.uuid4())
    title: str
    due_date: str | None
    created_at: str                   # datetime.now(UTC) formatted "%Y-%m-%dT%H:%M:%S.%fZ"

class TaskStore:
    def add(self, data: TaskCreate) -> Task: ...   # generates id + created_at, appends under lock
    def list(self) -> list[Task]: ...              # copy of the list, creation order, under lock
    def clear(self) -> None: ...                   # empties the store (tests, later specs)

_store = TaskStore()                  # the process-wide instance
def get_task_store() -> TaskStore: ...  # returns _store; tests override it

router = APIRouter()
@router.post("/tasks", status_code=201, response_model=Task)
def create_task(body: TaskCreate, store: Annotated[TaskStore, Depends(get_task_store)]) -> Task: ...
@router.get("/tasks", response_model=list[Task])
def list_tasks(store: Annotated[TaskStore, Depends(get_task_store)]) -> list[Task]: ...
```

Both handlers log one structured event via structlog (`task_created` with `task_id`; no title in logs).

## Contract

All bodies are `application/json`. No authentication (spec Non-goals).

### `POST /tasks`

Request body:

| Field | Type | Rules |
|---|---|---|
| `title` | string, required | JSON string only (numbers, booleans, null, arrays rejected); trimmed; 1..200 characters after trimming |
| `due_date` | string or null, optional | omitted or `null` means no due date; otherwise exactly `YYYY-MM-DD` and a real calendar date (`2027-02-30` rejected); past dates accepted |
| any other field | — | ignored, including `id` and `created_at` |

`201 Created`:

```json
{"id": "6f1c2e8a-3b4d-4c1e-9a7f-2d5b8e0c1a23", "title": "Buy milk", "due_date": "2027-01-15", "created_at": "2026-12-07T10:15:30.123456Z"}
```

| Field | Type | Meaning |
|---|---|---|
| `id` | string | UUID (version 4), canonical lowercase hyphenated form, server-generated (AC-001.1, A2) |
| `title` | string | the trimmed title (AC-001.7) |
| `due_date` | string or null | as sent, `YYYY-MM-DD`, or `null` when omitted or null (AC-001.2) |
| `created_at` | string | UTC timestamp `YYYY-MM-DDTHH:MM:SS.ffffffZ` (ISO 8601, always microseconds, always `Z`) (AC-001.1) |

`422 Unprocessable Entity` (FastAPI standard body; nothing is stored):

```json
{"detail": [{"type": "string_too_short", "loc": ["body", "title"], "msg": "String should have at least 1 character", "input": "   ", "ctx": {"min_length": 1}}]}
```

- `detail` is a non-empty array; each item has `type` (string), `loc` (array), `msg` (string), and may have `input`, `ctx`.
- An invalid `title` produces an item with `loc == ["body", "title"]` (AC-001.3). An invalid `due_date` produces an item with `loc == ["body", "due_date"]` (AC-001.4). Tests assert on `loc`, not on `type` or `msg`, which are pydantic's wording.
- A body that is missing, not JSON, or not a JSON object gives `422` with `loc` starting `["body"]`.

### `GET /tasks`

`200 OK`: a JSON array of task objects (same fields as the `201` body), oldest first; `[]` when none were created since the process started (AC-001.5, AC-001.6). No query parameters (Non-goals).

### For the testers

- In-process tests get a fresh store per test: `app.dependency_overrides[get_task_store] = lambda: store` with `store = TaskStore()`, removed after the test (a fixture in `tests/conftest.py`; import `taskboard37_api.tasks` inside the fixture so that tests unrelated to tasks still collect before the code exists).
- Smoke tests (AC-001.1, AC-001.5) run against a shared dev instance whose list may already hold other tasks: create `smoke-<uuid>` titles, mark them `@pytest.mark.smoke` + `@pytest.mark.writes`, and assert that the created tasks appear in the list in creation order with equal fields, not that the list equals them. A read-only smoke check of `GET /tasks` returning `200` and an array covers staging and prod.

## Data

In memory only: a Python list of `Task` in one process (A7). Lost on restart; nothing to migrate.

## Operations

No new env vars, ports or probes; the gitops entry is unchanged.
