# Plan Validation — slots-demo

Status: **PASS**

Validated against `_bmad-output/arch/slots-demo.arch-plan.md` (post-research revision).

## Check results

| Area                  | Result | Notes                                                                                                                                                                                                                                               |
| --------------------- | ------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Structure             | OK     | Goal, scope, non-goals (TZ/DST written non-goal), linear dependency chain S1→S2→S3                                                                                                                                                                  |
| AC quality            | OK     | Story-level AC deferred to story files; the load-bearing AC (half-open boundary: back-to-back bookings allowed) is specified verbatim in the plan and is the QA hook for the planted bug                                                            |
| Gherkin happy+failure | OK     | Happy: 201 create, gap listing. Failure: 409 conflict, 422 validation, 404 get/delete, empty availability                                                                                                                                           |
| Risks                 | OK     | Rollback = tag checkout (demoed as a feature); migration = schema init only; auth = declared out of scope; stage risks bounded by research O2/O4 (warm npm cache, node_modules tarball, recorded parachute, 24h prompt pre-run, second-model spare) |
| Edge cases            | OK     | Boundary overlap matrix, end==start rejected by CHECK + 422, malformed ISO payloads, empty-state availability, DELETE nonexistent                                                                                                                   |
| Project fit           | OK     | New standalone repo; zero production-code touch in the source repo; real-name hygiene enforced as a gate in scripts/gates.sh                                                                                                                         |
| Test strategy         | OK     | Vitest unit (overlap boundary matrix) + supertest integration on `:memory:` SQLite + coverage floor with human-gated ratchet                                                                                                                        |

## Blocking gaps

None.

## Warnings

1. **Rehearsal timing is unverified** — the ≤5-min live-loop convergence is a
   hypothesis until the final rehearsal times it. The plan now requires the
   pre-flight checklist to be produced FROM that rehearsal.
2. **Repo home and license undecided** — needed before attendees can clone it.
   Recommendation: public repo under the user's GitHub, MIT.
3. **Second-model hot spare unspecified** — which fallback model/CLI is
   configured must be decided before the 24h pre-run.
4. **49 AE-#### rule-name rewrites** in the vendored skills are the most
   error-prone strip step; the grep hygiene gate catches leftovers, but prose
   coherence after renaming needs one human read-through of each vendored
   SKILL.md.

## Suggested AC additions (for story files)

- S2: "reservas em sequência (fim == início) NÃO geram conflito" — the planted-bug tripwire.
- S1: "payload com end <= start retorna 422"; "id inexistente retorna 404 em GET e DELETE".
- S3: "intervalo sem reservas retorna um gap igual ao intervalo pedido" (empty state).
