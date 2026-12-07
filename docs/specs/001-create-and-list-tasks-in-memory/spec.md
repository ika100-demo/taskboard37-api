---
spec_id: 001-create-and-list-tasks-in-memory
title: Create and list tasks in memory
status: done
priority: P1
shape: service-python
---

# 001 — Create and list tasks in memory

## Problem

The Task API has no tasks yet: it answers health, readiness and metrics only, so no client can record what needs doing. This first feature lets a caller create a task with a title and an optional due date and list the tasks created so far. Tasks live in the service's memory only, which is enough to build and demonstrate clients against the API before any storage is chosen.

## Stories

As an API client, I want to create a task with a title and, if I have one, a due date, so that the work is recorded.

As an API client, I want to list all tasks, so that I can show what is recorded.

## Acceptance criteria

- **AC-001.1** Given the service is running, when a client sends `POST /tasks` with JSON `{"title": "Buy milk", "due_date": "2027-01-15"}`, then the response is `201` with a JSON object holding a new `id` (a UUID string), `title` `"Buy milk"`, `due_date` `"2027-01-15"` and `created_at` (an ISO 8601 UTC timestamp). (smoke)
- **AC-001.2** Given the service is running, when a client sends `POST /tasks` with a `title` and no `due_date` (omitted or `null`), then the response is `201` and the returned task has `due_date` `null`.
- **AC-001.3** Given the service is running, when a client sends `POST /tasks` whose `title` is missing, not a string, empty or only whitespace after trimming, or longer than 200 characters after trimming, then the response is `422` with an error naming the field `title`, and no task is added to the list.
- **AC-001.4** Given the service is running, when a client sends `POST /tasks` with a `due_date` that is not a calendar date in the form `YYYY-MM-DD` (for example `"15.01.2027"`, `"2027-02-30"` or `"2027-01-15T10:00:00"`), then the response is `422` with an error naming the field `due_date`, and no task is added to the list.
- **AC-001.5** Given tasks A, B and C were created in that order, when a client sends `GET /tasks`, then the response is `200` with a JSON array of exactly these three tasks in creation order (A, B, C), each with the same `id`, `title`, `due_date` and `created_at` that its create response returned. (smoke)
- ~~**AC-001.6**~~ superseded by AC-002.1 on 2026-12-07: Given no task has been created since the service started, when a client sends `GET /tasks`, then the response is `200` with an empty JSON array `[]`.
- **AC-001.7** Given a client sends `POST /tasks` with a title that has leading or trailing whitespace (`"  Buy milk  "`), when the task is created, then the stored and returned `title` is `"Buy milk"`.

## Non-goals

- Persistence: tasks are lost when the service restarts, and are not shared between replicas.
- Reading, updating, completing or deleting a single task.
- Pagination, filtering, sorting options or search on the list.
- Users, authentication or per-user task lists: anyone who can reach the service may create and list tasks, in every environment; authentication is a later spec.
- Fields beyond title and due date (description, priority, status, tags).

## Assumptions

- **A1** Endpoints are `POST /tasks` to create and `GET /tasks` to list, both JSON (other option: a versioned prefix such as `/v1/tasks`; affects AC-001.1 to AC-001.7).
- **A2** A task's `id` is a server-generated UUID string; clients cannot set it (other option: sequential integers; affects AC-001.1, AC-001.5).
- **A3** `due_date` is a calendar date `YYYY-MM-DD` without time or time zone; past dates are accepted (other option: full ISO 8601 date-time, or rejecting past dates; affects AC-001.1, AC-001.4).
- **A4** `title` is trimmed and must be 1 to 200 characters after trimming; duplicate titles are allowed (other option: a different limit, or no trimming; affects AC-001.3, AC-001.7).
- **A5** Validation errors answer `422` with the framework's standard error body naming the offending field (other option: `400` with a custom error body; affects AC-001.3, AC-001.4).
- **A6** The list returns all tasks in creation order, oldest first, with no cap on how many tasks are kept (other option: newest first, or a maximum count; affects AC-001.5).
- **A7** Tasks are kept in the memory of one service instance: a restart empties the list, and with more than one replica each replica has its own list (dev runs one replica) (other option: a shared store, a later spec; affects AC-001.5, AC-001.6).
- **A8** Unknown fields in the create body are ignored; the response adds `created_at` so clients can show when a task was recorded (other option: reject unknown fields with `422`, or no `created_at`; affects AC-001.1).
## Open questions

- ~~May anyone who can reach the service create and list tasks without authentication, like the existing health endpoints, in every environment it runs in? (suggested: yes, open for now; authentication becomes its own spec; affects AC-001.1 to AC-001.7)~~ Answered 2026-12-07: yes, open for now in every environment; authentication is a non-goal and a later spec.

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-07 created
- 2026-12-07 priority P1 proposed: P1: normal bug or feature
- 2026-12-07 amended: access question answered (open, no authentication, in every environment), folded into Non-goals
- 2026-12-07 approved
- 2026-12-07 building
- 2026-12-07 done
- 2026-12-07 AC-001.6 superseded by AC-002.1
