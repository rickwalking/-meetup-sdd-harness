---
name: harness
description: 'Set up and maintain the dev/QA harness in a BMAD project. Snapshots a gate/QA profile into _bmad/harness.yaml, validates that every gate command resolves and that no quality-gate knob has been loosened (doctor), upgrades the profile with a reviewable diff, and runs the ONE human-gated quality-ratchet escape hatch (doctor --rebaseline <metric>, which re-measures and requires confirmation at a real terminal). Use when the user says "init harness", "harness", "set up the harness", "harness doctor", "upgrade harness profile", or "rebaseline <metric>" / "the ratchet is failing on a legitimate change".'
---

# Harness

# Harness — Workflow

Manages the harness contract for a BMAD project. The harness ENGINE (the loop and
QA judgment) ships in `dev-story`, `qa`, and `kaizen`. This skill owns
only the per-project FACTS: it seeds and maintains `_bmad/harness.yaml`, the
snapshot the loop skills read.

Profiles shipped by this module live at
`harness/profiles/<profile>.yaml`.

## Subcommands

Read the user's request and route to one of: `init`, `doctor`,
`doctor --rebaseline <metric>`, `upgrade-profile`.
If unclear, ask which one. Speak the project's `communication_language`.

| Request sounds like | Route to |
|---|---|
| "init harness", "set up the harness" | `init` |
| "harness doctor", "check my gates", "is the harness runnable" | `doctor` |
| "the ratchet is failing on a legitimate change", "rebaseline `<metric>`", "we deleted a module and the scope gate fires", "we upgraded jscpd/stryker" | **`doctor --rebaseline <metric>`** (§ below — the ONE sanctioned escape hatch; **requires a real terminal**) |
| "pull profile improvements", "upgrade the profile" | `upgrade-profile` |

Flags: `init` and `doctor` accept `--reconfigure-reviewers`. This is the ONE
user-facing flag for reviewer selection everywhere; it maps internally to
`harness/scripts/lib/select_reviewer.py --reconfigure`
(interactive). `install.sh`/`sync.sh` NEVER run interactive reconfigure — the
install path is always `--non-interactive` and never blocks on stdin.

---

## init

Bootstraps the harness in the current project.

1. **Detect the stack.** Look at the repo: `package.json` + `tsconfig.json` (and
   `nest-cli.json` / NestJS deps) → suggest profile `node-nest`. If nothing
   matches a shipped profile, list the profiles under
   `harness/profiles/` and ask the user to pick one.
   **`_base.yaml` is the shared engine floor, not a selectable stack profile** —
   never offer it as a choice; stack profiles `extends: _base` and compose it in.
2. **Confirm before writing.** Show the chosen profile name and the gate commands
   it declares. Get an explicit OK.
3. **Snapshot via the resolver — deep-merge, do not link (BLOCKER-class, P4).**
   Shipped profiles now COMPOSE: a stack profile like `node-nest.yaml` is THIN
   (`extends: _base` + stack facts), and the engine blocks (`tiers`, `ratchet`,
   `loop`, `dimensions`, `integrity_patterns`, `external_review`, `orchestration`)
   live in `profiles/_base.yaml`. **`init` MUST resolve `extends:` by deep-merging
   `_base` + the stack profile into the materialized snapshot** — it must NOT copy
   the thin stack file and treat `extends:` as provenance-only, which would
   **silently drop every engine block** (the loop skills would read a snapshot with
   no `loop`/`ratchet`/`orchestration`). Use the deterministic resolver rather than
   hand-merging YAML in your head:

   ```bash
   python3 harness/scripts/harness/compose_profile.py \
     --stack <profile> > /tmp/composed-profile.yaml
   ```

   `compose_profile.py` reads the stack profile's `extends:`, loads
   `profiles/<extends>.yaml` as the base, and **deep-merges (STACK WINS on
   conflicts; lists are replaced whole, never element-merged)**. The **merge order
   is base first, stack on top** — a stack `gates:`/`high_risk_areas:`/
   `integrity_patterns:` fully replaces the base value, while nested maps deep-merge.

   **Compose runs ONLY against the SHIPPED profiles dir** (where every legitimate
   `extends:` target exists). `compose_profile.py` therefore **fails loud (non-zero,
   naming the missing base) if `extends:` points at a base that is not shipped** —
   a `extends: _bsae` typo must NOT silently produce a snapshot missing
   `loop`/`ratchet`/`orchestration`. Two legitimate outcomes: a shipped stack
   profile with `extends: _base` (present) ⇒ **composed**; a profile with **no
   `extends:` key at all** ⇒ **standalone** (it is genuinely self-contained). A
   missing-base error means the stack profile is malformed — surface it, do not
   paper over it.

   **The materialized snapshot is never re-composed.** A project's
   `_bmad/harness.yaml` may carry a provenance `extends:` (e.g. this repo's own
   `extends: shell-module`, hand-authored in place with no shipped profile file) —
   that is a MATERIALIZED snapshot, already complete, and `init`/`upgrade-profile`
   never pass it back through `compose_profile.py`. `doctor` validates it **in
   place** and flags any missing engine block separately (below).

   Then write `./_bmad/harness.yaml` wrapping the COMPOSED body:

   ```yaml
   extends: node-nest          # provenance: names the stack profile (composed with _base)
   profile_snapshot_version: 1
   # --- COMPOSED snapshot (_base ⊕ stack, stack wins) follows (edit via overrides) ---
   overrides: {}               # deep-merged over the snapshot; tightenings only
   <composed profile content here — contains the engine blocks from _base>
   ```

   The snapshot lives in git so gate changes are reviewed like code (RFC D5). A
   fresh `init` with `extends: _base` therefore produces a snapshot that CONTAINS
   the `tiers`/`ratchet`/`loop`/`orchestration` blocks — i.e. the resolver is
   **not provenance-only**.
