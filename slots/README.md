# Slots — layout do projeto

Raiz do projeto demo da talk. Tudo vive neste repositório.

| Pasta                                   | Conteúdo                                                                                                                                                                     |
| --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `planning/`                             | Artefatos da fase de arquitetura (grill, plano, research, validação, story SLOTS-DEMO)                                                                                       |
| `src/`                                  | Código da API (Express): `routes/`, `domain/`, `db/`, `validation/`                                                                                                          |
| `test/`                                 | Vitest (unit + integração, supertest)                                                                                                                                        |
| `docs/`                                 | `epic.md`, `stories/S1-S3.md` (PT-BR), `decisions/ADR-001..003.md`                                                                                                           |
| `scripts/`                              | `gates.sh` (lint + format + test + coverage floor + hygiene), `goto.sh`, `ratchet`                                                                                           |
| `.opencode/skills/` + `.claude/skills/` | 9 skills vendidas, sem prefixo (planner, architect, grill, dev-story, qa, orchestrator, handoff, kaizen, harness) — duplicadas para os dois runtimes, sync check no gates.sh |

Ordem de construção: ver `planning/SLOTS-DEMO.md` (Tasks).
