---
id: SLOTS-DEMO
title: 'Slots — meetup demo project (SDD + harness + loop on stage)'
epic: SLOTS
tier: T2
status: backlog
depends-on: []
plan-ref: planning/slots-demo.arch-plan.md
---

# SLOTS-DEMO — Slots: meetup demo project

## Story

As the meetup speaker, I want a small but real Node.js booking-scheduler API
("Slots") that is built BY the workflow on stage — SDD specs, local .md
stories/epic/board, ADRs, nine vendored prefix-free skills, harness gates, and
two live segments: S1 spec-to-code build and the S2 dev-QA loop — so the talk demonstrates the harness instead
of just describing it.

## Locked decisions (grill: planning/slots-demo.grill.md)

Booking scheduler - Express REST API - UTC-only (TZ/DST = written non-goal) -
SQLite via better-sqlite3 (`:memory:` tests, file on stage) - 3 local PT-BR .md
stories, linear depends-on - name "Slots" - Vitest + ESLint/Prettier gates -
NINE vendored self-contained skills (planner, architect, grill, dev-story, qa,
orchestrator, handoff, kaizen, harness) with every origin-prefixed/real-project reference
stripped including command names; vendored into both .opencode/skills/ and
.claude/skills/ (duplicated copies + sync gate) - PT-BR artifacts / EN code - pre-baked
annotated-tag history + ONE live loop segment with full parachute.

## Acceptance Criteria

1. New standalone repo `slots/` with Express API: `POST /bookings` (201/409/422),
   `GET /bookings/:id` (200/404), `DELETE /bookings/:id` (204/404),
   `GET /availability?resource=&from=&to=` (200, gaps). Overlap semantics are
   half-open `[start, end)` — back-to-back bookings MUST NOT conflict.
2. SQLite schema per plan (CHECK start < end, resource/window index);
   `createDb()` factory; `:memory:` in tests; file-backed on stage with
   one-command reset (delete db file).
3. `scripts/gates.sh` runs: eslint, prettier --check, vitest run, coverage floor
   (fixed thresholds in vitest.config = committed ratchet; `npm run ratchet` is
   the only sanctioned raise; autoUpdate never enabled on stage), and the
   hygiene gate: grep for origin prefixes / real project names / legacy ticket ids in vendored
   skills returns 0.
4. better-sqlite3 stage posture: pinned latest, vitest `pool: 'forks'` default,
   `.nvmrc` + engines, `npm ci` verified from clean cache, node_modules tarball
   backup produced before the talk.
5. Three PT-BR stories in `docs/stories/` with frontmatter
   (id, tier, status, depends-on), epic in `docs/epic.md`, local `BOARD.md`,
   ADRs 001 (UTC-only), 002 (SQLite), 003 (conflict semantics). S2 AC includes
   verbatim: "reservas em sequencia (fim == inicio) NAO geram conflito".
6. Nine skills vendored under BOTH `.opencode/skills/` and `.claude/skills/` (duplicated copies, sync check in gates.sh) (prefix stripped, command names
   stripped, 23 absolute SKILL.md paths rewritten to vendored-relative,
   `scripts/` + `assets/` vendored preserving relative layout so no internal
   script rewriting is needed, AE-#### rule numbers dropped with rule
   descriptions kept, teach/coderabbit refs neutralized). Repo is
   self-contained and clonable by attendees.
7. Annotated zero-padded stage tags `step-01`..`step-06` (bootstrap, planned,
   S1 done, S2 planted, S2 converged, S3 done) on a linear history; `goto.sh N`
   (`git reset --hard step-N && git clean -fdx`) is the only stage navigation;
   README has the run-of-show table (tag - talking point - command).
8. Planted bug in S2: boundary condition wrongly rejects back-to-back bookings;
   QA catches it via the boundary AC; loop convergence rehearsed and timed at
   <= 5 minutes. Run-of-show: tasks 1-3 done before the talk; tasks 4-6 pre-baked
   as silent fallback tags; S1 build and S2 loop performed LIVE on stage
   (goto.sh back to step-02 first); S3 narrated via tags.
9. Parachute: asciinema/video of the converged S2 loop embedded in the deck;
   every canned prompt pre-run within 24h of the talk (refusal/drift check);
   second model configured as hot spare; pre-flight checklist produced from the
   final rehearsal; essential/optional segment split defined.
10. Constraints honored: no real project names anywhere (deck, demo, skills),
    no em-dashes in copy, demo never committed to the unrelated
    `fix/sync-reexec-new-installer` branch of this repo.

## Tasks / Subtasks

- [ ] Bootstrap repo (package.json, vitest/eslint/prettier config, gates.sh skeleton)
- [ ] Write planning artifacts (epic, S1-S3 stories, ADRs 001-003, BOARD.md) — PT-BR
- [ ] Vendor + strip the nine skills and scripts/assets; wire hygiene gate
- [ ] Implement S1 (CRUD + validation + schema)
- [ ] Implement S2 with planted boundary bug; verify QA catches it; time convergence
- [ ] Implement S3 (availability gaps)
- [ ] Create stage tags + goto.sh + README run-of-show
- [ ] Record parachute; build pre-flight checklist from final rehearsal
- [ ] Decide repo home + license (rec: public, MIT) and second-model spare

## Dev Agent Record

## QA Results