4. **Gitignore the scratch — SELECTIVE globs (R8-2), not the whole dir.** Do NOT
   ignore all of `_bmad-output/harness/` — that would silently un-commit kaizen
   analysis reports and human-facing summaries the harness relies on as durable
   signal. Ensure `.gitignore` contains exactly these harness patterns:

   ```gitignore
   # slots-harness harness — regenerable scratch (ignored)
   _bmad-output/harness/*.pack.md      # research packs — rebuilt on demand
   _bmad-output/harness/*.qa.json      # per-iteration QA verdict JSON — the loop rebuilds it
   _bmad-output/harness/orchestrator-run-*.yaml  # wizard run record — regenerable scratch
   ```

   COMMIT (do not ignore): `_bmad-output/harness/kaizen-*.md` (analysis reports)
   and any human-facing summaries. If a legacy wholesale `_bmad-output/harness/`
   ignore line already exists, remove it and add the globs above.

   **Quality-ratchet scratch.** Also ensure `.gitignore` carries the
   quality-tool output globs: tool JSON outputs + their scope sidecars are
   regenerable scratch (re-measured on demand); the metric baseline and the
   rebaseline log are COMMITTED durable signal (reviewed like code).

   ```gitignore
   # slots-harness harness — quality-ratchet scratch (ignored); baseline + log committed
   _bmad-output/quality/*.json         # jscpd/stryker/eslint/knip/shellcheck/ruff outputs — regenerable
   _bmad-output/quality/*.scope.json   # denominator scope sidecars — regenerable
   _bmad/.harness.lock                 # advisory shared-state lock (S6) — transient
   ```

   COMMIT (do not ignore): `_bmad/quality-baseline.json` (the measured metric
   baseline) and `_bmad/rebaseline-log.md` (the append-only waiver ledger kaizen
   reads). These are the durable ratchet signal and must stay in git.

   **Handoff scratch (R8-2, P1).** Also ensure `.gitignore` contains the
   `_bmad/handoff/` scratch globs (the memory arm's per-session artifacts are
   regenerable; the learnings feed is durable signal):

   ```gitignore
   # slots-harness harness — handoff scratch (ignored); learnings feed committed
   _bmad/handoff/HANDOFF-latest.*      # per-session checkpoint — overwritten each handoff
   _bmad/handoff/.consumed             # injection dedupe state
   _bmad/handoff/.reminder             # Stop-hook nudge dedupe state
   _bmad/handoff/*.lock                # advisory flock sidecars (concurrent hooks)
   ```

   COMMIT (do not ignore): `_bmad/handoff/learnings-log.jsonl` (the append-only
   kaizen signal) and `_bmad/handoff/.kaizen-watermark` (kaizen's processed
   marker). These are the durable memory→kaizen feed and must stay in git.

   **Architect scratch (R8-2, P2).** Also ensure `.gitignore` carries the arch
   globs: the cold-critic review and the grill transcript are regenerable
   scratch; the plan and its validation are durable artifacts that belong in git.

   ```gitignore
   # slots-harness harness — architect scratch (ignored); plan artifacts committed
   _bmad-output/arch/*.skeptical-review.md   # external cold-critic output — re-run to regenerate
   _bmad-output/arch/*.grill.md              # grill interview transcript — regenerable
   ```

   COMMIT (do not ignore): `_bmad-output/arch/*.arch-plan.md` (the durable plan)
   and `_bmad-output/arch/*.plan-validation.md` (the pre-Ready gate record).
   These are the durable plan artifacts and must stay in git.

   **Kaizen scratch (R8-2, P5).** Also ensure `.gitignore` carries the kaizen
   emission-stub glob: approved emission *stubs* are throwaway scratch for human
   triage (D1 option b), while kaizen *analysis reports* are durable signal.

   ```gitignore
   # slots-harness harness — kaizen emission stubs (ignored); analysis reports committed
   _bmad-output/kaizen/            # approved emission stubs — human triages into stories/rules
   ```

   COMMIT (do not ignore): `_bmad-output/harness/kaizen-*.md` (the analysis
   reports — already committed by the harness glob above). The split is: reports
   under `_bmad-output/harness/` stay in git; stubs under `_bmad-output/kaizen/`
   are scratch.

   **Teach scratch (R8-2, P3).** Also ensure `.gitignore` carries the teach
   globs: the short lessons, any grill-check scratch, and draft docs are
   regenerable working material; the mission-seeded reference docs and the
   grill-validated learning records are the durable signal (they feed the
   handoff loop and kaizen, and are read by `validate.requires_teach`).

   ```gitignore
   # slots-harness harness — teach scratch (ignored); reference + learning records committed
   _bmad-output/teach/**/lessons/     # short lessons — regenerable working material
   _bmad-output/teach/**/*grill*      # grill retrieval-check scratch — regenerable
   _bmad-output/teach/**/*_draft.md   # draft reference/lesson docs — regenerable
   # ...but never gitignore the committed dirs, even a grill-named file inside them
   # (the *grill* glob above would otherwise swallow e.g. reference/grill-check.md):
   !_bmad-output/teach/**/reference/**
   !_bmad-output/teach/**/learning-records/**
   ```

   COMMIT (do not ignore): `_bmad-output/teach/**/reference/` (the
   project-grounded reference docs) and `_bmad-output/teach/**/learning-records/`
   (what the user now understands — the durable signal). `MISSION.md` is likewise
   committed. The two `!`-negations are REQUIRED after the `*grill*` glob so a
   grill-named file inside a committed dir is never silently ignored. The split
   is: `lessons/` + `*grill*` + `*_draft.md` are scratch; `reference/` +
   `learning-records/` (+ `MISSION.md`) stay in git.
