# Grill transcript — slots-demo (meetup demo project)

Mode: grill (ran before plan, by user request — theme was contested).
Each entry: question, recommended answer, user decision.

| #   | Decision          | Recommended                                   | User chose                                                                                                                     |
| --- | ----------------- | --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| 1   | Theme             | Expense splitter (settlement algorithm)       | **Booking scheduler**                                                                                                          |
| 2   | Shape             | REST API, Fastify (schema = spec)             | **REST API, Express**                                                                                                          |
| 3   | Time handling     | UTC-only, TZ/DST explicit non-goal            | **UTC-only, TZ non-goal** (as recommended)                                                                                     |
| 4   | Storage           | In-memory + JSON file                         | **SQLite (better-sqlite3)** — `:memory:` for tests, file for stage                                                             |
| 5   | Story storage     | 3 stories, linear depends-on                  | **Local .md stories + local board**, no external tracker (breakdown accepted: S1 CRUD → S2 conflict → S3 availability)         |
| 6   | Project name      | Reserva                                       | **Slots**                                                                                                                      |
| 7   | Gate toolchain    | node:test + Biome                             | **Vitest + ESLint/Prettier**                                                                                                   |
| 8   | Vendored skills   | Core six                                      | **Eight**: planner, architect, grill, dev-story, qa, orchestrator, handoff, kaizen — vendored, self-contained, prefix stripped |
| 9   | Artifact language | PT-BR artifacts, EN code                      | **PT-BR artifacts** (as recommended)                                                                                           |
| 10  | Run-of-show       | Pre-baked git history + one live loop segment | **Pre-baked + live loop** (as recommended)                                                                                     |

## Constraints carried from handoff (standing)

- Never name real projects anywhere in deck or demo copy.
- No em-dashes in slide copy (demo artifacts PT-BR, keep the same hygiene).
- Demo repo must NOT land on the unrelated `fix/sync-reexec-new-installer` branch.

## Resolved landmines

- DST/timezone stage risk removed by decision 3 (TZ = written non-goal).
- Live-demo flakiness bounded by decision 10 (exactly one live segment, rehearsed, ~3-5 min).
- Demo must run standalone: decision 8 vendored + self-contained (no absolute paths to global skill install) because attendees will ask for the repo link.
