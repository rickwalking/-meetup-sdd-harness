---
name: qa
description: 'Blind-packet QA for a BMAD story. Runs the project profile''s deterministic gates first, then three stack-agnostic judgment dimensions (acceptance-criteria coverage, orphan/unfinished code, integrity/anti-gaming) via parallel blind subagents, and emits a PASS/WARN/FAIL verdict with fingerprinted findings. Optional external or multi-model consensus review. Use when the user says "qa", "qa this story", "run harness QA", or "review this diff against the story".'
---

# QA

# QA — Workflow

Deterministic gates first, judgment second. Produces a reproducible verdict for a
BMAD story's current diff. This is the QA half of the harness; `dev-story`
calls it once per loop iteration, but it also runs standalone.

Requires `./_bmad/harness.yaml` (run `/harness init` first). Speak the
project's `communication_language`.

## Inputs
- A story id (or the story file under `docs/stories/`). If none is given, infer
  from `prd-docs/sprint-status.yaml` (the entry marked `in-progress`) or ask.
- The diff under review (working tree vs the story's base). Default: uncommitted +
  committed changes on the current branch.

## Resolve config
Read `./_bmad/harness.yaml`. Resolve the effective config = snapshot deep-merged
with `overrides`. From it take: `gates`, `dimensions`, `integrity_patterns`,
`high_risk_areas`, and `external_review`.

## `qa_strictness` mapping (orchestration)

When driven by `orchestrator`, the `orchestration.qa_strictness` field selects
how much of the procedure below runs. It scales COST, never the ratchet — a
stricter level only ever ADDS layers:

| `qa_strictness` | What runs |
|-----------------|-----------|
| `lite` | **Fast gates + the `integrity` dimension only.** Deterministic `gates.fast` (step 2) plus the anti-gaming `integrity` check (step 3). Cheapest; used for hotfix/T1 iterations. |
| `normal` (default) | **`lite` + the full 3 judgment dimensions.** Adds `ac_coverage` and `orphan` (the complete step 3, all three dimensions in parallel, blind). |
| `strict` | **`normal` + external/consensus review on `qa_final` + cold-critic on the plan.** At DONE, engage `external_review` / consensus (step 6) on the final packet, and additionally run the architect cold critic (`run_cold_critic.sh`) over the plan. Reserved for T3 / high-risk. |

The level maps to which steps execute; the merge rules (step 4) and the ratchet
are identical at every level — a lighter level never rounds a blocker up to PASS,
it only skips the more expensive judgment/external layers.

## Declared `mode:` ratchet
Every verdict MUST declare **how it was reviewed** — a process ratchet ported from
the upstream project. The verdict JSON carries a top-level
`mode:` field whose value is exactly one of:

| `mode:` value | Meaning |
|---------------|---------|
| `external` | Reviewed by an independent external CLI session (`run_external_qa.sh`). **Default / required** for agent-authored or same-session work: bias-free QA must not depend on a human asking. |
| `self` | Reviewed in-session by blind-packet subagents (allowed only for genuinely independent / human-authored work). Honesty is a **human-reviewer** judgment — there is no session identity in any file to verify mechanically. |
| `self-fallback (<reason>)` | The external toolchain was **all unavailable**; QA fell back to in-session review. **State the reason** in parentheses, e.g. `self-fallback (opencode hung, codex over quota, cursor absent)`. A tool outage must not be a hard block. |

A verdict that omits `mode:` or uses a value outside
`{external, self, self-fallback}` is malformed — treat it as INCONCLUSIVE, never
round it up to PASS.

## Procedure

### 1. Shared research pack (build once, reuse)
Spawn a single read-only Explore subagent to build a compact context pack for the
changed area (entry points, the touched modules, the relevant tests). Cache it at
`_bmad-output/harness/<story-id>.pack.md`. On later iterations, refresh only the
files that changed. This pack is the dominant token cost — all dimension
subagents reuse it instead of re-exploring.

### 2. Deterministic gates (fast)
Run every gate under `gates.fast`, **NORMALIZING each gate value** (extended-form
execution contract,): a gate value is EITHER a command **string** (run it
directly) OR a **mapping** `{ cmd: "<command>", required: true }` (run its `cmd`;
the `required` flag governs skip-ability, not execution). Run the resolved command
exactly as written — never treat the mapping literally as a command. Capture
pass/fail + a short tail of output per gate. No LLM in this step — the gate result
is reproducible. (The full gate set runs at DONE, driven by `dev-story`; the
same normalization applies to `gates.full`.)

### 3. Three judgment dimensions (parallel, blind)
Launch the configured `dimensions` as subagents **in a single message, in
parallel**. Each is a blind packet: it receives only {research pack + the diff +
the story acceptance criteria}. No loop chat history, no authorship.

- **ac_coverage** — Does every acceptance criterion have a test exercising it
  (happy path + at least the obvious edge/failure)? List ACs with no test.
- **orphan** — In the diff: dead code, stubs, `TODO`/`FIXME`, half-built paths.
- **integrity** — Net-new matches of `integrity_patterns` (anti-gaming): added
  suppressions, skipped/`.only` tests, loosened thresholds, banned relative
  imports. Diff-scoped: pre-existing matches are reported, never blocked.

### 4. Merge → verdict
- Any `gates.fast` FAIL ⇒ `FAIL`.
- Any net-new `integrity` blocker ⇒ `FAIL`.
- Else, unresolved high-severity findings ⇒ `WARN`; nothing material ⇒ `PASS`.
- Inconclusive or skipped material gate ⇒ never round up to PASS.

### 5. Fingerprint findings
Give each finding a stable fingerprint = hash(file + rule/dimension + normalized
message). `dev-story` uses these to detect oscillation and plateau.

### 6. External / consensus review — the REAL runner
Only if `external_review.enabled` and `use_in` includes `qa_final` (typically at
DONE, not every iteration — controls cost). This orchestration is not aspirational:
it drives a real external CLI through the guarded worktree.

**`mode: single`** — run one external CLI as a blind packet through the shared
runner:
1. Build the prompt per `references/external-qa.md` (mandatory: skill pointer,
   commit-pinned scope, read-only + verification-commands allowance, accepted-gaps
   context, tool-call budget, and the required final `QA_VERDICT: PASS|WARN|FAIL`
   line). Include the **Phase-0 gate reproduction** instruction — the reviewer
   runs the gates itself, not trusting the dev summary.
2. Call the real runner:
   ```bash
   bash harness/scripts/qa/run_external_qa.sh \
     <prompt-file> _bmad-output/harness/<story-id>.ext.qa.md [--reviewer <id>]
   ```
   It resolves the effective reviewer via the ONE shared resolver
   (`scripts/lib/resolve_reviewers.py`, R8-3), runs inside the worktree guarded
   detached worktree (it cannot move your HEAD/branch or touch the working tree),
   extracts `QA_VERDICT` **from the final non-blank line only** (a full-line
   `^QA_VERDICT: PASS|WARN|FAIL$` match — trailing prose that merely mentions a
   verdict does NOT count, so a WARN report cannot be silently rounded up to PASS;
   anything else ⇒ INCONCLUSIVE) plus a findings JSON block (an unparseable
   findings block emits a visible `WARN` and is dropped — the verdict still
   governs), copies both back from `/tmp` scratch, and maps the verdict to its
   **exit code**:
   `0 PASS · 10 WARN · 20 FAIL · 30 INCONCLUSIVE · 3 no-CLI · 4 guard-trip · 5 empty`.
   Capture the exit code and branch on it — do **not** re-parse the markdown.
   - **exit 30 (INCONCLUSIVE)** = the reviewer produced output but no parseable
     `QA_VERDICT`. This is its OWN loud failure; **NEVER round it up to PASS**.
     Re-run or fall back.
   - **exit 3 (no CLI)** = the external toolchain is all unavailable → fall back
     to a fresh internal blind subagent and declare `mode: self-fallback (<reason>)`.
   - **exit 4/5 (guard-trip / empty)** = loud failure; do not accept a verdict.
   Declare `mode: external` on a clean external verdict.

**`mode: consensus`** — follow the embedded consensus methodology (canonical copy:
`harness/assets/consensus-prompt.md`). Fill each panel
seat with an available external CLI (each seat via `run_external_qa.sh`), else an
internal blind subagent; run the stances (`against`/`neutral`/`for`) in parallel;
distill by `quorum`; ties fall to `tie_break` (`fail_safe`). The external/consensus
verdict counts toward the QA result here; declare `mode: external`.

## Output
Write the verdict to `_bmad-output/harness/<story-id>.qa.json`. It MUST carry the
declared `mode:`:
```json
{ "verdict": "PASS|WARN|FAIL", "mode": "external|self|self-fallback(<reason>)",
  "iteration": <n>,
  "gates": { "lint": "PASS", "typecheck": "PASS", "test_changed": "PASS", "format": "PASS" },
  "gates_skipped": [ { "id": "format", "lane": "fast" } ],
  "lanes_selected": { "stryker": ["full"] },
  "findings": [ { "id": "F1", "dim": "ac_coverage", "severity": "high",
                  "fingerprint": "…", "ac": "AC-3", "file": "…:42",
                  "problem": "…", "fix": "…" } ],
  "summary": { "blocker": 0, "warning": 1, "suggestion": 2 } }
```

When an **orchestrator run record is in effect**, the verdict JSON MUST
surface the run's deviations so a skip is never invisible: `gates_skipped: [...]`
(the per-run disabled gates from the validated record) and `lanes_selected: {...}`
(the per-run dual-lane placement). Absent a run record these are `[]` / `{}`. These
mirror the run record — the loop derives them one-way from it, never hand-authored.
A verdict JSON missing `mode` (or with a value outside
`{external, self, self-fallback}`) is malformed. When run standalone (not inside
the loop), also write a human-readable summary into the story's review section and
tell the user the verdict + declared mode + top findings.

Full external runbook (tool notes, live progress monitoring, verdict loop):
`../qa/references/external-qa.md`.
