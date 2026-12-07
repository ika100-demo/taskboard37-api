# Verification — 001 Create and list tasks in memory

**Result:** pass
**Commit:** d931860 · **Base:** c00fb0c · **Trace:** 7/7 criteria named by tests

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-001.1 | met | `tests/test_tasks.py::test_create_task_returns_201_with_task`, `::test_create_task_ignores_client_id`, smoke `tests/test_smoke_tasks.py::test_smoke_create_task` | `src/taskboard37_api/tasks.py:88-92` (201 route), `tasks.py:58-67` (uuid4 id, UTC `...Z` created_at) | asserts 201, exact field set, canonical UUID, title, due_date, ISO 8601 UTC `Z` timestamp parsed |
| AC-001.2 | met | `tests/test_tasks.py::test_create_without_due_date` (omitted and `null`) | `tasks.py:27`, `tasks.py:32-33` | asserts 201 and `due_date is None` |
| AC-001.3 | met | `tests/test_tasks.py::test_invalid_title_is_422_and_not_stored` (missing, number, boolean, null, array, empty, whitespace, 201, 201 padded), `::test_title_of_200_chars_after_trim_is_accepted` | `tasks.py:23-26` (StrictStr, strip, 1..200) | asserts 422, `loc == ["body","title"]`, list stays `[]`; 200-char boundary accepted |
| AC-001.4 | met | `tests/test_tasks.py::test_invalid_due_date_is_422_and_not_stored` (`15.01.2027`, `2027-02-30`, `2027-01-15T10:00:00`, zero-time datetime, `""`, integer) | `tasks.py:17`, `tasks.py:29-39` (regex + `date.fromisoformat`) | asserts 422, `loc == ["body","due_date"]`, list stays `[]` |
| AC-001.5 | met | `tests/test_tasks.py::test_list_returns_tasks_in_creation_order`, smoke `tests/test_smoke_tasks.py::test_smoke_list_keeps_creation_order`, `::test_smoke_list_tasks_returns_array` | `tasks.py:65-71` (append under lock, copy), `tasks.py:95-97` | in-process asserts list equals the three create responses exactly, in order A, B, C; smoke asserts relative order and equal fields on a shared list (per design) |
| AC-001.6 | met | `tests/test_tasks.py::test_list_is_empty_when_nothing_created` | `tasks.py:54-55`, `tasks.py:78` (empty store at process start) | asserts 200 and `[]`; test uses a fresh store via the `task_store` override, equivalent to process start |
| AC-001.7 | met | `tests/test_tasks.py::test_title_is_trimmed` | `tasks.py:25` (`strip_whitespace=True`) | asserts returned and listed title `"Buy milk"` |

## Non-goals

No persistence, no single-task read/update/delete routes, no query parameters on `GET /tasks`, no authentication, no fields beyond title and due date (`tasks.py:42-48`). No template-owned layout touched; `main.py` only adds the router import and `include_router`. ✔

## Deviations from the plan

- `tests/conftest.py` (new `task_store` fixture) and the two test files are outside t1's `files`; acceptable, they are the acceptance tests and the fixture the design's "For the testers" section prescribes.
- `spec.md` status/changelog change to `building`; acceptable, lifecycle bookkeeping.
- Task t1 is `done: true`. No `ux.md` (API only).

## Contract

Matches `design.md`: request rules, 201 body fields and formats, standard FastAPI 422 with `loc` naming the field, `GET /tasks` oldest first. No `contract/` copy exists, so the contract check engine has no cases. ✔

## Mutation check (report only)

12 of 13 mutants of the changed code were caught by the acceptance tests (92 %; spec 152, report only).

Survived (a test that names the criterion would fail if it checked this):
- `src/taskboard37_api/tasks.py:82 return value → None`
