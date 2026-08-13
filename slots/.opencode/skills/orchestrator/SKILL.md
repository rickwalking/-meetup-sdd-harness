---
name: orchestrator
description: 'Autonomous epic dev-loop orchestrator. Drives dev-story ↔ qa across an epic''s stories in dependency (DAG) order for a configurable unattended span: discovers stories from prd-docs/sprint-status.yaml, topo-sorts by story-frontmatter depends-on (escalating cycles unbroken), gates each iteration, checkpoints via handoff every N stories / M minutes, and triggers kaizen at epic end — always human-gated. Convergence safeguards are inherited from dev-story. Use when the user says "orchestrator", "orchestrate this epic", "run the dev loop across the epic", or "autonomous dev span on <epic>".'
---

# Orchestrator

# Orchestrator — Workflow

The **autonomous epic dev-loop orchestrator**. It drives the dev↔QA loop across a
whole epic — `dev-story` to implement, `qa` to gate each iteration — in
**dependency order**, for a configurable unattended span, with **checkpoints**
(via `handoff`) so a fresh session can resume, and **escalation instead of
thrashing**. At epic end it triggers `kaizen` on the accumulated QA signal.

It composes the whole harness family — `dev-story`, `qa`, `handoff`,
`kaizen` — and owns none of their internals. In particular the **convergence
safeguards (min/max iterations, repeated-fingerprint escalation, plateau
escalation, pause-on-first-fail) are INHERITED from `dev-story`; this workflow
references them, it never duplicates or re-implements them.**

Requires `./_bmad/harness.yaml` (run `/harness init` first). Speak the
project's `communication_language`.

> **This is a REFRAME, not a port.** the upstream `orchestrator-skill` is
> board/WIP-limit routing over a ticket board. Only its *coordination essence* is
> carried here — tier routing, dependency ordering, and handoffs. The story DAG
> loop below is new (R8-4); the board/column/WIP model is deliberately NOT ported.

## Inputs

- An **epic** (a set of stories) or a **single story**, plus the
  `orchestration` block from `./_bmad/harness.yaml`.
- If no epic/story is named, discover the active epic from
  `prd-docs/sprint-status.yaml` (below). If ambiguous, ask.

## Resolve config

Read `./_bmad/harness.yaml` (composed snapshot deep-merged with `overrides`). Take
the `orchestration` block and honor **every** field:

| Key | Meaning / effect |
|-----|------------------|
| `autonomy_level` | `supervised` (shipped default) or `autonomous`. See the trust boundary below. `autonomous` is an **explicit, per-project opt-in** — never assume it. |
| `target_model` | `inherit`, or a model id to pin for the `dev-story` dev subagents. Pass it through to dev-story. |
| `qa_attempts_max` | Max QA↔fix attempts per story (mirrors `loop.max_iterations`). Passed to the per-story loop. |
| `qa_strictness` | `lite` \| `normal` \| `strict` — passed to `qa` (mapping documented in the qa workflow). |
| `checkpoint_every_stories` | Write a handoff after this many stories complete. |
| `checkpoint_every_minutes` | Write a handoff after this much wall-clock elapses. |
| `handoff_on_blocker` | If true, write a handoff whenever a story blocks/escalates (so a fresh session resumes with full context). |
| `external_review_on` | Conditions (`T3`, `high_risk`, `qa_final`) under which `qa` should engage external/consensus review (still gated by `external_review.enabled`). |
| `pause_on_first_fail` | Supervised default `true`: stop and surface a first FAIL to the human rather than grinding. |

## Pre-flight wizard (supervised default; `--no-wizard` = spec mode)

With a human present, the orchestrator runs a **3-step interactive pre-flight**
(scope → QA gates/lanes → end-of-loop external review) so each run is deliberately
configured. Unattended spans keep today's exact behavior via `--no-wizard`.

### Flag & TTY & autonomy precedence (grill #6, validate gap 2)