5. **Reviewer selection (offer once).** If the user-level reviewer selection
   (`${XDG_CONFIG_HOME:-~/.config}/slots-harness/reviewers.yaml`) is MISSING, or
   present but carries `seeded_noninteractive: true`, offer to run interactive
   selection ONCE:
   `python3 harness/scripts/lib/select_reviewer.py --reconfigure`.
   If invoked as `init --reconfigure-reviewers`, run it unconditionally.
   Never block: a decline leaves the seeded/absent state as-is. Selecting CLIs
   NEVER turns external review on (see the enabled-ownership rule in Notes).
6. **Run doctor** (below) and report the result.
7. Tell the user the harness is ready and which skills consume it
   (`/dev-story`, `/qa`, `/kaizen`).

---

## doctor

Validates that the project's harness config is runnable. Fail loud, never silent.

1. Read `./_bmad/harness.yaml`. If missing, tell the user to run `init` first.
   **`doctor` validates the COMPOSED snapshot** — the materialized file already
   contains the deep-merged `_base` ⊕ stack body (see `init` step 3), so it is
   validated as the single standalone source of truth. (A snapshot whose
   `extends:` target ships no profile file is standalone-complete — validate it
   as-is; do not error on the missing base.)
2. For every command under `gates.fast` and `gates.full`, check the underlying
   binary/script resolves (e.g., the npm script exists in `package.json`, `npx tsc`
   is available). Report each gate as OK or MISSING.
3. Verify the engine blocks are present and well-formed in the composed snapshot:
   `ratchet`, `loop`, `dimensions`, and (for orchestrated projects) `orchestration`.
   A composed snapshot that is MISSING an engine block means the resolver ran in
   provenance-only mode (the P4 BLOCKER) — flag it and tell the user to re-run
   `init`/`upgrade-profile` so the deep-merge repopulates it.

   **Validate `route:` well-formedness when present.** The `route:` key
   is OPTIONAL — a materialized snapshot that predates it is NOT an error: the
   idea mode falls back to its built-in default routing table (see the architect
   workflow), so an ABSENT `route:` key is fine, doctor stays happy, and no
   migration is forced. When `route:` IS present, run these three checks:

   - **Known-mode check.** Validate that **each tier maps to a known mode chain**:
     every entry in a tier's `chain` must name a KNOWN architect mode (`plan`,
     `grill`, `research`, `validate`, `skeptical`, `bugfix`).
     An **unknown mode name ⇒ a doctor warning** naming the tier and the offending
     token (advisory — it does not block, but the routing is unsafe until fixed).
     An empty `chain` (e.g. T0) is well-formed.
   - **Field-type check.** The conditional fields
     the idea mode consumes must be well-typed or the tuning is silently ignored:
     `chain` and `optional` must be **lists of mode-name strings**; `bugfix_when`,
     `skeptical_when`, and `note` must be **scalar strings**.
     A **wrong-typed `route:` field ⇒ a doctor warning** naming the tier and field
     (e.g. `optional` given as a scalar, `chain` given as a string) — the idea mode
     reads these fields, so a mistyped field breaks chain driving.
   - **Weakening check (loosening detection, same language as `upgrade-profile`).**
     Compare the project's `route:` per tier against the **shipped `_base`
     `route:`** (compose it with `compose_profile.py` to get the baseline). Flag
     any strict **WEAKENING of a chain as a LOOSENING**: dropping `validate` from
     T2 or T3, dropping `skeptical` from T3, or emptying a non-T0 chain, is a
     **doctor warning classified as a loosening** (the same loosening-vs-tightening
     classification `upgrade-profile` uses) — a project may tune the routing, but a
     chain that drops a gate the shipped tier requires is surfaced loudly, never
     silently accepted.
