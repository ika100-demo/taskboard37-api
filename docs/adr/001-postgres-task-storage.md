# ADR-001: Postgres task storage

**Status:** Proposed (2026-12-07)

## Context

Spec 001 kept tasks in process memory, so they are lost on restart and differ between replicas. Spec 002 requires tasks to persist in the system's Postgres (`DATABASE_URL` or the `PG*` variables), to be the same across instances, to survive an outage of the database without restarting the service, and to answer within 5 seconds when storage fails. The service runs two replicas that may start at the same time, and the database may be down at startup.

## Decision

Tasks are stored in the system's Postgres through psycopg 3 with one connection per operation and a schema the service creates itself

- Driver: `psycopg[binary]`, sync API (handlers stay sync; the wheel bundles libpq, so the image needs no change). No ORM.
- One short-lived connection per operation, no pool: the service recovers on the very next request once the database is back.
- Schema: `CREATE TABLE IF NOT EXISTS` run lazily and idempotently under `pg_advisory_xact_lock`, so replicas starting together do not race and an unreachable database at startup is no problem. No migration tool for one table.
- Order is a database identity sequence, not the timestamp.
- Storage failures become one exception, answered as `503 {"detail": "Task storage unavailable"}`.

## Consequences

- Easier: tasks persist and are shared across replicas; the service stays stateless and recovers without a restart; tests run against a real Postgres.
- Harder: each request pays a connection setup (a few ms); a pool is a later, measured change behind the same `TaskStore`.
- A later schema change must introduce a migration tool in its own spec, and must keep the startup-without-database behaviour (no schema work at import or startup).
- The connection string carries the password and must never be logged.
