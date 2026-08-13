# External Kaizen Orchestration

Ported from the upstream project `kaizen-skill/references/external-kaizen.md`, path-adapted
to the `_bmad/` + `_bmad-output/` state tree.

## Why external

Kaizen's analysis (Phase 0 signal gather, Phase 1 research pack, Phase 2
root-cause + rule-mapping) is **read-heavy** — exploring the codebase and
existing rules is the dominant token cost. Offloading it to a cheaper external
LLM CLI cuts that cost the same way `qa` does. A fresh-context external model
also avoids the main session's context bloat.

Unlike QA (where external = *bias* reduction), here external = *cost* reduction.
The trade is the same: **the trusted, repo-writing, human-gated steps stay local.**

## What runs where

| Phase | Where | Why |
|-------|-------|-----|
| 0 Signal · 1 Research pack · 2 Analysis | **External** (read-only) | token-heavy, no writes |
| 3 Synthesis (final ranked plan) | local (cheap merge) | small, formats for the human |
| **3.5 Invariant re-validation** | **local (MANDATORY when external)** | never trust the external model to self-police |
| 3.6 External skeptical (cold critic) | external via the shared P2 runner | an independent critic, not the author |
| 4 Approval gate | local (human) | decision authority |
| 5 Emission (report + stubs) | local | writes the repo |

## Orchestrator

```bash
harness/scripts/kaizen/run_external_kaizen.sh \
  <prompt-file> <output-file> [--repo <project-root>] [--reviewer <id>]
```

Shares `scripts/lib/external_agent.sh` with `run_external_qa.sh` (guarded detached
worktree per the guarded-worktree rule, tool fallback, OpenCode hang-recovery, ANSI strip) and
resolves the effective reviewer through the ONE shared resolver
`scripts/lib/resolve_reviewers.py` (R8-3), so this runner, `run_external_qa.sh`,
`run_cold_critic.sh`, and `harness doctor` all agree on the effective list.

The reviewer output is written to a `/tmp` **scratch** path inside the detached
worktree, then **copied back** to `<output-file>` and `<output-file>.proposals.json`
after the guarded run returns.

Exit codes:
- `0` — plan + proposals produced (`<output-file>.proposals.json` written)
- `2` — no KAIZEN_JSON proposals block in output (run died mid-stream)
- `3` — no runnable reviewer CLI (launch failure)
- `4` — worktree guard tripped (external run mutated the primary repo) — fails loud
- `5` — reviewer produced empty output (engagement failure) — fails loud

## Prompt construction (mandatory elements)

1. **Skill pointer:** "Read the kaizen workflow and `references/signal-sources.md`;
   perform Phases 0–2 only." State mode (incident / sweep / session).
2. **Scope pin:** the PR number / story id / date window, and the base ref. In
   `session` mode, pin the learnings window (records newer than the watermark).
3. **Read-only declaration**, with verification commands explicitly allowed:
   `gh` (PR comments, run logs), `grep`/`cat`, the project's gate script. It must
   NOT edit tracked files or create stubs/stories.
4. **THE INVARIANT (state it loudly):** propose only fixes that *raise or hold*
   the quality bar. A proposal that loosens a threshold, adds a suppression, or
   weakens/removes a gate is forbidden and must instead be listed under
   `rejected`. (The main session re-checks this regardless — Phase 3.5.)
5. **Per-phase instructions:** cluster signal into failure classes ranked by
   frequency × severity; build the research pack; for each top class give
   root-cause (5-whys) + best-practice fix + the exact rule/doc/gate files to
   change. Apply the §0 measurement rigor (word-boundary patterns, verify gate
   claims against the actual gate script).
6. **Output contract:** write the full plan report (the `## Failure Classes`,
   `## Proposals`, `## Rejected` sections), and end with a single fenced `json`
   **KAIZEN_JSON** block the runner extracts:

   ```json
   { "scope": "epic-x", "mode": "sweep",
     "failure_classes": [ {"id":"C1","title":"...","freq":13,"severity":"high","gate":"none"} ],
     "proposals": [ {"id":"P1","title":"...","ratchet":"up","effort":"T2",
                     "target":"integrity_patterns",
                     "files":["_bmad/harness.yaml"],
                     "seeded_violation":"...","eliminates":"C1"} ],
     "rejected": [ {"title":"lower coverage threshold","reason":"loosens the bar"} ] }
   ```
   Every proposal MUST carry `ratchet: up|hold|down`. (`down` should already be
   under `rejected`; if one appears in `proposals`, Phase 3.5 drops it.)
7. **Resilience:** tool-call budget 20–30; "could not verify → record and move
   on" (one retry); ALWAYS end with the KAIZEN_JSON block even if analysis is
   partial.

## Local re-validation (Phase 3.5 — MANDATORY, defense in depth)

After the external run returns, the main session — NOT the external model —
re-validates every proposal in `<output>.proposals.json`:

- Drop / flag any proposal with `ratchet != up|hold`.
- Cross-check the named file edits: any that would lower a `fail_under`/threshold,
  add a suppression/ignore, remove a gate, or raise a baseline ceiling is
  **rejected and recorded**. **The external model's self-assessment is advisory;
  this check is authoritative.**
- Only surviving, UP/HOLD proposals reach the Phase 3.6 skeptical + Phase 4 gate.

Then proceed with Phase 3.6 (cold critic), Phase 4 (approval), and Phase 5
(emission: report to `_bmad-output/harness/kaizen-<id>.md`, approved stubs to
`_bmad-output/kaizen/<id>/`).

## Convergence for multi-round skeptical reviews

The Phase-3.6 cold-critic prompt mandates **≥3 findings per round**, so
literal-zero is structurally unreachable — never loop waiting for it, and never
weaken the mandate to make it reachable (a down-ratchet). **Default stop rule: 3
consecutive zero-BLOCKER rounds = converged** (track the severity trajectory, not
the verdict text). Deviate only with a recorded justification. BLOCKER/WARN
severity drifts across reviewer models; verify borderline WARNs against live code
before counting a round as clean.

## Loop / reuse

For `sweep` mode, run this weekly (the `schedule` skill / a GH Actions
`schedule:` workflow). The external run is stateless; the main session archives
the plan to `_bmad-output/harness/kaizen-<id>.md` and emits stubs exactly as in
the local flow.
