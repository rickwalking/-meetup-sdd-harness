# Bugfix Helper

Ported from the upstream project architect-skill, adapted to `_bmad-output/arch/`.

## When

- T1 with unclear root cause
- Legacy hotspot — fix vs rewrite slice
- Before a large refactor

## Inputs required

- Symptom + repro
- File paths in scope
- **Non-goals** (mandatory)

## Workflow

1. Narrow research (official docs + repo patterns; read-only)
2. Propose 2–3 approaches with edge cases and a test strategy each
3. Write `_bmad-output/arch/<id>.bugfix-design.md`
4. Human picks an approach → hand off to `/dev-story` (or direct implementation)

## Does not

- Edit production code
- Replace an obvious T1 fast path (repro clear → developer directly)
