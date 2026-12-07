---
spec_id: 002-keep-tasks-in-postgres
title: Keep tasks in Postgres
status: done
priority: P1
shape: service-python
parent: ika100-demo/taskboard37-gitops:001-persistent-tasks-in-postgres-with-a-web
---

# 002 — Keep tasks in Postgres

## Problem

The Task API keeps tasks in the memory of one service instance: every restart or redeploy empties the list, and with more than one replica each replica shows a different list. The website was just created from the template and shows no tasks at all, so the only way to record or read a task is to call the API by hand. People who want to use the taskboard therefore cannot rely on it to remember anything and have no screen to work with. Storing tasks in a Postgres database of the system and giving the website a task list with a create form makes the taskboard usable for the first time.

## System context

Slice of the system plan `001-persistent-tasks-in-postgres-with-a-web` in `ika100-demo/taskboard37-gitops` for `taskboard37-api` (service-python). The system criteria and the contract below are binding: every criterion of this spec implements one of them and names it: `(system AC-<NNN>.<n>)`.

### System criteria

- **AC-001.1** Given tasks A, B and C were created through `POST /tasks` of the Task API, when every instance of the Task API is restarted or replaced by a new version and a client then sends `GET /tasks`, then the response is `200` with exactly A, B and C in creation order, each with the same `id`, `title`, `due_date` and `created_at` its create response returned.
- **AC-001.2** Given the Task API runs with 2 replicas, when a client creates a task with `POST /tasks` and then sends `GET /tasks` 10 times, then every one of the 10 responses contains that task.
- **AC-001.3** Given the Task API's database is unreachable, when a client sends `POST /tasks` with a valid body or `GET /tasks`, then the response is `503` with a JSON body `{"detail": "Task storage unavailable"}`, `/ready` answers `503`, `/health` still answers `200`, and once the database is reachable again no task from the failed `POST` appears in `GET /tasks`.

### Contract

Provider: `taskboard37-api`. Consumer: `taskboard37-web`, from its server side only, at the base URL `API_URL` (`http://taskboard37-api` in the cluster). All bodies are `application/json`. No authentication (spec non-goal). The contract of `POST /tasks` and `GET /tasks` is the one of the API's spec 001 (`docs/specs/001-create-and-list-tasks-in-memory/design.md` in taskboard37-api), unchanged; this plan adds only the `503` answer.

### `GET /tasks`

- `200`: a JSON array of task objects, oldest first (creation order), `[]` when none exist. No query parameters.
- `503`: `{"detail": "Task storage unavailable"}` when the database is unreachable.

### `POST /tasks`

Request body:

| Field | Type | Rules |
|---|---|---|
| `title` | string, required | JSON string only; trimmed by the API; 1 to 200 characters after trimming |
| `due_date` | string or null, optional | omitted or `null` = no due date; else exactly `YYYY-MM-DD` and a real calendar date; past dates accepted |
| other fields | — | ignored |

Responses:

- `201`: the created task object.
- `422`: FastAPI's standard body, nothing stored: `{"detail": [{"type": "...", "loc": ["body", "title"], "msg": "...", ...}]}`; `detail` is a non-empty array, an invalid `title` gives an item with `loc` `["body", "title"]`, an invalid `due_date` one with `loc` `["body", "due_date"]`.
- `503`: `{"detail": "Task storage unavailable"}` when the database is unreachable; nothing is stored, also when the database fails part-way through the create.

### Task object

| Field | Type | Meaning |
|---|---|---|
| `id` | string | server-generated UUID v4, lowercase hyphenated; stable across restarts |
| `title` | string | the trimmed title |
| `due_date` | string or null | `YYYY-MM-DD` or `null` |
| `created_at` | string | UTC `YYYY-MM-DDTHH:MM:SS.ffffffZ`; the value returned on create is the value listed later, unchanged |

### Probes (API, for the platform)

- `GET /health`: `200` while the process runs, independent of the database.
- `GET /ready`: `200` when the database answers, `503` when it does not.

### Rules

No shared rules: the API's validation is unchanged and stays defined by its spec 001 contract, and its `422` body is FastAPI's (`loc` is a path array, there is no rule id), which the spec 110 field/rule/message format cannot express; the website, by spec A7, shows its fixed field messages for a `422`, which the generated web contract test (provider message at the field) contradicts.

The rules both sides hold, checked by each repo's own tests: `title` is required, a string, and 1 to 200 characters after trimming leading and trailing whitespace (the website applies the same trim before checking); `due_date` is `null` or a `YYYY-MM-DD` calendar date (the website's date input produces only that form or empty, sent as `null`).

### Errors

