# BOARD

WIP limit: **1** story em `In Development` por vez.

| Story | Título               | Tier | Status  | Depende de |
| ----- | -------------------- | ---- | ------- | ---------- |
| S1    | CRUD de reservas     | T1   | done    | —          |
| S2    | Detecção de conflito | T2   | backlog | S1         |
| S3    | Disponibilidade      | T1   | backlog | S2         |

## Status

`backlog` → `in development` → `dev complete` → `review` → `done`

Transições respeitam `depends-on`: uma story só entra em desenvolvimento quando
todas as suas dependências estão `done`.
