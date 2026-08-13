---
name: kaizen
description: 'Human-in-the-loop self-improvement for the harness. Reads the loop trajectory and QA findings, clusters recurring failure classes, and proposes improvements (skill reliability, project rules, gates, anti-Goodhart enforcement, token-anxiety detection) through a draft → pending → active lifecycle, gated by the ratchet invariant and a seeded-violation test. Never auto-applies. Use when the user says "kaizen", "run kaizen", "improve the harness", or "retrospective with evidence".'
---

# Kaizen

# Kaizen — Workflow

Closes the harness feedback loop: turn recurring failures into enforced
improvements, without ever auto-modifying anything. Built to be safe first —
every proposal is human-gated and every rule must prove it enforces something.

Ported from the the upstream project kaizen-skill, adapted to
the single `_bmad/` + `_bmad-output/` state tree.

Requires `./_bmad/harness.yaml`. Speak the project's `communication_language`.

## THE INVARIANT — ratchet up, never down

> **Every proposal must raise or hold the quality bar. A proposal that loosens a
> threshold, adds an ignore/suppression, weakens a gate, or removes a check is
> rejected by construction.** The fix for "tests keep failing the mutation gate"
> is stronger tests or a refactor — never a lower gate.

This mirrors `qa`: QA stops a developer gaming a gate inside one PR; Kaizen
stops the *rules themselves* from being gamed over time. Synthesis (Phase 3) and
the mandatory re-validation (Phase 3.5) drop any DOWN-ratchet proposal and record
why. Retiring a **stale or wrong** lesson is NOT a loosening — it is allowed and
encouraged; the ratchet protects quality, not the raw rule count.

## Cadence & modes

Default trigger is per-epic, alongside `bmad-retrospective`: Kaizen is the
retrospective with evidence. It is never continuous and never auto-applies.

| Mode | Invoke | When |
|------|--------|------|
| **incident** (default) | `/kaizen <story-id>` or `<PR#>` | one story/PR/failure produced a finding worth generalizing |
| **sweep** | `/kaizen sweep` | scheduled (weekly) — aggregate accumulated signal across the repo for patterns |
| **session** | `/kaizen session` | mine accumulated **session learnings** (the smart-handoff loop) — propose improvements from what sessions actually discovered, not just QA artifacts |

### Execution model — local vs external (cost)

Every mode can run two ways:

- **local** (default): the analysis subagents run in this session.
- **external** (`/kaizen <scope> external`): the token-heavy analysis
  (Phases 0–2) is offloaded to a cheaper external LLM CLI through
  `harness/scripts/kaizen/run_external_kaizen.sh`,
  which shares the hardened runner mechanics
  (`harness/scripts/lib/external_agent.sh`: guarded
  detached worktree, tool fallback, OpenCode hang-recovery) and resolves the
  effective reviewer through the ONE shared resolver
  (`scripts/lib/resolve_reviewers.py`, R8-3). The external run is **read-only**
  and produces the plan + a proposals block; the main session then does the
  steps that MUST stay trusted and local: **Phase 3.5 invariant re-validation →
  Phase 3.6 external skeptical → Phase 4 approval → Phase 5 emission.**
  Full runbook + prompt contract:
  `../kaizen/references/external-kaizen.md`.

  > **Defense in depth:** the main session ALWAYS re-validates the ratchet
  > invariant on the returned proposals (drop anything that loosens a gate) —
  > the external model's self-assessment is advisory, never authoritative.

Unlike QA (where external = *bias* reduction), here external = *cost* reduction;
the trade is identical — **the trusted, repo-writing, human-gated steps stay local.**

## Session mode — close the handoff → improvement loop

`/handoff` (the memory arm, P1) distils every session's problems, landmines,
and decisions into an append-only feed at `_bmad/handoff/learnings-log.jsonl`,
with `_bmad/handoff/.kaizen-watermark` marking the newest record kaizen has
processed. Kaizen **owns** that watermark.

`/kaizen session`:
1. Reads every record in `_bmad/handoff/learnings-log.jsonl` **newer than the
   watermark** `_bmad/handoff/.kaizen-watermark` (this is a first-class Phase-0
   signal source — see `references/signal-sources.md` §6).
2. Clusters them into improvement classes and runs the SAME pipeline below
   (research → parallel analysis → synthesis → 3.5 re-validation → 3.6 skeptical
   → **approval** → emission).
3. **Advances the watermark ONLY after the human gate** (Phase 4) — either after
   approval/emission, or on a *documented abort* (record the abort reason and the
   watermark value in the report). Never advance the watermark before the human
   gate: an un-gated advance would silently drop learnings that were never acted
   on.

Advance the watermark to the newest processed record's `created_at`:
```bash
tail -n 1 _bmad/handoff/learnings-log.jsonl \
  | python3 -c "import json,sys;print(json.load(sys.stdin)['created_at'])" \
  > _bmad/handoff/.kaizen-watermark
```

A learning maps to enforcement the kaizen way:
- a `problem` with `status: open|workaround` → a stronger gate/lint rule /
  `integrity_patterns` entry that prevents the class (never a one-off patch);