Whether the wizard prompts is **governed, in this precedence order** (first match
wins — cron/unattended can never hang):

1. **`--no-wizard` flag** ⇒ spec mode, **zero prompts**, byte-identical to today.
2. **Non-TTY** (stdin is not a terminal) ⇒ wizard **suppressed** (spec behavior) —
   this is why an unattended/cron invocation never blocks on stdin.
3. **`orchestration.autonomy_level: autonomous`** in the composed snapshot ⇒
   implies no-wizard **unless `--wizard` is passed explicitly**.
4. **Default (TTY + `supervised`)** ⇒ the wizard runs.

**`--wizard` cannot defeat rule 2.** First-match-wins means non-TTY is decided
before rule 3 is ever consulted, so `--wizard` re-enables the wizard only against
`autonomy_level: autonomous` **on a TTY**. Passed in a non-TTY context it is
accepted and has no effect — there is no stdin to prompt on, and honoring it
would hang exactly the unattended runs rule 2 exists to protect. Say so rather
than leaving the interaction to be inferred from the ordering.

A non-TTY invocation with no flags therefore completes with **zero prompts**,
byte-identical to the pre-Q1 behavior.

### The run record is the ONLY output; the loop executes FROM it (skeptical S7)

The wizard **never executes from conversation state.** Its **only** output is a
**typed run record** at `_bmad-output/harness/orchestrator-run-<ts>.yaml`. Every
selectable list in the wizard is generated by a **deterministic helper**
(`topo_sort.py`, `detect_reviewers.sh --all`, `select_reviewer.py --menu-json`) and
every selection is written to the record and then **validated** by
`scripts/orchestrator/validate_run.py` **before any story starts**:

```bash
python3 harness/scripts/orchestrator/validate_run.py \
  _bmad-output/harness/orchestrator-run-<ts>.yaml --project-root .
```

The loop then **executes FROM the validated record and from nothing else.** A
non-zero exit is a **refusal before any story starts** (distinct exit per class:
`3` schema, `4` unknown gate id, `5` required-gate skip without waiver text, `6`
dependency-violating scope, `7` unreadable deps — a selected story missing from
sprint-status, missing its file, or with unparseable frontmatter); surface the JSON
verdict and stop — do not proceed on an invalid record. (Exit `8` is separate: it is
`derive_dar.py`'s verify-disagreement code, not a `validate_run.py` refusal.)

### Step 1 — scope

Render `topo_sort.py`'s output (see §1: `order`, `queued`, `cycles`, and its
**stderr WARNINGs surfaced**) and offer three choices:

- **all** queued stories in DAG order,
- **first N** of that order,
- **cherry-pick** from the list.

A cherry-pick that violates a `depends-on` edge is
**REFUSED with the violated edge named** (`<story> depends-on <dep>`) — never
silently reordered. `validate_run.py`
re-checks this deterministically: a story ordered before its selected dependency,
or selected while a dependency is neither selected nor already `done`/`review`, is
a `dep_violation` (exit `6`) naming the edge.

### Step 2 — QA gates & lanes (grill #4)

Show the effective `gates.fast` / `gates.full` + `dimensions` + `qa_strictness`.
The user may:

- select **strictness** (`lite` | `normal` | `strict`),
- **disable non-required gates for this run only** (a `required: true` gate can be
  skipped ONLY with a waiver — see Required gates below),
