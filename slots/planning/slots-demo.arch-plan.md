# Arch plan — slots-demo ("Slots" meetup demo project)

Tier: T2 (greenfield demo artifact; no production code touched; overfit guard checked:
no novel integration, no data migration, no auth surface).
Chain: plan → grill (done, see slots-demo.grill.md) → optional research → validate.

## Goal

A small but real Node.js booking-scheduler API that exists to be _built by the
workflow on stage_: SDD specs, local .md stories/epic/board, ADRs, vendored
prefix-free skills, harness gates, and one live dev↔QA loop convergence.

## Locked decisions (from grill)

Booking scheduler · Express REST API · UTC-only (TZ = non-goal) · SQLite
(better-sqlite3, `:memory:` in tests) · 3 local .md stories, linear depends-on ·
name "Slots" · Vitest + ESLint/Prettier gates · 8 vendored self-contained skills
(planner, architect, grill, dev-story, qa, orchestrator, handoff, kaizen) ·
PT-BR artifacts / EN code · pre-baked history + two live segments (S1, S2 loop); S3 via tags.

## Repo layout (new standalone repo `slots/`)

```
slots/
  package.json            # express, better-sqlite3, zod / vitest, supertest, eslint, prettier
  scripts/gates.sh        # the harness: lint + format-check + test + coverage ratchet
  src/
    app.js                # Express wiring, error handler
    routes/bookings.js    # POST/GET/DELETE
    routes/availability.js# GET /availability
    domain/overlap.js     # pure interval logic — the algorithm, the planted-bug home
    db/repository.js      # better-sqlite3, repository interface
    validation/schemas.js # zod schemas ("the spec generates the validator")
  test/                   # vitest unit (overlap matrix) + integration (supertest)
  docs/
    epic.md               # PT-BR epic
    stories/S1.md S2.md S3.md   # frontmatter: id, tier, status, depends-on
    decisions/ADR-001-utc-only.md
    decisions/ADR-002-sqlite-storage.md
    decisions/ADR-003-conflict-semantics.md
  BOARD.md                # local board, WIP limits
  .claude/skills/         # 8 vendored skills, prefix stripped, self-contained
    planner/ architect/ grill/ dev-story/ qa/ orchestrator/ handoff/ kaizen/
    scripts/              # vendored copies of any runner scripts the skills call
```

## API contracts

- `POST /bookings` `{resource, start, end, owner}` (ISO 8601 UTC) →
  `201 {id}` | `409 {error: "conflict", conflictsWith: [...]}` | `422` validation
- `GET /bookings/:id` → `200` | `404`
- `DELETE /bookings/:id` → `204` | `404` (cancel = hard delete; spec decision)
- `GET /availability?resource=&from=&to=` → `200 {gaps: [{start, end}, ...]}`

Overlap semantics: **half-open intervals** `[start, end)` — back-to-back bookings
(a.end == b.start) are allowed and MUST NOT conflict. This sentence goes in the
spec verbatim; it is what the planted bug violates.

## Data model

```sql
CREATE TABLE bookings (
  id TEXT PRIMARY KEY,          -- nanoid
  resource TEXT NOT NULL,
  start TEXT NOT NULL,          -- ISO 8601 UTC
  end TEXT NOT NULL,
  owner TEXT NOT NULL,
  created_at TEXT NOT NULL,
  CHECK (start < end)
);
CREATE INDEX idx_bookings_resource_window ON bookings(resource, start, end);
```

`:memory:` in tests (fast), file-backed `slots.db` for stage (reset = delete file).

## Stories (PT-BR, local .md)

- **S1 — CRUD de reservas**: schema + POST/GET/DELETE, validation, no conflict logic.
- **S2 — Detecção de conflito** (the loop-demo story): 409 on overlap per half-open
  semantics. **Planted bug**: boundary condition uses `<=` so back-to-back bookings
  are wrongly rejected. QA catches it via the boundary acceptance criterion
  ("reservas em sequência são permitidas"); loop converges in a rehearsed ~3-5 min.
