# Research — slots-demo (round 1: tooling + demo mechanics)

Four read-only threads: official-docs, github, articles/community, repo. Synthesis below;
the option matrix is in slots-demo.options.md.

## A. Vitest coverage ratchet (official docs + GitHub)

- `coverage.thresholds` supports lines/functions/branches/statements, perFile, glob scopes.
  v8 provider is the recommended default (Vitest 3.2+ AST remap = istanbul accuracy).
- `thresholds.autoUpdate` exists and only raises thresholds; accepts a formatter
  `(t) => Math.floor(t)`. It REWRITES the config file — never enable in CI or on stage.
  History of flakiness bugs (#9227, #5803, #4695, #8424; #10459 added previous-threshold
  arg enabling tolerance buffers). V8 coverage has run-to-run variance — a bare ratchet
  can fail spuriously; real-world ratchets use a ~0.5-1% tolerance or deliberate bumps.
- In the wild: jest-coverage-ratchet, jest-ratchet (auto-raise config), and
  jest-a-coverage-slip-detector (compare against committed baseline, human-gated bump).
  The slip-detector pattern matches the talk's ratchet-invariant narrative best.
- Pitfalls: set `coverage.include: ['src/**/*.js']` or unimported files vanish and
  inflate %; `coverage/` dir is wiped each run.

**Decision for plan:** fixed thresholds in vitest.config (the committed floor) +
a `npm run ratchet` script that is the ONLY sanctioned way to raise the floor
(human-gated, mirrors the harness ratchet story). Never autoUpdate on stage.

## B. better-sqlite3 under Vitest (official + issue trackers)

- Native modules + `pool: 'threads'` can segfault; canonical fix is `pool: 'forks'`
  (default in Vitest 4 — don't override).
- `:memory:` isolation per test FILE is automatic (separate processes). Pattern:
  `createDb()` factory, `new Database(':memory:')` in beforeEach, close in afterEach.
- Stage killers: (1) fresh-machine npm install without network → node-gyp fallback →
  needs compiler toolchain (prebuilds download from GitHub releases); (2) stale lockfile
  with old better-sqlite3 lacking Node 22/24 prebuilds; (3) NODE_MODULE_VERSION mismatch
  after nvm switches → canonical fix `npm rebuild` / reinstall with the exact Node.
- Mitigations: pin latest better-sqlite3, `.nvmrc` + engines, `npm ci` from warm cache
  before the talk, keep a node_modules tarball backup.

## C. Live-demo mechanics (speaker blogs + community)

- Experienced presenters ROUTE AROUND live git state: doitlive / Demo Time script the
  terminal/editor; epicweb-dev uses problem/solution directories instead of branch replay.
- If using git time-travel (community convention, LOW confidence but common): annotated
  zero-padded tags `step-01..N` on a linear boring history, driven by a `goto.sh N`
  script (`git reset --hard step-N && git clean -fdx`) — never typed commands on stage.
- LLM demos specifically: temp=0 does NOT bound nondeterminism (Thinking Machines:
  80/1000 unique completions at temp 0). Pre-run every canned prompt within 24h,
  check for refusals/drift, configure a second model as hot spare, demo from
  logged/known-good outputs where possible.
- Universal parachute: record the whole demo end-to-end (video/asciinema) embedded
  in the deck. Keep a fully working finished state checkout-able at all times.
- Structure as essential + optional segments; narrate every wait; pre-flight checklist
  from the FINAL rehearsal, run in the room.

## D. Skill vendoring surface (repo exploration)

- Sources of truth: `/home/pmarins/.bmad-global/<source-repo>/skills/<name>/`;
  `~/.claude/skills/<origin-prefixed>-*` are installed copies. `planner-skill` is a SYMLINK into
  another project — must be copied and its `/architect-skill` handoff repointed to the
  vendored `architect`.
- 23 absolute-path references across 5 skills (architect 2, qa 4, orchestrator 4,
  handoff 2, kaizen 8+3 in references) pointing at `~/.bmad-global/<source-repo>/...`.
- GOOD NEWS: all scripts resolve siblings script-relative FIRST (`$BMAD_GLOBAL_HOME`
  only as fallback). Vendoring `scripts/` + `assets/` preserving relative layout means
  NO internal script rewriting — only the absolute paths inside SKILL.md files and the
  `~/.config/<source-repo>/reviewers.yaml` user-config dir name.
- Minimal vendor set: `scripts/{architect,qa,kaizen,orchestrator,handoff,lib}/` (~12 files),
  `assets/{consensus-prompt.md,reviewer-catalog.yaml}`.
- Project-name strip counts: source-project names 13, legacy ticket ids 49 (they are NAMED RULES in prose —
  need a renaming convention, not deletion), origin name 20, legacy epic codes 2. Origin-prefix counts:
  orchestrator 29, architect 16, kaizen 16, dev-story 11, grill 10, handoff 10, qa 8.
- GAP: the `harness` skill is referenced 5x by the vendored set (`/harness init`, doctor)
  but was NOT in the chosen eight. Either vendor it as a ninth or neutralize the refs.
  teach (2 refs) and coderabbit-loop (1 ref) are referenced too — recommend
  neutralizing those (out of talk scope).