- a `landmine` → a `CLAUDE.md` / `AGENTS.md` / `docs/` guard so the next session
  cannot step on it;
- a recurring `decision` → an ADR under `docs/decisions/`.

The ratchet invariant still governs: a learning never justifies *loosening* a
gate — the fix is always a stronger rule, doc, or test.

## Signal sources

Gather, do not invent. Full source list + clustering commands + the mandatory
**§0 measurement rigor** (word-boundary/AST patterns, verify "gate today" claims
against the real gate script, triage detector false positives):
`../kaizen/references/signal-sources.md`.
In short:
- The loop trajectory + QA verdicts under `_bmad-output/harness/*.qa.json`
  (recurring findings, oscillations, plateaus).
- The story Dev Agent Records and review sections for the epic.
- CodeRabbit / PR review comments (`gh pr view --comments`).
- Existing `CLAUDE.md` / project rules to avoid proposing what already exists.
- Session learnings (`_bmad/handoff/learnings-log.jsonl`) in `session` mode.

## Pipeline

All artifacts live under `_bmad-output/harness/kaizen-<id>.*` where `<id>` is the
story/PR for incident mode, or a date stamp (e.g. `sweep-2026-07-23`,
`session-2026-07-23`) for sweep/session.

### Phase 0 — Signal collection (one collector subagent)
Gather from every source and **cluster into failure classes** (recurring
patterns), not a flat list of incidents. Apply the §0 measurement rigor. Write
`_bmad-output/harness/kaizen-<id>.signal.md`: each class with **frequency,
severity, example `file:line` refs, and which gate (if any) should have caught
it**. Rank by frequency × severity. A class needs corroboration — a single
occurrence is a note, not yet a candidate rule.

### Phase 1 — Research pack (one read-only Explore subagent)
Reuse the QA shared-pack pattern. Write
`_bmad-output/harness/kaizen-<id>.pack.md` (a regenerable research pack —
gitignored) covering the implicated areas so downstream subagents **skip
independent codebase exploration** (the dominant token cost).

### Phase 2 — Parallel analysis (subagents; inject the pack as shared prefix)
Launch simultaneously in a single message; each reads only its pack sections and
**re-verifies facts against live code** before asserting (anti-blind-spot).

- **Subagent A — Root-cause + Fix Research.** Per top failure class: *why* it
  recurs (5-whys), then best-practice research (WebSearch/WebFetch allowed) for
  the durable fix. Propose a **systemic enforcement** — one of the five targets
  below — not a one-off patch. **Self-check the invariant**: if the only "fix" is
  loosening, say so and escalate instead.
- **Subagent B — Rule & Doc Mapper.** For each proposed fix, name the **exact**
  edits: `CLAUDE.md` rules, `_bmad/harness.yaml` gate/threshold additions, a new
  `integrity_patterns` entry, a `docs/decisions/` ADR. Flag conflicts with
  existing rules/ADRs.

Map each class to one of the **five enforcement targets**:
1. **Loop/skill reliability** — a flaw in how `dev-story` / `qa` behave.
2. **Project rules** — an addition to `CLAUDE.md`.
3. **Deterministic QA gates** — a new/tightened gate (lint, build, format,
   duplication check) in the profile snapshot.
4. **Anti-Goodhart enforcement** — a new `integrity_patterns` entry catching a
   gaming move the agent used (skipping steps, workarounds, faked results).
5. **Token-anxiety detection** — signals of corner-cutting to save tokens (stub
   impls, `// rest unchanged`, abandoned subtasks, late-loop diff decay).