4. **Resolve the effective reviewer list via the shared resolver (R8-3).** Run
   `python3 harness/scripts/lib/resolve_reviewers.py --project-root .`
   — this is the SAME resolver every runner uses, so doctor and the runners
   agree on the effective list. It applies the `inherit` contract (below).
   - Warn if the user-level `reviewers.yaml` is MISSING (external review will
     have no CLIs to try until `--reconfigure-reviewers` is run).
   - Warn if the resolved list names a CLI that is NOT installed (probe via
     `scripts/lib/detect_reviewers.sh`) — "reviewer X selected but not on PATH".
     Include the catalog's `install_hint` for that id in the warning so the user
     knows how to install it (read it from `assets/reviewer-catalog.yaml`).
   - Warn "no reviewer CLI installed" when detection finds none.
   - This is advisory: external review only actually RUNS when the project's
     `external_review.enabled: true` (the sole opt-in — see Notes).
5. **Quality-ratchet weakening check.** The weakening check
   above covers `route:` only, but the `quality_gates:` block is equally
   loop-writable and every knob in it can turn the measurement cage off. Compare
   the project's `quality_gates` against the shipped `_base` values and report
   each of these as a **LOOSENING** (same classification `upgrade-profile` uses):
   - `enabled: true → false` — the cage is off. Loudest of the five.
   - `denominator_tolerance` RAISED (shipped default `0.10`; legal range
     `[0, 0.25]`). Anything outside the range is not a warning at all — the
     comparator and the rebaseline hatch REFUSE with exit 30.
   - `down_waiver_decay_days` LOWERED (shipped default `90`, minimum `30`) — a
     shorter window lets the same metric be re-waived sooner.
   - `scratch_dir` moved out of the gitignored area, or `baseline` /
     `rebaseline_log` pointed at a path that is NOT committed — the durable
     safeguard is the COMMITTED audit trail; a baseline that git never sees is
     not one.
   - a gate command that invokes `ratchet_check.py` **without `--tool-version`**.
     The version contract is not opt-in: the comparator refuses (exit 23) when the
     baseline pins a version and the flag is absent, so a gate missing the flag is
     a gate that will fail — report it as MISSING/misconfigured, not as passing.
   - **an UNCOMMITTED `_bmad/quality-baseline.json` or `_bmad/rebaseline-log.md`**
     (QA Iter5). Both are the committed signal the whole containment argument
     rests on, and both are checked against HEAD by the comparator now (exits 34
     and 26). A dirty baseline is either a rebaseline someone forgot to commit or
     a loosening in progress — say which, and say that `doctor --rebaseline`
     commits both artifacts for you:
     `git status --porcelain _bmad/quality-baseline.json _bmad/rebaseline-log.md`
   Also report `_bmad/quality-tools.yaml` (the project extension) if present:
   its entries carry **project** trust by PROVENANCE and may not declare absolute
   binaries. Validate it with
   `python3 harness/scripts/quality/run_tool.py --validate _bmad/quality-tools.yaml`
   — a non-zero exit means at least one entry is refused and is not suggestible.
6. `--reconfigure-reviewers` runs `select_reviewer.py --reconfigure` interactively
   and re-reports.
7. Print a summary table (gate → OK/MISSING). Any MISSING gate is a hard failure
   the user must fix before the loop is trustworthy.

---

## doctor --rebaseline &lt;metric&gt; (the ONE ratchet escape hatch)

The sanctioned path when a quality-ratchet gate fires on LEGITIMATE change
(a module deletion that shrank scope, a genuinely needed exclusion, a tool
upgrade). **The dev loop's contract is to ESCALATE to this, never to invoke it —
and the TTY gate is what makes an accidental self-invocation fail rather than a
guarantee that it cannot happen.** A process that deliberately allocates a pty
(twelve lines of stdlib `pty.fork()` — this repo's own e2e does exactly that to
fixture the write path) reaches the prompt. That is a known and accepted limit of
the trusted-repository model, not a claim being made and quietly broken: see the
containment paragraph below for what actually catches it.
Human-gated, deterministic, and committed. Backed by
`scripts/quality/rebaseline.py`.

**Containment — honest, TTY-only (QA Iter3).** Confirmation requires a REAL
interactive terminal (stdin AND stdout a TTY); a headless invocation (or a
TTY-mismatch — only one side a terminal) REFUSES with exit 40. A real terminal
that answers with the wrong metric id (or hits EOF) refuses with **exit 46**
instead — an operator typo is not a containment event, and automation reading 40
as "no terminal here" must not be told that. **Headless rebaseline is
UNSUPPORTED BY DESIGN.** There is no approval file, nonce, or token
of any kind. Be honest about the threat model: the dev loop runs with the user's
full filesystem permissions, so **no on-disk "approval location" is beyond its
reach** — an earlier nonce-file design was removed precisely because "whoever can
write the printed path approves" includes the loop. Containment is therefore
**best-effort within the trusted-repository model**: the TTY gate stops the
ACCIDENTAL headless self-approval; the DURABLE safeguard against a deliberate one
is the **committed audit trail** — the `_bmad/quality-baseline.json` diff and the
append-only `_bmad/rebaseline-log.md` in git history — read by the QA integrity
dimension and by kaizen. A process that fakes a TTY or edits the baseline file
directly is outside the model and is caught (if at all) by that review, not by
this prompt.

