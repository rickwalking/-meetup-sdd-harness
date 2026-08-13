# Skeptical Reviewer (Cold Critic)

Ported from the upstream project architect-skill,
adapted to the single `_bmad-output/arch/` state tree and the P0 external-review
library (guarded worktree + shared reviewer resolver).

## Why external LLM

Same-session models agree with their own plans (self-preference bias). Use a
**separate** CLI session with plan-only input. The run goes through the P0
guarded, detached git worktree so the external, non-sandboxed CLI can
never move your HEAD/branch or mutate your working tree.

## Blind packet

Include only:

- `_bmad-output/arch/<id>.arch-plan.md` (or `docs/plans/<plan>.md`)
- ADR IDs referenced (not full prose unless needed)

Exclude: chat history, author name, implementation diffs.

## Steps (automated via the runner)

1. `scripts/architect/run_cold_critic.sh <id>` builds the blind packet
   (`prompts/cold-critic-system.md` as system prompt + the plan) into a `/tmp`
   scratch file, passed by ABSOLUTE path.
2. It resolves the effective reviewer CLI via the shared resolver
   (`scripts/lib/resolve_reviewers.py`, R8-3) and runs it through
   `scripts/lib/external_agent.sh` `ext_run_guarded` (guarded worktree).
3. The reviewer OUTPUT is written to a `/tmp` scratch path (NOT the tracked repo)
   and **copied back** to `_bmad-output/arch/<id>.skeptical-review.md` after the
   guarded run returns.
4. The primary architect resolves or waives each BLOCKER in the story
   `Decision Log` / Dev Agent Record.

## Trigger when

- Plan "feels done" (comfort = trigger)
- T3 or a `high_risk_areas` match in the project `_bmad/harness.yaml`
- Human requests

## Convergence — when to STOP a multi-round loop

The cold-critic system prompt **mandates ≥3 material findings per round** (the
**≥3-findings mandate**), so a literal zero-findings verdict is structurally
unreachable — do NOT loop waiting for one, and do NOT weaken the ≥3-findings
mandate to make it reachable (that is the down-ratchet; the mandate is
anti-rubber-stamp by design).

**Default stop rule: 3 consecutive rounds with zero BLOCKERs = converged.**
Track the severity trajectory (BLOCKER count per round), not the verdict text.
Empirical basis: an earlier security loop (stopped at rounds 7–9) and
an earlier convergence loop (5 rounds) — n=2 sessions; revisit if a converged wave
later ships a blocker-class defect.

- The rule is a **default, not absolute**: stop earlier or later with a
  recorded justification in the review record (e.g. round 2 blockers were
  factual-error corrections, or the plan is T3 with irreversible steps).
- Calibration caveat: the BLOCKER/WARN boundary drifts across reviewer models —
  a reviewer downgrading a real blocker to WARN falsely signals convergence.
  When in doubt, verify WARN findings against live code before counting a
  round as zero-blocker.
- Each round adds new attackable text; past convergence, further rounds only
  polish prose forever.

## Operational landmines (ported)

- **Write reviewer OUTPUT to a `/tmp` scratch path, never directly to the tracked
  `_bmad-output/arch/`, and pass the prompt file by ABSOLUTE path.** The runner
  `cd`s into a detached worktree; if the output (or its `.wt.log` sidecar) lands
  under the tracked repo it trips the working-tree guard. Copy the result
  back into `_bmad-output/arch/<id>.skeptical-review.md` AFTER the guarded run
  returns (`run_cold_critic.sh` does exactly this).
- prettier is **non-idempotent** on inline code spans wrapped across line
  breaks inside `.md` list items (`--write` "fixes", `--check` still fails):
  rejoin the code span onto one line in the source.

## Config

See `../config.yaml` for CLI hints per tool. The authoritative selection +
runner is the P0 library (`resolve_reviewers.py` + `external_agent.sh`).