- **S3 — Disponibilidade**: GET /availability gap computation, depends-on S2.

## Harness gates (scripts/gates.sh)

eslint · prettier --check · vitest run · coverage floor.
Ratchet design (research O1): fixed thresholds in vitest.config are the committed
floor; `npm run ratchet` is the ONLY sanctioned raise (human-gated bump script —
mirrors the talk's ratchet-invariant story). NEVER `thresholds.autoUpdate` on
stage (rewrites config; V8 variance history). `coverage.include: ['src/**/*.js']`
mandatory or unimported files inflate %.
better-sqlite3 posture (research O2): pin latest, `pool:'forks'` (Vitest 4
default — do not override), `.nvmrc` + engines, `npm ci` from warm cache
pre-talk, node_modules tarball backup. `createDb()` factory; `:memory:` in
beforeEach (per-file isolation is automatic on forks pool).

## Skill vendoring mechanics (research D — revised)

NINE skills vendored (the eight + harness; user decision) under
`.claude/skills/<name>/` with ALL origin-prefixed references stripped — including command
names (`/harness init`, `/dev-story`, never origin-prefixed commands). Source of truth:
`/home/pmarins/.bmad-global/<source-repo>/` (the `~/.claude` copies are installs;
`planner-skill` is a symlink into another project — copy it and repoint its
architect handoff to the vendored `architect`).
Scripts/assets: vendor `scripts/{architect,qa,kaizen,orchestrator,handoff,lib}/`

- `assets/{consensus-prompt.md,reviewer-catalog.yaml}` PRESERVING relative layout —
  scripts resolve siblings script-relative first, so no internal script rewriting;
  only SKILL.md absolute paths (23 across 5 skills) and the
  `~/.config/<source-repo>/reviewers.yaml` config-dir name need renaming.
  Name stripping: source-project names (13), legacy ticket ids (49 — named rules: drop numbers, keep
  rule descriptions), origin name (20), legacy epic codes (2). Neutralize teach/coderabbit-loop
  refs. Gate: forbidden-token grep over slots/ (origin prefixes, source names, legacy ticket/epic ids) → 0,
  added to scripts/gates.sh as a hygiene check.

## Stage tags + parachute (research O3/O4)

Annotated zero-padded tags `step-01..step-06` on a linear history:
`step-01` bootstrap (package.json, gates skeleton) → `step-02` planned (epic,
stories, ADRs, board — no code) → `step-03` S1 done → `step-04` S2 planted bug →
`step-05` S2 converged → `step-06` S3 done. Driven ONLY by `goto.sh N`
(`git reset --hard step-N && git clean -fdx`) — never typed git on stage.
Run-of-show table in README: tag → talking point → command.
Parachute (user decision): asciinema/video of the converged S2 loop embedded in
the deck, every canned prompt pre-run within 24h of the talk (refusal/drift
check), second model configured as hot spare. Temp-0 does not bound
nondeterminism — the recording is the only hard bound. Pre-flight checklist
produced from the final rehearsal; essential/optional segment split so any beat
can be cut without the audience noticing.

## Testing strategy

Unit: full overlap boundary matrix (touching, contained, partial, disjoint).
Integration: supertest over the real app + `:memory:` SQLite. Contract-ish: zod
schemas reject malformed payloads (422). Every AC maps to at least one test —
this mapping is itself shown on stage.

## Rollout / rollback

No production. "Rollout" = advancing stage tags; rollback = `git checkout`
previous tag (and this is demoed as a feature: the whole history is reproducible).

## ADR required: yes

- ADR-001 UTC-only / TZ non-goal (risk removal)
- ADR-002 SQLite over in-memory/Postgres (reversibility, test speed)
- ADR-003 Conflict semantics: 409 + conflictsWith body, half-open intervals

## Open items for validate

- Planted-bug rehearsal timing evidence (must converge in ≤5 min live).
- `grep` hygiene check list (prefix, real names, em-dash) as a gate in gates.sh?
- Where the repo lives on GitHub + license for attendee sharing.