- **place dual-lane tools per run** (e.g. Stryker: incremental in `fast` and/or
  full at DONE; default placement `full` only — the generic lane-selection
  mechanism; Stryker's own config lands in).

Deviations are recorded in the run record (`gates_skipped: [...]`,
`lanes_selected: {...}`) **AND surfaced in every verdict JSON of the run**. **Per-run
choices are NEVER written back to the snapshot** — `_bmad/harness.yaml` is
byte-identical after the run. The wizard writes only the run record; the snapshot is
read-only to it.

### Required gates (skeptical S2)

A per-gate snapshot flag `required: true` (documented in `profiles/_base.yaml`)
marks a gate that **cannot be wizard-skipped without an explicit waiver** whose text
lands in the committed story Dev Agent Record. `validate_run.py` refuses a run
record that skips a required gate with no waiver text (exit `5`). A DONE transition
with a required gate skipped and no committed waiver ⇒
**the loop REFUSES DONE** — it does not round a required-gate-skipped story up to a
pass.

### Step 3 — external review picker (grill #7)

Render the full catalog table via `detect_reviewers.sh --all` (installed/absent +
capabilities), surfaced for the wizard by:

```bash
python3 harness/scripts/lib/select_reviewer.py --menu-json
```

The user picks a **CLI + model**. The model list is the static catalog
`known_models` **merged with a live probe** where the CLI supports listing; **probe
failure degrades silently to the static list**. Availability is **installed AND
runnable** — a present-but-non-runnable binary (e.g. `claude`, whose recursion
footgun keeps it `runnable: false`, or `aider`) is NOT a selectable reviewer, so
`--menu-json`'s `any_installed` flag counts only installed runnable entries. **Zero
runnable CLIs detected ⇒ the step renders "none available", the run proceeds, and the
record notes it** (`reviewer.cli: none`).

The selection **NEVER writes `reviewers.yaml`** (R8-1 — the picker is read-only;
`--menu-json` writes no file) and **NEVER flips `external_review.enabled` globally**.
The per-run choice recorded in the run record **IS** the explicit human opt-in for
that run — nothing is persisted to user or project config.

### Run record schema (contract)

`_bmad-output/harness/orchestrator-run-<ts>.yaml` (gitignored scratch, resumable):

```yaml
schema_version: 1
run_id: orchestrator-run-<ts>
created_at: "<ISO-8601>"
epic: <epic-id>
scope:
  mode: all | first_n | cherry_pick
  story_ids: [<id>, ...]          # ordered — the exact stories this run drives
strictness: lite | normal | strict
gates_skipped:                    # [] when nothing skipped
  - { id: <gate-id>, lane: fast | full, waiver: "<text if the gate is required>" }
lanes_selected:                   # {} when no dual-lane placement chosen
  <tool>: [fast, full]
reviewer:
  cli: <catalog-id> | none        # `none` ⇒ zero CLIs / declined
  model: <model-id> | null
```

### Authority model (grill #5, skeptical S2/S7)

**One authority per lifecycle stage:**

- **Execution / resume / replay** — the **validated run record is the SOLE input**.
- **Audit / merge review** — the committed **DAR summary**, which is
  **DERIVED one-way from the run record by the loop** (never hand-authored). It carries:
  skipped gate ids, lane selections, strictness, reviewer CLI + model, and — for
  every skipped gate carrying a waiver — a **`#<sha256[:12]>` digest of the waiver
  text**. Without that digest the required-gate waiver existed only in the
  gitignored run record, so a run could validate and reach DONE with nothing
  durable to review; the digest binds the committed line to the exact text, and
  editing the scratch waiver afterwards makes `--verify` disagree (exit `8`).

The derivation is done by a deterministic helper, **not by hand** — the loop
generates the committed one-line summary FROM the validated record:

```bash
python3 harness/scripts/orchestrator/derive_dar.py \
  _bmad-output/harness/orchestrator-run-<ts>.yaml --project-root .
```

On **resume**, re-derive and `--verify` the committed line against the record:

```bash
python3 harness/scripts/orchestrator/derive_dar.py \
  _bmad-output/harness/orchestrator-run-<ts>.yaml --project-root . \
  --verify --dar "<the committed DAR summary line>"
```

On **disagreement between the record and the DAR summary** (tampering or drift),
`derive_dar.py --verify` exits non-zero (`8`) naming BOTH lines; **neither wins
silently: the loop REFUSES to resume and escalates, naming both artifacts.** The DAR
summary is a derived audit trail, not a second source of truth. (`derive_dar.py`
validates the record first, so a DAR can never be derived from an invalid record.)

### Replay (skeptical S7 + R6 precision)

`--replay <run-record>` **re-enters the same code path** and re-executes
**decision-identically** — same scope, lanes, strictness, reviewer + model,
thresholds — from the same validated record. It is validated first, exactly as a
fresh wizard record is; an invalid record (e.g. a required gate skipped with no
waiver) is **refused before any story starts**. Replay is **decision-identical, NOT
byte-identical**: tool outputs and LLM dev iterations are not byte-deterministic and
this workflow does not claim they are — what replay guarantees is that every
configuration decision is identical and every deterministic comparator sees the same
thresholds.

## 1. Story discovery + DAG (deterministic)

Story ordering is **computed, not guessed** — call the deterministic helper so the
execution order is reproducible instead of LLM-sorted:

```bash
python3 harness/scripts/orchestrator/topo_sort.py \
  --project-root . --json
```

It reads `prd-docs/sprint-status.yaml` + each story's
`docs/stories/<id>.md` frontmatter and emits
`{order, queued, cycles, independent}`:

**Read and surface `topo_sort.py`'s stderr WARNINGs before sequencing** — the JSON
you consume is stdout, but the helper writes `WARNING` lines to stderr for a
missing story file or bad frontmatter (a story whose deps could not be read is
defaulted to independent, which could run it out of order). Do not swallow them:
capture stderr, relay any WARNING to the human, and treat a flagged story with
caution rather than sequencing it blindly.

- **Discovery.** In-scope stories are those with status `ready-for-dev` **or**
  `in-progress`. `in-progress` stories are **included** in discovery/resume
  (R8-4) so an interrupted epic re-picks up its live work.
- **DAG.** Dependency edges come from story frontmatter
  `depends-on: [<story-id>, ...]` (alias `blocked-by:`; the two are unioned). The
  ids are **story-id-agnostic** — no ticket-id-shape assumption. A **missing
  key ⇒ the story is independent**.
- **`order`** is the topological order the orchestrator follows.
- **`queued`** stories have a dependency **not yet `done`/`review`** — they are
  **queued, not started**. A story becomes startable only once every
  `depends-on` target is `done`/`review`.
- **`cycles`** — a dependency **CYCLE is reported and it is NEVER auto-broken;
  it ESCALATES.** Do not pick an edge to drop, do not reorder to "resolve" it —
  surface the cycle members to the human and stop that sub-graph. The rest of the
  DAG may still proceed.

If `topo_sort.py` reports a cycle, **report it + ESCALATE (no auto-break)** before
starting any story that is part of or downstream of the cycle.

## 2. Per-story loop

For each story in `order` (skipping `queued` stories until their deps clear):

**`queued` is a snapshot, so re-derive it after every terminal transition.** The
`order`/`queued` split came from the status read at scope time; in a chain
`A → B → C`, B and C are both queued at that moment and merely skipping them
never re-evaluates B once A reaches `review`. So after each story reaches a
terminal state (`review`, or BLOCKED), **re-run `topo_sort.py`** and recompute
`order`/`queued` from the updated `sprint-status.yaml` before picking the next
story. The span may only stop when a full pass produces no runnable story —
otherwise a single span would process A and leave B and C untouched despite
their deps having cleared. Re-running is also what keeps the DAG honest if a
story's status changed outside the loop.

1. **Run `dev-story`** on the story, passing `autonomy_level`, the resolved
   `target_model`, and `qa_attempts_max`. `dev-story` runs its own wave loop
   and **gates each iteration with `qa`** (at `qa_strictness`). It emits a
   per-iteration verdict JSON (`_bmad-output/harness/<story-id>.qa.json`).
2. **Consume the verdict** dev-story converged to:
   - **PASS** → the story reaches `review`; move to the next story.
   - **WARN** → dev-story already tried to fix; on residual WARN, record it and
     proceed per policy (surface at epic end).
   - **FAIL** → dev-story attempts fixes within `qa_attempts_max`.
   - **repeated-fingerprint / plateau** → **ESCALATE** (these safeguards are
     inherited from `dev-story`, not re-implemented here).
3. **A blocked story never silently passes.** When a story blocks (a real
   first-FAIL under `pause_on_first_fail`, an escalation, or `qa_attempts_max`
   exhausted without green):
   - **`supervised`** → **pause** and surface the blocker to the human with
     context. Do not advance the story to `review`.
   - **`autonomous`** → **record** the blocker in the story's Dev Agent Record,
     write a handoff (`handoff_on_blocker`), and **continue with the next
     independent story** — the blocked story stays out of `review`. It is
     recorded + handed off, **never silently marked pass.**

   In neither mode is a blocked/unverified story rounded up to a pass.

## 3. Checkpoint cadence → `handoff`

Track stories-completed and elapsed minutes. When **either**
`checkpoint_every_stories` stories have completed **or**
`checkpoint_every_minutes` have elapsed (whichever first), run **`handoff`**
to write `_bmad/handoff/HANDOFF-latest.{md,json}`. This is what makes an
unattended span **resumable**: a fresh session (post-`/clear` or a new window) is
auto-re-seeded by the SessionStart hook and continues the epic from the story
checkboxes + the latest handoff. Also checkpoint on any blocker when
`handoff_on_blocker` is true.

**Resuming a span:** re-running the orchestrator re-discovers scope (including
`in-progress` stories), reads each story's Dev Agent Record + the latest handoff,
re-runs `topo_sort.py`, and continues from where the DAG left off — completed
stories are already `review`, so they drop out of scope naturally.

## 4. Epic end — `kaizen` + the human gate (ALWAYS)

When every startable story has reached `review` (or is escalated):

1. **Trigger `kaizen`** (`incident` for a single story, `sweep` for the
   epic) on the accumulated QA signal (`_bmad-output/harness/*.qa.json`, the loop
   trajectory, Dev Agent Records). Kaizen clusters recurring failure classes into
   ratchet-gated proposals and **stops at its own human approval gate**.
2. **The epic ALWAYS human-gates at the end.** Two gates, both human:
   - the **story → `review`** transition is where the human reviews and **merges**
     — this module ships **no `release-manager` skill**; that is out of scope and
     **the human merges**;
   - the **kaizen approval gate** — nothing kaizen proposes is applied without an
     explicit human OK.

   Even in `autonomous` mode these gates are **never** skipped. Autonomous shortens
   the *supervision within* a span; it never removes the epic-end human gate.

## Trust boundary (document + honor)

- Shipped default is **`autonomy_level: supervised`**. **`autonomous` is an
  explicit, per-project opt-in** — set deliberately in a project's snapshot
  `overrides`, never assumed by this workflow.
- **Autonomous ≠ unsupervised.** The loop **always human-gates at epic end** via
  the story → `review` transition **and** the kaizen approval gate. No auto-merge,
  no auto-applied kaizen, no `release-manager`.
- **A blocked story never silently passes** (see §2.3): supervised pauses,
  autonomous records + continues-with-handoff. Both keep the blocked story out of
  `review`.
- External CLIs (when `external_review_on` engages QA's external mode) run through
  the guarded worktree and are re-validated locally — advisory, never
  authoritative (owned by `qa`).

## Notes

- The orchestrator only ever edits the project and its BMAD state (story files,
  `sprint-status.yaml`, `_bmad-output/harness/`, `_bmad/handoff/`). It never
  touches the global module.
- It **does not duplicate** dev-story's convergence safeguards or qa's judgment —
  it sequences and checkpoints; the sub-skills own the loop and the verdict.
- `topo_sort.py` is stdlib-only and deterministic; prefer it over reasoning about
  order in-context, so two runs of the same epic sequence identically.