**A baseline is only ever created by MEASUREMENT** — a `doctor --suggest-gates`
run (Q3B) or a reviewed rebaseline — and is **never hand-authored** (AC-4).

*What is machine-checked, precisely.* `run_tool.py` stamps a provenance block into
the scope sidecar (`produced_by`, `measured_at`, the command hash, and the sha256
of the output it describes). Both the write path (`rebaseline.py`) and — since QA
Iter5 — the READ path (`ratchet_check.py`) REFUSE (exit **45**) an output that is
not BOUND to its sidecar: no sidecar, no stamp, or bytes that no longer match the
stamp. So an output edited or swapped after the measurement is refused, and the
denominator recorded beside it is the one that was actually measured.
*What that does NOT prove* (say it plainly rather than claim more): a
hand-authored output PLUS a hand-authored sidecar carrying
`produced_by: run_tool.py` and a matching sha256 is accepted. The stamp is a
BINDING, not a signature, and nothing in a trusted-repository model can make it
one — the same reason the approval-nonce design was deleted. The durable check on
where a baseline came from is the committed audit trail. A hand-written
aspirational baseline is also a gate that fails on day one and gets deleted; the
ratchet holds a MEASURED line.

**Flow — the doctor steps, in order.** These are what `doctor --rebaseline` runs;
none of them may be skipped:

1. **RE-MEASURE.** Run the tool through the exec-style runner so the measurement
   is real and provenanced (step 2 refuses anything else):

   ```bash
   python3 harness/scripts/quality/run_tool.py \
     --tool <id> --src <path> [--out <fresh.json>] [--lane fast|full]
   ```

   `--out` defaults to the gitignored `_bmad-output/quality/<tool>.json`. The
   runner writes the measurement AND `<out>.scope.json` (the measured file set +
   provenance stamp). A tool that exceeds its catalog budget exits **27**
   (INCONCLUSIVE / defer-full — never a silent pass); a schema-refused entry exits
   28; a path escape 29; no output 32. Any of those means STOP — there is nothing
   to rebaseline from.
2. **REBASELINE**, in a real terminal:

   ```bash
   python3 harness/scripts/quality/rebaseline.py \
     --tool <id> --metric <metric> --output <fresh.json> --tool-version <v> \
     --reason "<why>" [--story-ref <ID>] [--artifact <path>] [--no-commit]
   ```

3. **REPORT** the JSON result to the user — including `committed:` (see below) and
   `contract_delta:` (what catalog semantics this rebaseline adopted, if any).

It shows the delta (`old → new`, direction, and the CUMULATIVE scope delta vs the
watermark), asks for the explicit OK (type the metric id), re-hashes the
`config_owner`, re-records the catalog CONTRACT, recomputes the file-list hash +
watermark, then writes **`_bmad/quality-baseline.json`** AND appends
**`_bmad/rebaseline-log.md`** (append-only): metric old→new, file-scope +
watermark delta, config-hash delta, tool-version delta, catalog-contract delta,
the measurement timestamp, the stated reason, and the approver (git author).

**It then COMMITS both artifacts** (`git add` + `git commit` of exactly those two
paths — never a sweep of the working tree), because the containment argument rests
entirely on the audit trail being IN GIT HISTORY: an uncommitted baseline diff is
nothing for QA or kaizen to read, and a decay-clearing kaizen-review entry only
counts once committed (below). `--no-commit` skips it, and the JSON result always
reports `committed: true|false` with a note — so nobody can claim an audit trail
that git does not have.

**Catalog contract lock (QA Iter4, completed Iter5).** The baseline pins the
catalog's MEASUREMENT SEMANTICS for each tool — `measures`, `direction`,
`metric_kind`, `metric_extract`, `never_regress`, `measures_extensions`,
**`command`**, **`config_owner`**, `output`, `output_file`. The catalog decides
what "better" MEANS *and what gets measured*, and in a consumer project it lives
under `harness` — outside the project's git history — so "review the
committed diff" would never see a `direction:` flip that turns a regression into a
tighten-proposal, nor a `config_owner: null` that disarms the exit-22 hash lock,
nor an appended `--min-tokens 999999` that makes the tool measure nothing. (The
last two were locked in Iter5: both are schema-VALID edits that produced a
byte-identical contract under the old five-field lock, so exit 33 never fired.)
Fields that cannot loosen a verdict are deliberately NOT locked, and the omission
is recorded in `ratchet_common.catalog_contract()`: `lane`/`stacks` (placement),
`budget_*`/`on_budget_exceeded` (a breach is exit 27, never a pass),
`install_hint`, `optional`, `gaming_vectors`. If the live catalog disagrees with
the lock, the comparator REFUSES with **exit 33** naming the changed fields,
symmetrically with the `config_owner` hash lock (exit 22). A baseline carrying no
lock at all is also refused (33), and so is a live entry that does not pass schema
validation at its provenance trust — the comparator and the rebaseline hatch both
validate the entry now, not just `run_tool.py` before executing it. Adopting a
legitimate catalog change is therefore a rebaseline, logged as `contract_delta`.