```yaml
errors:
  status: 422
  body:
    list: detail
    field: loc
    rule: type
    message: msg
  unlisted:
    message: "The task could not be saved. Try again later."
```

- `422` on `POST /tasks`: the website reads the last element of each item's `loc`; `title` shows `Title is required (1 to 200 characters)` at the title field, `due_date` shows `Due date must be a valid date` at the due date field (spec A7), and the entered values stay. A `422` item naming neither field is treated like an unlisted response.
- `503` (`{"detail": "Task storage unavailable"}`), any status the contract does not list, a body that is not the listed JSON, a refused connection or a timeout: on `GET /tasks` the start page shows `Tasks could not be loaded. Try again later.` in place of the list; on `POST /tasks` the form shows `The task could not be saved. Try again later.` and keeps the entered values. The website never retries a create on its own, so a failed submit creates no task.

### Timeouts

- Website server to `GET /tasks`: 3 seconds; on timeout or a refused connection the load error of AC-001.8 is shown. No retry.
- Website server to `POST /tasks`: 3 seconds; on timeout or a refused connection the save error of AC-001.8 is shown. No retry (a create is not idempotent).
- Task API to Postgres: connect timeout 2 seconds, statement timeout 2 seconds; when exceeded or refused the API answers `503` `{"detail": "Task storage unavailable"}` within 5 seconds of the request and rolls the transaction back. `/ready` checks the database with a 1 second limit and answers `503` when it fails; `/health` never touches the database.
- A slow but answering API (below 3 seconds) is shown normally; AC-001.6's 2 seconds holds in dev with the API and database healthy.

### Provided by the system

The gitops part of this plan wires these for this repo; rely on them, do not ask for them again:

- resource `postgres`: env `DATABASE_URL`, `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`
- replicas `2` in `dev`

### Notes for this repo

Connection settings come only from the injected DATABASE_URL (and PG* if preferred); no new secret, no other env var.
Keep the TaskStore seam of spec 001's design (add/list/clear behind get_task_store); tests may run against a real Postgres.

## Stories

<!-- As a <persona>, I want <goal>, so that <benefit>. -->

## Acceptance criteria

- **AC-002.1** Given tasks A, B and C were created through `POST /tasks`, when the service is restarted or replaced by a new version against the same database and a client sends `GET /tasks`, then the response is `200` with exactly A, B and C in creation order (oldest first, also for tasks created in the same instant), each with the same `id`, `title`, `due_date` and `created_at` its create response returned; with no task stored in the database the response is `200` with `[]` (system AC-001.1) (replaces AC-001.6)
- **AC-002.2** Given the service starts with `DATABASE_URL` pointing at an empty Postgres database, when it starts, then it creates the storage it needs by itself without a manual step, and `POST /tasks` and `GET /tasks` keep their request body, response fields, `201`/`200` codes and `422` validation exactly as in the existing contract (system AC-001.1)
- **AC-002.3** Given two instances of the service use the same database, when a client creates a task through one instance and then sends `GET /tasks` 10 times alternating between both instances, then every one of the 10 responses contains that task (system AC-001.2)
- **AC-002.4** Given the database is unreachable, when a client sends `POST /tasks` with a valid body or `GET /tasks`, then the response is `503` with the JSON body `{"detail": "Task storage unavailable"}` within 5 seconds, `GET /ready` answers `503` and `GET /health` answers `200`; with the database reachable `GET /ready` answers `200` (system AC-001.3)
- **AC-002.5** Given the database is unreachable when the service process starts, when `/health` and `/ready` are called, then the process keeps running, `/health` answers `200` and `/ready` answers `503`, and once the database is reachable `/ready` answers `200` and `POST /tasks` works without a restart (system AC-001.3)
- **AC-002.6** Given a `POST /tasks` with a valid body answered `503` because the database was unreachable, when the database is reachable again and a client sends `GET /tasks`, then that task is not in the list (system AC-001.3)

## Non-goals

## Assumptions

<!-- Spec 149: decisions taken by default, approved with the spec. One bullet each: - **A1** <the decision> (other option: <…>; affects AC-…). A revised one is struck through (~~…~~), never deleted. -->

## Open questions

<!-- Only what may not be decided by default (spec 149): security or access, money, destroying or migrating data, or a request too ambiguous to build. Approval is refused while any is open. Strike answered ones (~~…~~) and fold the answer into the criteria. -->

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-07 created from the system plan, with its criteria (spec 147)
- 2026-12-07 approved
- 2026-12-07 building
- 2026-12-07 done
- 2026-12-07 amended (system-ship decision, no criterion changed): structlog logs go to stderr (lazy stream in logging_config.py) so the process's stdout stays clean; tests/test_log_trace.py reads stderr
