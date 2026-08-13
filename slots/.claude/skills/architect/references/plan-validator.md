# Plan Validator

Ported from the upstream project architect-skill, adapted to `_bmad-output/arch/` + BMAD
story state.

## When

Before a BMAD story moves to Status: **Ready** / **In Development**.

## Checks

| Area | Items |
|------|--------|
| Structure | Goal, problem, scope, non-goals, dependencies |
| AC | Specific, testable commands; 5–15 items; EARS/Gherkin style |
| Gherkin | Happy + failure paths if behavior changes |
| Risks | Rollback, migration, auth, observability |
| Edge cases | Timeouts, idempotency, empty state, permissions |
| Project fit | ADR conflicts, `high_risk_areas` in `_bmad/harness.yaml`, project rules |
| Tests | Unit/integration/e2e per the project's testing ADR where applicable |

## Output format

Write to `_bmad-output/arch/<id>.plan-validation.md`:

```markdown
# Plan Validation — <id>
Status: PASS | WARN | FAIL
Blocking gaps: ...
Warnings: ...
Suggested AC additions: ...
```

## Gate contract

**FAIL blocks Ready without an explicit human waiver.** Record the waiver (who,
why) in the story Dev Agent Record / Decision Log if the human overrides a FAIL.

## vs QA (qa)

Validator = **spec/plan** (pre-dev). `qa` = **code** (post-dev).
