# Architecture decision records

| ADR | Decision |
|---|---|
| [001](001-postgres-task-storage.md) | Tasks are stored in the system's Postgres through psycopg 3 with one connection per operation and a schema the service creates itself |
