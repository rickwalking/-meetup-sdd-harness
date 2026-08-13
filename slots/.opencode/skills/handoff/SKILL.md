---
name: handoff
description: 'Smart session handoff / smart compact. Curate a structured checkpoint of the CURRENT session (mission, problems+root-causes, decisions+rationale, current state, next steps, landmines) to _bmad/handoff/ so a FRESH session (after /clear) is auto-re-seeded by the SessionStart hook, and distil learnings into the kaizen signal log. Read-only on production code; never runs /clear. Use when the user says "handoff", "handoff", "checkpoint this session", "smart compact", "context is getting full", or when a Stop-hook reminder shows the context window is large (~70%+).'
---

# Handoff

# Handoff — Workflow (smart compact)

The **memory arm** of the harness. Capture everything this session learned
**before** the context window fills, so work can continue in a clean session
without losing knowledge. This is the **write-side** of smart handoff; the
read-side is automatic — after you `/clear` (or open a new session), the
globally-installed SessionStart hook
(`harness/scripts/handoff/inject_handoff.py`)
re-injects the handoff.

Ported from the upstream `handoff-skill`, adapted to the single
`_bmad/` state tree. Speak the project's `communication_language`.

**Why not just `/compact`?** `/compact` keeps the same session and is lossy
compression on top of lossy compression — rationale and early constraints die
first. A curated handoff + the already-loaded `_bmad/` state (story files,
`harness.yaml`) preserves far more.

## When to run

- The statusline or a Stop-hook reminder shows context ≳ 70%.
- You are about to hit a natural task boundary and want a clean slate.
- The user explicitly asks for a handoff / checkpoint / smart compact.

Run it **while you still have headroom** — generating the handoff itself costs
tokens, and you want it written from full context, not after auto-compact has
already fired.

## What to produce

Write **two twin files** into `<project>/_bmad/handoff/`:

1. `HANDOFF-latest.md` — the human- and model-readable narrative. **This is what
   gets injected** into the next session, so it must be self-sufficient.
2. `HANDOFF-latest.json` — the machine-readable structured twin (durable state
   that must not be paraphrased away). Use JSON, not prose, for the state that
   matters most; models overwrite Markdown more readily than strict JSON.

Overwrite both each time (they are `*-latest`). Writing new content auto-resets
the injection dedupe (the hook keys on content hash), so the next fresh session
picks up the new checkpoint exactly once.

## Procedure

1. **Gather state from your live context first** — you ARE the session; do not
   parse the transcript. Recall: what you were asked to do, what you tried, what
   broke and *why*, what you decided and *why*, what is done vs pending.
2. **Cross-check durable sources** (read-only):
   - The active BMAD story in `docs/stories/<id>.md` and
     `prd-docs/sprint-status.yaml` — current story, status, acceptance-criteria
     progress, the Dev Agent Record.
   - `git status` / `git branch --show-current` / recent commits — branch, WIP,
     uncommitted work, open PRs (`gh pr list` if relevant).
   - Existing project docs / ADRs — so the handoff does not duplicate facts
     already persisted durably; instead **reference** them and keep the handoff
     for *this* session's in-flight state.
3. **Write `HANDOFF-latest.json`** with the schema below.
4. **Write `HANDOFF-latest.md`** as the narrative: numbered sections, "the big
   pains", landmines, exact commands/paths.
5. **Append the learnings to the kaizen signal log** (deterministic helper):

   ```bash
   python3 harness/scripts/handoff/log_learnings.py "$(pwd)"
   ```

   This distils `problems` / `landmines` / `decisions` from the JSON into an
   append-only `_bmad/handoff/learnings-log.jsonl` — the signal that
   `/kaizen session` (shipped in P5) later mines to propose systemic
   improvements. It is idempotent per handoff (keyed on `created_at`), so running
   it twice is safe.
6. **Tell the user** it is written, report **both paths**, and note they can now
   `/clear` (same terminal) or open a fresh session to continue — the
   SessionStart hook re-seeds it and, if learnings have piled up, nudges to run
   `/kaizen session`. Do **not** run `/clear` yourself; that is the human's
   call.

## Relation to the rest of the harness

The handoff is the **memory** arm; `/kaizen` is the **improvement** arm.
Every handoff feeds `learnings-log.jsonl`; `/kaizen session` (P5) turns
accumulated learnings into proposed gates / project rules / doc updates
(human-approved before anything is created). You do not need to run kaizen here —
the fresh session is nudged to, where it has full context budget.

- `/dev-story` and `/qa` produce the loop trajectory and QA verdicts;
  a handoff written mid-loop lets a fresh session resume the story cleanly.
- `/kaizen` consumes the learnings feed this skill produces.

## JSON schema (`HANDOFF-latest.json`)

```json
{
  "created_at": "<ISO-8601 UTC — produce it with exactly `date -u +%Y-%m-%dT%H:%M:%SZ`; the bare `date` default is locale-dependent and not ISO-8601>",
  "repo": "<repo name>",
  "branch": "<git branch>",
  "head_sha": "<short sha>",
  "mission": "One paragraph: what this session set out to do and where it got to.",
  "problems": [
    {"problem": "...", "root_cause": "...", "solution": "...", "status": "fixed|open|workaround"}
  ],
  "decisions": [
    {"decision": "...", "rationale": "..."}
  ],
  "current_state": {
    "active_story": "<story-id>|none",
    "wip": "what is half-done right now",
    "open_prs": ["#NN ..."],
    "uncommitted": "summary of working-tree changes"
  },
  "next_steps": ["ordered, concrete, the first thing the next session should do"],
  "landmines": ["things that will bite — do NOT do X; Y looks done but isn't"],
  "open_questions": ["unresolved decisions awaiting the user"],
  "files_touched": ["path — why"],
  "verification": ["exact commands to confirm state, e.g. npm test ..."],
  "related_docs": ["doc/ADR slug — what it covers"]
}
```

## Quality bar

- **Capture the *why*, not just the *what*.** Rationale and dead-ends are the
  first thing lost to compaction and the most expensive to rediscover.
- **Landmines are mandatory** if any exist (e.g. "merging to main auto-deploys
  prod"). These are the highest-value lines in a handoff.
- **Be concrete**: real paths, real commands, real story IDs, real SHAs.
- **Stay under ~24k characters** in the markdown (the injection cap,
  `MAX_INJECT_CHARS`). If the session is huge, summarise older threads and keep
  the forward-looking detail.
- **Reference, don't duplicate**: durable cross-session facts belong in the
  project's docs/ADRs; the handoff is for *this* session's in-flight state.

## Critical rules

- Read-only on production source — this skill only writes under `_bmad/handoff/`.
- Never run `/clear` or start a new session for the user.
- Never wrap the write in a way that could fail silently — confirm both files
  were written and report their paths.

## Gitignore (owned by `/harness init`, R8-2)

`_bmad/handoff/HANDOFF-latest.*`, `_bmad/handoff/.consumed`,
`_bmad/handoff/.reminder` and `_bmad/handoff/*.lock` (the advisory flock
sidecars that serialise concurrent hook writes) are regenerable scratch and are
gitignored by the harness. `_bmad/handoff/learnings-log.jsonl` and `_bmad/handoff/.kaizen-watermark`
are **committable signal** — they are the durable kaizen feed and stay in git.
