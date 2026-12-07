---
spec_id: 001-create-and-list-tasks-in-memory
shape: service-python
spec_hash: 459d02d2dde3
summary: In-memory POST /tasks and GET /tasks with validated title and due date
tasks:
  - id: t1
    title: Add tasks module (models, in-memory store, router) and wire it into the app
    files: [src/taskboard37_api/tasks.py, src/taskboard37_api/main.py]
    covers: [AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7]
    parallel_safe: true
    depends_on: []
    done: true
---

# Plan — 001 Create and list tasks in memory

Design: [design.md](design.md). One task: the router only becomes testable once `main.py` includes it, and every acceptance test goes through HTTP, so splitting module and wiring would leave a task whose checks cannot pass alone.

## t1 — Add tasks module (models, in-memory store, router) and wire it into the app

**Files:** src/taskboard37_api/tasks.py, src/taskboard37_api/main.py
**Covers:** AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7
**Goal:** Clients can create a task with a trimmed, length-checked title and an optional strict `YYYY-MM-DD` due date, and list all tasks in creation order, served from a per-process in-memory store reached through an overridable FastAPI dependency, exactly as the design's Contract states.

**Implementation notes:**
- `tasks.py`: `TaskCreate` with `title: Annotated[StrictStr, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]` and `due_date: str | None = None`; extra fields ignored (pydantic default).
- `due_date` `field_validator(mode="before")`: `None` passes; a non-string raises; a string must match `^\d{4}-\d{2}-\d{2}$` and pass `date.fromisoformat`, otherwise raise `ValueError` so the 422 item has `loc ["body", "due_date"]`. Do not declare it `datetime.date` (lax parsing accepts timestamps).
- `Task` response model: `id`, `title`, `due_date`, `created_at` (all `str`, `due_date` nullable).
- `TaskStore` with `add`, `list`, `clear`, a `list[Task]` and a `threading.Lock` around every access; `list` returns a copy.
- `add` sets `id=str(uuid.uuid4())` and `created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")`.
- Module-level `_store = TaskStore()` and `get_task_store() -> TaskStore`; handlers take the store via `Depends(get_task_store)`, never `_store` directly.
- `router = APIRouter()`; `POST /tasks` (`status_code=201`, `response_model=Task`) and `GET /tasks` (`response_model=list[Task]`), sync `def` handlers.
- Log `task_created` with `task_id` through structlog (no title in logs).
- `main.py`: `from .tasks import router as tasks_router`; `app.include_router(tasks_router)` after the middleware setup. No other change.
- Keep mypy strict and ruff clean (`devbox run quality`).

**Done when:** the acceptance tests for AC-001.1 to AC-001.7 pass, the existing tests (`test_health.py`, `test_metrics.py`, `test_contract.py`, ...) still pass, and `devbox run ci` is green.