### Phase 3 — Synthesis → improvement plan
Merge A+B into the ranked plan. Per proposal, as a tracked mini-ticket (reuse
BMAD's status pattern) with status `draft`, capture:
- The failure class + concrete evidence (refs, `file:line`), specific and dated.
- The exact change (which file, which rule/threshold).
- **ratchet-direction = UP/HOLD** (drop any DOWN with reason).
- **A seeded-violation test**: a known-bad example the new rule must catch. A
  rule that can't fail on a planted violation is theater — drop it.
Include a "Rejected (would loosen the bar)" section for transparency. (Local runs
do the ratchet check inline here; external runs also do the mandatory Phase 3.5.)

### Phase 3.5 — Invariant re-validation (MANDATORY when run externally)
If Phases 0–2 ran externally, re-check **every** returned proposal in
`<output>.proposals.json` **locally BEFORE approval** — this step is mandatory
whenever external, never skipped:
- Drop / flag any proposal with `ratchet != up|hold`.
- Cross-check the named file edits against the ratchet rules: any that would
  lower a `fail_under`/threshold, add a suppression/ignore, remove a gate, or
  raise a baseline ceiling is **rejected** and **recorded** in the "Rejected"
  section (with the reason).
- **The external model's self-assessment is advisory; this local check is
  authoritative.** Only surviving UP/HOLD proposals reach Phase 3.6/4.
(Local runs perform this inline in Phase 3.)

### Phase 3.6 — External skeptical validation (cold critic, before approval)
Run the emitted plan + draft proposals through the architect **cold critic** —
the shared P2 entrypoint, reused (do NOT reimplement it):
```bash
bash harness/scripts/architect/run_cold_critic.sh <kaizen-id> [--reviewer <id>]
```
A same-session review rubber-stamps its own analysis; the external critic does
not. Proven value: it has caught factual errors kaizen shipped — a substring-grep
false positive (`fetch(` matched `refetch(`) and a wrong "gate today" claim
(`--quiet` silences warn-rules). Feed it a **blind packet** (plan + proposal
specs, no author voice); the runner uses
`harness/skills/architect/prompts/cold-critic-system.md`
and runs inside the guarded worktree. **Verify each finding against live code**
(advisory, not authoritative); resolve/waive each in the plan's Decision Log.

The cold-critic prompt mandates **≥3 findings per round**, so literal-zero is
structurally unreachable — never loop waiting for it and never weaken the mandate.
Default stop rule: **3 consecutive zero-BLOCKER rounds = converged** (track the
severity trajectory, not the verdict text). Skip only for trivia.

### Phase 4 — Human approval gate (MANDATORY — never auto-apply)
Present the ranked plan and **stop for explicit approval**. The human may accept
all, a subset, or defer items. Nothing is created before approval. On approval, a
proposal becomes `pending`; `active` means the change is merged (see the maturity
ladder). In `session` mode, advance the watermark ONLY after this gate (or a
documented abort).

### Phase 5 — Emission (D1 option b — stack-agnostic, no ticket system)
This module operates on BMAD story files and has no ticket tool, so kaizen splits
its output into two canonical trees (**D1 decided: option b**):

- **Analysis reports** → `_bmad-output/harness/kaizen-<id>.md` — the ranked
  failure classes, proposals with evidence + seeded-violation tests, the ratchet
  decisions (incl. everything rejected as a loosening), and each proposal's
  status. **Committed** (durable signal; harness `init` does NOT gitignore it).
- **Approved emission stubs** → `_bmad-output/kaizen/<id>/` — one stub file per
  approved proposal, drafted for a human to triage into a real BMAD story /
  `CLAUDE.md` edit / gate change. **Gitignored scratch** (harness `init` adds
  `_bmad-output/kaizen/` to the project `.gitignore`). Kaizen never applies the
  change itself — the stub is a hand-off for the human.

Each stub cites the failure class + example refs, states the new gate/rule, and
includes "the gate fails on a seeded violation" as its acceptance criterion
(prove the enforcement works). Link each stub back to the analysis report.

## Maturity ladder (prove local, then graduate upstream)
- **draft → pending → active (local):** the change lands first as a project-local
  edit — `CLAUDE.md`, or an `overrides`/gate change in `_bmad/harness.yaml` — via
  a PR in the project repo, and runs over real loops.
- **pending → active (upstream):** only after a fix is proven locally does it
  graduate to a PR against this `slots-harness` profile/skill (maintainer-gated),
  so one team's quirk never pollutes the shared engine before it's general.

## Optional consensus revalidation (advisory)
If `external_review.enabled` and `use_in` includes `kaizen` with
`mode: consensus`, run the surviving proposals through the consensus methodology
(canonical copy:
`harness/assets/consensus-prompt.md`). Here consensus is
**advisory only** — the local ratchet check (Phase 3.5) + seeded-violation test
remain the final authority. A model never changes project rules on its own.

## Output report header

```markdown
# Kaizen Report — <id>
Mode: incident|sweep|session | Execution: local|external | Generated: <ts> | Signal window: <range>

## Failure Classes (ranked by frequency × severity)
| # | Class | Freq | Severity | Gate that should catch it | Status |

## Proposals (approved set)
### P1 — <title>  [ratchet: UP]  [status: pending]
- Failure class / root cause / evidence (file:line)
- Enforcement: <new gate|lint|rule|ADR> — exact files
- Seeded-violation test: <known-bad the rule must catch>
- Emission stub: _bmad-output/kaizen/<id>/P1.md

## Rejected (would loosen the bar)
- <proposal> — reason (recorded per the ratchet invariant / Phase 3.5)

## Watermark (session mode only)
- Advanced to <created_at> after the human gate | or: ABORTED, watermark held at <value> (reason)
```

Stop at the human gate — never apply changes yourself.

## References
- `references/signal-sources.md` — signal gathering & clustering + §0 measurement rigor
- `references/external-kaizen.md` — external (cost-offload) orchestration runbook
- `scripts/kaizen/run_external_kaizen.sh` — external analysis runner (guarded)
- `scripts/architect/run_cold_critic.sh` — the shared Phase-3.6 cold-critic entrypoint
- `scripts/lib/external_agent.sh` — shared external-CLI mechanics (with run_external_qa.sh)
- `scripts/lib/resolve_reviewers.py` — the one shared reviewer resolver (R8-3)
- `assets/consensus-prompt.md` — the embedded consensus methodology (no MCP)
