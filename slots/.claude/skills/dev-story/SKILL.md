---
name: dev-story
description: 'Autonomous "converge to green" dev loop for a story. Implements toward the acceptance criteria, runs qa each iteration, and uses convergence safeguards (min/max iterations, fingerprint and plateau escalation, pause on first blocker) while updating story state in place. Use when the user says "dev-story", "dev this story with the harness", or "run the harness dev loop on <story>".'
---

# Dev Story

# Dev Story — Workflow

An autonomous wave loop that drives a BMAD story to a green QA verdict, with
safeguards so it never thrashes the codebase. The harness does not own state — it
operates on BMAD's: the story file, `prd-docs/sprint-status.yaml`, and the story's
Dev Agent Record.

Requires `./_bmad/harness.yaml` (run `/harness init` first). Speak the
project's `communication_language`.

## Inputs
- A story id/file. If none given, pick the `ready-for-dev` story from
  `prd-docs/sprint-status.yaml`; if ambiguous, ask.
- **Orchestratable inputs (optional, from `orchestrator`).** When driven by
  the orchestrator, this loop also accepts, from the snapshot's `orchestration`
  block: `autonomy_level` (`supervised` | `autonomous`) and `target_model`
  (`inherit`, or a model id to **pin for the dev subagents**). Passed through, they
  let a whole epic run unattended; absent, the loop runs interactively as before.

## Resolve config
Read `./_bmad/harness.yaml` (snapshot + overrides). Take `tiers`, `gates`, `loop`
(`min_iterations`, `max_iterations`, `pause_on_first_fail`,
`escalate_on_repeat_finding`, `escalate_on_plateau`), and `high_risk_areas`. If an
`orchestration` block is present (or values were passed in by the orchestrator),
also take `autonomy_level` and `target_model` and honor them: pin `target_model`
on the dev subagents when it is not `inherit`; under `autonomy_level: autonomous`
a blocker is **recorded + handed off + returned to the orchestrator as `BLOCKED`**
(never silently passed, and never "keep grinding this story"), while `supervised`
pauses on a blocker for a human. See **On BLOCKED** below — `autonomous` changes
*who decides what happens next*, not whether this loop stops on a blocker.

## Resume from checkpoint
This loop is **resumable**. On (re-)entry for a story that is already
`in-progress`, resume rather than restart:
1. Read the story's **Dev Agent Record** and **Tasks/Subtasks** checkboxes in
   `docs/stories/<id>.md` — they record what changed, which ACs are met, and the
   last verdict. Continue from the first unchecked box.
2. Read the **latest handoff** `_bmad/handoff/HANDOFF-latest.md` (+ `.json`) if
   present — the orchestrator writes one at each checkpoint, so a fresh session
   picks up in-flight state (branch, WIP, landmines, next steps) without
   re-deriving it. **`HANDOFF-latest.*` is project-global, not per-story**, so
   check identity before restoring anything from it: read the `.json` and
   confirm `current_state.active_story` is the story being resumed. Only on a match may
   you restore branch, WIP, next steps and blockers. **On a mismatch (or when
   the JSON does not name a story), treat it as general context only** — never
   adopt another story's branch or blockers as this story's state.
3. Re-run from the current iteration count; do not re-do completed subtasks.
This is what lets `orchestrator` checkpoint mid-epic and have a fresh session
continue exactly where the loop left off.

## Tier gate
Read the story's tier. If the tier has `loop: false` (e.g. T0 trivial),
implement, run one `gates.fast` pass, update the story, and stop — no loop. Do not
add ceremony to trivial work.

**Gate value normalization (extended-form execution contract,).** Wherever
this loop runs `gates.fast`/`gates.full` (the tier gate above and the wave loop's
`gates.full` at DONE), a gate value is EITHER a command **string** (run directly)
OR a **mapping** `{ cmd: "<command>", required: true }` — run its `cmd`, and treat
the `required` flag as governing skip-ability (a required gate cannot be
wizard-skipped without a committed waiver), never as part of the command. `qa`
applies the same normalization for `gates.fast`.

## Wave loop
Move the story to `in-progress` in `sprint-status.yaml`. Then, for
`i = 1..max_iterations`:

1. **Implement** toward the acceptance criteria not yet met, plus any blockers
   from the previous iteration's verdict.
2. **Commit this iteration** with a clear WIP message (e.g.
   `wip(<story>): iter <i> — <prev verdict>`). Every iteration leaves a reviewable
   diff; the convergence is a readable git trail, not a mystery blob.
3. **Run QA** via the `qa` procedure for this story's current diff. Take its
   verdict JSON (`_bmad-output/harness/<story-id>.qa.json`) and its fingerprints.
4. **PASS and `i >= min_iterations`** → run a verify-only round (QA on changed
   files only). If it also passes, run `gates.full`; if those pass → **DONE**.
   (`min_iterations` ≥ 2 means never trust a single green pass.)
5. **First FAIL and `pause_on_first_fail`** → stop and surface the blocker to the
   human. A real blocker on the first try is worth a human look before grinding.
6. **Repeated fingerprint** (a finding seen in a prior iteration recurs) and
   `escalate_on_repeat_finding` → **ESCALATE**: the loop can't fix this; hand it
   to the human with context.
7. **Plateau** (finding count did not decrease vs the previous iteration) and
   `escalate_on_plateau` → **ESCALATE**: no progress, stop burning iterations.
8. **Record progress in BMAD state every iteration**: tick the story's
   Tasks/Subtasks checkboxes, append to the Dev Agent Record (what changed, files
   touched, current verdict). This is what makes the loop resumable — if
   interrupted, re-running continues from the checkboxes.

If `max_iterations` is reached without DONE, stop and escalate with a summary of
what's still failing.

## On BLOCKED

Rules 5–7 and iteration exhaustion all end the loop **without** DONE. That
outcome has one name — **`BLOCKED`** — and one shape, regardless of
`autonomy_level`:

1. Leave the story `in-progress` in `sprint-status.yaml`. A blocked story is
   never moved to `review`.
2. Append the reason to the Dev Agent Record: which rule fired
   (`pause_on_first_fail` / repeated fingerprint / plateau / `max_iterations`),
   the offending fingerprints, and the last verdict JSON path.
3. Checkpoint via `handoff` so a fresh session can resume from here.
4. Return `BLOCKED` **to the caller** with that summary:
   - **`supervised`** → the caller is the human: stop and surface it.
   - **`autonomous`** → the caller is `orchestrator`: return `BLOCKED` and
     stop. Only the orchestrator decides whether the span moves to another
     story — this skill never advances to a different story on its own, and
     never re-enters the loop on the same story after `BLOCKED`.

## On DONE
- Write the final QA verdict into the story's review section.
- Move the story to `review` in `sprint-status.yaml`.
- Summarize for the user: iterations used, final verdict, files touched, any
  residual WARN-level findings to look at.

## Notes

- *Dev Agent Record* (and Tasks/Subtasks) are standard sections of the BMAD story
  file itself — the dev agent updates them in place during implementation. See the
  BMAD METHOD dev agent docs for the schema; this loop just writes to those
  existing sections, it does not define new state.
- The loop only ever edits the project and its BMAD state. It does not touch the
  global module.
- **Machine-readable per-iteration verdict JSON** is already emitted every
  iteration to `_bmad-output/harness/<story-id>.qa.json` (see step 3 + the qa
  workflow's Output schema). `orchestrator` consumes exactly this — no new
  format is introduced for orchestration.
- **Run-record deviations surface in the verdict.** When an orchestrator
  run record is in effect, the loop passes its per-run deviations through to every
  verdict JSON — `gates_skipped: [...]` and `lanes_selected: {...}` — so a skip is
  never invisible in the loop trail. These are **derived one-way from the validated
  run record**, never hand-authored.
- **DAR summary is derived, not authored.** On DONE, the one-line Dev
  Agent Record summary the orchestrator appends per touched story is **derived
  one-way from the run record by the loop**: skipped gate ids, lane selections,
  strictness, reviewer CLI + model. A **required gate skipped with no committed
  waiver ⇒ the loop REFUSES DONE** (the run record cannot validate; see
  `validate_run.py`).
- High-risk stories (touching `high_risk_areas`) are where enabling
  `external_review` / consensus in QA pays off; mention it if the story qualifies
  and review is disabled.