**Waiver-class rules (S4/S9) — enforced by the command, each a distinct refusal:**
- A rebaseline that makes a metric **WORSE** is a **waiver**: the reason MUST name
  a story/issue id via `--story-ref`, else refused (exit 41); logged
  `direction: down (waived)`.
- A rebaseline whose **DENOMINATOR shrank beyond tolerance** is ALSO waiver-class
  regardless of metric direction: it requires `--story-ref`, counts toward decay,
  and is logged `direction: down (scope)`. **Both halves are judged, exactly as
  the comparator judges them** — the write path used to judge only the count (QA
  Iter5):
  - **COUNT**, cumulative vs the committed per-tool **WATERMARK** (largest-ever
    file count), regardless of per-step size (QA Iter3 — this catches STEPWISE
    erosion: many sub-tolerance shrinks that add up). Count-based means a rename,
    which preserves the file count, is never shrinkage.
  - **IDENTITY**, membership loss from the baseline's `file_list` (rename-resolved)
    — so a SUBSTITUTION (delete ten real modules, add ten pads, count holds) cannot
    be classified `hold` and then written in as the new baseline `file_list`,
    laundering through the sanctioned hatch exactly what exit 21 refuses.
  The watermark ratchets UP automatically and is only LOWERED as part of a
  sanctioned scope waiver. The confirmation prompt shows both the cumulative
  count delta vs the watermark and how many baseline files left scope.
- A **`never_regress`** metric (e.g. Stryker `mutation_score`) whose METRIC
  regressed additionally requires `--artifact` linking a **non-empty, git-tracked**
  validate/skeptical record, else refused (exit 42) — an artifact link is
  machine-checkable; a reason (or an empty/untracked scratch file) is not.
- Tolerance + decay window are read from the snapshot
  `quality_gates.{denominator_tolerance,down_waiver_decay_days}` (CLI flags
  override) — one source of truth. **Out-of-range knobs REFUSE loudly (exit 30),
  never silently clamp** (`denominator_tolerance` must be in `[0, 0.25]`,
  `down_waiver_decay_days` ≥ 30) so the human sees a nonsense value.
- **Decay:** 2 down-waivers on the same metric within the rolling window
  (default **90 days**) ⇒ the **third attempt is refused** (exit 43, `ratchet
  decayed — kaizen review required`); the comparator ALSO hard-fails that gate
  while decayed (`ratchet_check.py` exit 26).
  **BOTH SIDES of the decay record are AUTHENTICATED by git (QA Iter4 + Iter5).**
  The log is plain markdown in a loop-writable file, so anything the ratchet
  believes about it has to be anchored in git — on *every* path, not just the one
  a reviewer happened to demonstrate:
  - **Accrual** (what counts AGAINST the metric) is the **UNION** of the entries
    committed at HEAD and the entries in the working tree. The working tree may
    only ADD a waiver — which is strictly stricter — and can never REMOVE one, so
    `: > _bmad/rebaseline-log.md` (or rewriting it) deletes nothing the ratchet
    counts. *This was the repeat blocker:* Iter4 blocked the forged APPEND and
    left the DELETION free, so a committed 26 DECAYED became a 0 PASS by
    truncating an uncommitted file.
  - **Clearing** is committed-only: a `- event: kaizen-review` entry counts ONLY
    when present in `git show HEAD:_bmad/rebaseline-log.md`. An uncommitted
    kaizen-review clears NOTHING, on the read path (26 stands) and the write path
    (43 stands).
  If git is unavailable, accrual degrades to the working tree (never weaker than
  before) and nothing clears — conservative by design. The sanctioned sequence is:
  kaizen reviews the metric → appends the entry → **commits it**.
- **The baseline must not be LOOSENED without landing in git (exit 34, Iter5).**
  The baseline is the OTHER committed artifact the comparator reads from the
  working tree, so it gets the same treatment as the decay log. If the working-tree
  entry for a tool is looser than the one committed at HEAD — `metric_value` moved
  to the loose side, `watermark_files` lowered, `file_list` trimmed, `config_hash`
  or `tool_version` cleared, or the contract lock re-recorded — the comparator
  REFUSES with exit 34 naming the change. Only weakenings are flagged: an honest
  tighten, a brand-new tool entry, or an untracked/never-committed baseline is not
  blocked (that last one is the documented gap — commit the baseline and the check
  becomes live). `doctor --rebaseline` commits for you, so the normal flow never
  hits this.
