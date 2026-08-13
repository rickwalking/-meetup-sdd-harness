# External QA Orchestration

Ported from the upstream project `qa-agent/references/external-qa.md`, path-adapted to the
`_bmad/` + `_bmad-output/` state tree and the shared P0 runner.

## Why external

Same-session models grade their own work leniently and inherit the author's blind
spots (self-preference bias — the same rationale as the architect cold critic). An
external CLI session with repo access but **no conversation context** validates
from evidence only. This is why `mode: external` is the default for agent-authored
or same-session work: bias-free QA must not depend on a human asking.

## Orchestrator

```bash
harness/scripts/qa/run_external_qa.sh \
  <prompt-file> <output-file> [--repo <project-root>] [--reviewer <id>]
```

Shares `scripts/lib/external_agent.sh` with `run_external_kaizen.sh` and
`run_cold_critic.sh` (guarded detached worktree per the guarded-worktree rule, tool fallback,
OpenCode hang-at-init recovery, ANSI strip) and resolves the effective reviewer
through the ONE shared resolver `scripts/lib/resolve_reviewers.py` (R8-3). The
reviewer output is written to a `/tmp` scratch path inside the detached worktree,
then **copied back** to `<output-file>` and `<output-file>.findings.json`.

Exit codes (branch on these; do NOT re-parse the markdown):

| exit | meaning |
|------|---------|
| `0`  | PASS |
| `10` | WARN |
| `20` | FAIL |
| `30` | INCONCLUSIVE — output produced but no parseable `QA_VERDICT`. NEVER round up to PASS. |
| `3`  | no runnable reviewer CLI (**or** a mid-run launch/worktree-setup failure) → fall back to in-session, declare `mode: self-fallback (<reason>)`. A tool outage is never a hard block. |
| `4`  | worktree guard tripped (external run mutated the primary repo) — loud failure |
| `5`  | reviewer produced empty output (engagement failure) — loud failure |

Tool notes:
- **OpenCode**: the `plan` (read-only) agent; pinned to the funded route via
  `EXT_OPENCODE_MODEL` (default `opencode-go/glm-5.2` — never the unfunded Zen
  route `opencode/glm-5.2`, which dies "Insufficient balance"). Launches after an
  unclean exit hang at `init` (the runner clean-kills first and health-checks the
  log for `stream providerID`); long runs can die mid-stream (the always-emit-verdict
  rule + a tool-call budget mitigate).
- **Codex**: `codex exec --sandbox read-only` at repo root; treat quota errors as
  "fall back", not "retry".
- **Cursor**: `cursor-agent --print` (binary ≠ id — the IDE shim is not
  agent-capable); verify availability before relying on it unattended.

## Prompt construction (mandatory elements)

1. Point at the skill: "Read the qa workflow and follow its protocol and
   report format", plus mode (full / lite).
2. Scope pin: story file, dev summary path, and the exact implementation commit
   hash(es) (`git show <sha>`).
3. Read-only declaration, with verification commands explicitly allowed (the
   project's gate runner, test/lint — they don't modify tracked files).
3a. **Phase 0 — Gate reproduction (mandatory, the verdict spine).** The external
   reviewer MUST run the project's `gates.fast`/`gates.full` commands itself, not
   trust the dev summary. Any gate FAIL ⇒ overall FAIL. Any SKIP (e.g. no DB in
   the sandbox) is INCONCLUSIVE — "CI will decide", never counted as PASS. Any
   net-new integrity blocker ⇒ FAIL. The gates are mechanical — the primary bias
   defense.
4. Per-dimension instructions, incl. independent re-verification of every claim in
   the dev summary. Include the **integrity / anti-gaming** and **AC edge-case
   completeness** dimensions.
5. Context section: accepted gaps and owner decisions that are NOT findings (cite
   the story's Decision Log).
6. Resilience rules: tool-call budget 25–35 (do NOT starve the gates to save
   budget — they are the verdict spine), "could not verify → record and move on"
   (one retry max), and **always end with the consolidated report + a final line
   `QA_VERDICT: PASS|WARN|FAIL`**, even if dimensions are INCONCLUSIVE. A FAIL from
   any gate or net-new integrity blocker overrides a model's inclination to PASS.
7. Findings JSON block (so the dev loop can fingerprint findings + detect
   plateaus):
   ```json
   { "verdict": "PASS|WARN|FAIL", "iteration": 2,
     "findings": [ {"id":"F-101","severity":"critical","file":"src/...","line":42,
                    "problem":"...","fix":"..."} ],
     "summary": {"critical":0,"warning":1,"minor":3} }
   ```
   `run_external_qa.sh` extracts the last valid block to `<output>.findings.json`.
   A findings block that is present but unparseable is dropped with a visible
   `WARN` (the verdict still governs — findings are advisory).

**Verdict must be the final line.** The runner reads `QA_VERDICT` from the FINAL
non-blank line only, requiring a full-line `^QA_VERDICT: PASS|WARN|FAIL$` match.
A report that ends with a trailing sentence mentioning a verdict does not match →
INCONCLUSIVE (exit 30). This is deliberate anti-gaming: a WARN/FAIL report can
never be silently rounded up to PASS by stray prose.

## Verdict loop (run until quality is satisfied)

- **FAIL** (exit 20) → developer fixes → full external re-run.
- **WARN** (exit 10) → fix all actionable findings → short **confirmation round**
  (a small prompt listing each finding, asking RESOLVED/NOT-RESOLVED with
  evidence, budget ~6 tool calls). Repeat until PASS.
- **PASS** (exit 0) → archive with a provenance block (tool, model, mode, round
  summaries, fix commit hashes, date) and move the story to Review.
- **INCONCLUSIVE** (exit 30) → treat as a loud failure: re-run or fall back. Never
  a PASS.

## Live progress monitoring (OpenCode)

- Lifecycle: `tail -f ~/.local/share/opencode/log/opencode.log` — healthy runs
  show `stream providerID=... modelID=...` within seconds of launch; `init`
  followed by silence means hung (the runner already clean-kills + retries once).