- **Scope evidence is required (exit 31 / 45).** The denominator ratchet needs a
  real measurement, and every hole here is fail-closed because both the tool output
  and its sidecar live in the gitignored scratch area — a hole is a PASS that
  leaves nothing in the diff:
  - **exit 31 NO_SCOPE_EVIDENCE** — sidecar deleted, unreadable, missing its `files`
    list, missing its `file_list_hash` (the self-hash is MANDATORY; omitting the
    key used to skip the check), inconsistent with its own file list, or listing
    files that **do not exist on disk** (5 real files plus 1000 fabricated pads
    hashed fine and inflated the denominator). It is also 31 from the BASELINE
    side: a baseline entry with no `scope` block, or a scope with an empty
    `file_list`, used to switch the whole denominator ratchet off with a PASS —
    and an empty `file_list` additionally made the verdict narrate an identity
    check that never ran.
  - **exit 45 NOT_A_MEASUREMENT** — the sidecar exists and is self-consistent but is
    not BOUND to this output (no provenance stamp, or `output_sha256` != the
    output's bytes). Same check and same exit number as the rebaseline hatch.
- **The denominator counts only MEASURED files, and its identity is compared.**
  The scope is filtered by the catalog entry's `measures_extensions`, and the
  comparator checks BOTH the cumulative count vs the watermark AND the MEMBERSHIP
  of the baseline's file list (rename-resolved). Count alone was defeated by
  padding — delete ten real modules, add ten trivial files, the count holds and
  the metric collapses.
- **Self-approval is intentionally permitted** (single-dev prototype scope,
  recorded decision); independent approval is a team/CI-phase upgrade
  (out of scope).

**State locking (S6).** `rebaseline.py` takes `_bmad/.harness.lock` (PID +
timestamp) before writing; a second concurrent writer refuses naming the holder
(exit 44). A lock is broken ONLY when its holder PID is dead — a long-running LIVE
holder is never evicted on age alone (it is warned past 15 min).
**Who actually takes it (QA Iter4 — this list is the truth, not an aspiration):**
`rebaseline.py` is the ONE caller today, and it is the only script that writes
`quality-baseline.json` / `rebaseline-log.md`. The scripts previously named
alongside it do NOT take the lock, and that is correct rather than a gap:
`derive_dar.py` and `validate_run.py` are read-only (they derive/verify/validate
and mutate nothing), and `inject_handoff.py` writes only a per-session dedupe
scratch file from a SessionStart hook that must never block or fail. Any FUTURE
writer of `_bmad/` shared state must take this lock — extend this list when one
lands, and do not claim a writer takes it before it does. The **read-only
comparator (`ratchet_check.py`) takes NO lock** — it never writes shared state. It DOES
refuse baseline/log files carrying git conflict markers (exit 25 — merge
divergence stays a manual single-dev fix).

**Kaizen signal.** The rebaseline log is a named kaizen signal source (see
`skills/kaizen/references/signal-sources.md` §8): repeated down-waivers on a
metric surface as a failure class, not a silent bypass.

## Stryker dual-lane + runtime budgets (grill #4)

Stryker ships in the catalog with `lane: dual`:
- **`gates.full`** (default placement): incremental/full mutation at DONE.
- **`gates.fast`**: an incremental variant the Q1 orchestrator wizard toggles ON
  per run (never written back to the snapshot).

**Lane placement ships as DATA, not as gate entries (be precise about this).**
`profiles/_base.yaml` carries `quality_gates.lanes.{fast,full}` (and
`quality_gates.stack_tools` per stack), which is what survives a re-init. Q3A
ships **no `gates.fast`/`gates.full` entry** that invokes `run_tool.py` /
`ratchet_check.py`, because a gate whose tool is not installed fails `doctor` on
day one and would be deleted rather than fixed. Q3B's `suggest-gates` /
activation flow MATERIALIZES those lane lists into real gate entries at the same
moment it measures the first baselines. So: "configured for both lanes" is true
of the shipped configuration data; it is NOT yet true of any project's `gates:`.

**What ships in Q3A:** `run_tool.py` enforces the catalog's runtime budget per
lane (`budget_fast_seconds` / `budget_full_seconds`, read via
`on_budget_exceeded`). **Budget exceeded ⇒ the lane verdict is INCONCLUSIVE
(loud, distinct exit 27) — NEVER a silent pass.** That budget/exit-27 behaviour is
the only dual-lane mechanic wired in Q3A.

**Consume-in-Q3B (contract text only here, not yet wired):** the incremental
changed-file source (`changed_files_source` = `git diff` vs the story base) and
the *defer-unmappable-changes-to-the-full-lane-with-a-recorded-note* rule are
Q3B activation concerns — the catalog carries the fields, but the suggest-gates /
orchestrator-wizard flow that consumes them lands in Q3B. Full-scope mutation
stays a manual local command (document its runtime — cost honesty).

---

## upgrade-profile

Pulls improvements from the shipped profile into the project snapshot, safely.

1. Read the project `./_bmad/harness.yaml` (`extends:` names the source profile).
2. **Re-compose the shipped profile** so the diff is against the SAME
   deep-merged body `init` would produce (never against the thin stack file — that
   would spuriously show every engine block as "removed"):

   ```bash
   python3 harness/scripts/harness/compose_profile.py \
     --stack <extends> > /tmp/composed-shipped.yaml
   ```

   (First check whether a SHIPPED profile named `<extends>` exists. If it does not
   — e.g. a hand-authored snapshot whose `extends:` is provenance-only like
   `shell-module` — there is no shipped profile to compose against and nothing
   upstream to pull: say so and stop. Do NOT call `compose_profile.py` on a
   provenance-only `<extends>`; it would correctly error on the missing base.)
3. **Show a diff** between the project snapshot (minus `overrides`) and the
   **composed** shipped profile. Classify each change as a loosening or a
   tightening. **Net-new shipped keys are offered here, never force-migrated** —
   e.g. the `route:` block (the tier → mode-chain routing table as data):
   a snapshot that predates `route:` shows it as an addition in this diff, and
   **`upgrade-profile` OFFERS the `route:` key** for the user to accept via the
   normal reviewed diff. Until accepted, the idea mode uses its built-in default
   routing table, so declining the key is safe (no forced migration).
4. **Diff-scoped tightening.** Tightenings are allowed but must be flagged: they
   only apply to net-new code, never retroactively red existing code. State this
   explicitly in the summary.
5. **Ask before applying.** Never auto-apply. Present the diff and wait for an
   explicit OK. Preserve the project's `overrides` block verbatim.
6. On confirmation, write the updated snapshot and bump `profile_snapshot_version`.
   Leave the change staged for the user to commit (the gate config belongs in git
   history).
7. **Migrate the gitignore (R8-2).** If the project `.gitignore` still contains a
   wholesale `_bmad-output/harness/` ignore line, remove it and add the selective
   globs from `init` step 4 (`*.pack.md`, `*.qa.json`,
   `orchestrator-run-*.yaml` ignored; `kaizen-*.md` committed). **Re-assert the `_bmad/handoff/` scratch globs** too
   (`HANDOFF-latest.*`, `.consumed`, `.reminder`, `*.lock` ignored; `learnings-log.jsonl` +
   `.kaizen-watermark` committed). **Re-assert the `_bmad-output/arch/` globs**
   too (`_bmad-output/arch/*.skeptical-review.md` + `_bmad-output/arch/*.grill.md`
   ignored; `_bmad-output/arch/*.arch-plan.md` + `_bmad-output/arch/*.plan-validation.md`
   committed). **Re-assert the `_bmad-output/kaizen/` stub-ignore** too (P5:
   emission stubs ignored; `_bmad-output/harness/kaizen-*.md` analysis reports
   committed). **Re-assert the `_bmad-output/teach/` globs** too (P3:
   `_bmad-output/teach/**/lessons/`, `_bmad-output/teach/**/*grill*`,
   `_bmad-output/teach/**/*_draft.md` ignored; `_bmad-output/teach/**/reference/`
   + `_bmad-output/teach/**/learning-records/` + `MISSION.md` committed, with the
   two REQUIRED `!`-negations `!_bmad-output/teach/**/reference/**` +
   `!_bmad-output/teach/**/learning-records/**` after the `*grill*` glob so a
   grill-named file inside a committed dir is never silently ignored).
   **Re-assert the `_bmad-output/quality/` globs** too. Report the migration in the diff summary.

---

## Notes

- This skill only ever writes inside the current project (`_bmad/harness.yaml`,
  `.gitignore`). It never modifies the global module.
- Any change to gates that will be enforced against the project requires an
  explicit human OK first.

### The `inherit` resolve contract (locked)

Effective reviewers are resolved by the ONE shared resolver
(`scripts/lib/resolve_reviewers.py`), used by `doctor` AND every runner
(`run_external_qa.sh`, `run_external_kaizen.sh`, `run_cold_critic.sh`) so they
never disagree:

- Base = the user-level ordered list in
  `${XDG_CONFIG_HOME:-~/.config}/slots-harness/reviewers.yaml` (`reviewers:`).
- The project `_bmad/harness.yaml` `external_review.reviewers`:
  - an explicit **list** ⇒ it **REPLACES** the user-level list (replace, not
    merge);
  - the literal string `inherit`, or the key **absent** ⇒ use the user-level list.
- `opencode_model` always comes from the user-level `reviewers.yaml`
  (default `opencode-go/glm-5.2` — the funded route; NEVER `opencode/glm-5.2`,
  the Zen route that dies "Insufficient balance").

### The `enabled`-ownership rule (the SOLE opt-in)

`external_review.enabled` lives ONLY in the project `_bmad/harness.yaml` and is
the single authoritative opt-in switch. Selecting reviewer CLIs (via
`select_reviewer.py` / `--reconfigure-reviewers`) NEVER auto-enables external
review. `reviewers.yaml` holds ONLY `reviewers`, `opencode_model`,
`seeded_noninteractive` — never `enabled`. "Disabled until a CLI appears" means
an empty reviewer list + a doctor warning, NOT auto-enable.
