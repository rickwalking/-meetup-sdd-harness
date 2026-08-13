---
name: architect
description: 'Architecture hub for a BMAD story: idea (raw-idea entry — classify the tier with evidence, confirm, drive the tier chain, offer the ticket), durable technical plans, ADR checks, plus grill (one-question-at-a-time plan sharpening), validate (pre-Ready gate), skeptical (external cold critic), research (parallel read-only option matrix), and bugfix design modes. Read-only on production code; produces artifacts under _bmad-output/arch/. Use before implementation on T2/T3, high-risk areas, or when trade-offs need evidence. UNTAGGED FREE TEXT (a raw idea with no mode word) routes to idea mode by default. Triggers: "architect", "drop an idea / I want to build X" (⇒ idea), "architect plan <story>", "grill this plan", "validate the plan", "cold critic / skeptical review", "research options for X".'
---

# Architect

# Architect — Workflow

Validate the technical approach and produce durable, stress-tested plan
artifacts **before** development starts. Ported from the upstream `architect-skill`, adapted to the single `_bmad-output/arch/` state
tree and the P0 external-review library.

Read-only on production code in every mode. Speak the project's
`communication_language`; write artifacts in `document_output_language`.

`<id>` below is the BMAD story id (e.g. `S2`). All artifacts live under
`_bmad-output/arch/<id>.*`.

## Modes

| Mode | Invoke | Output |
|------|--------|--------|
| **idea** (NEW — default for untagged free text) | `/architect idea "<free text>"` | classifies the tier, then drives the confirmed tier's chain |
| **plan** | `/architect plan <story>` | `_bmad-output/arch/<id>.arch-plan.md` |
| **grill** (NEW) | `/architect grill [<story>]` | updates `.arch-plan.md` + `_bmad-output/arch/<id>.grill.md` |
| **validate** | `/architect validate <story>` | `_bmad-output/arch/<id>.plan-validation.md` |
| **skeptical** | `/architect skeptical <story>` | `_bmad-output/arch/<id>.skeptical-review.md` |
| **research** | `/architect research "<question>" [<story>]` | `_bmad-output/arch/<id>.research.md` + `.options.md` |

`<id>` is the story id when a `<story>` is given. **For a story-less research
run, derive `<id>` deterministically from the question**: lowercase it, replace
every run of non-alphanumerics with `-`, trim leading/trailing `-`, truncate to
40 chars, and prefix `research-` (e.g. `research-should-we-adopt-pnpm`). Same
question ⇒ same id ⇒ same paths. **On collision, confirm before writing**: if
`_bmad-output/arch/<id>.research.md` already exists, show its path and mtime and
ask overwrite-or-new-id; never silently clobber a prior research artifact.
| **bugfix** | `/architect bugfix <id> <paths>` | `_bmad-output/arch/<id>.bugfix-design.md` |

Route on the first word after `/architect`: a **mode word** (idea / plan /
grill / validate / skeptical / research / bugfix) selects that mode; a **bare
story id** with no mode word ⇒ `plan`; **untagged free text** (a raw idea, not a
mode word and not a bare story id) ⇒ `idea`. When genuinely unclear, ask which
mode. Read the matching `references/*.md` before executing a non-plan mode.

## Tier routing

The tier → mode-chain table below is the routing `idea` mode drives after the
user confirms the tier. It ships as DATA in `profiles/_base.yaml` under the
top-level `route:` key (one entry per tier) so a project can tune the chain in
its snapshot `overrides`; this table is the shipped default rendered in prose.

| Tier | Route |
|------|-------|
| T0 | Skip ceremony — implement directly |
| T1 | `bugfix` only if root cause unclear; else straight to dev |
| T2 | `plan` → `grill` → optional `research` → `validate` |
| T3 | `plan` → `grill` → `research` → `validate` → `skeptical` if high-risk |

**Built-in default routing table (migration fallback).** The idea mode reads the
`route:` data from the composed `_bmad/harness.yaml` snapshot. Already-materialized
snapshots predate the `route:` key: when the snapshot has **no `route:` key**, the
workflow uses this BUILT-IN default routing table, whose values are IDENTICAL to
the shipped `profiles/_base.yaml` `route:` values above — **no forced migration**.
`upgrade-profile` offers the `route:` key via its normal reviewed diff, so a
project opts into tunable routing when it chooses to, never silently.

---

## Mode: idea (NEW — raw-idea entry: classify → confirm → drive the chain → offer the ticket)

The front door for a raw idea. It takes free text, classifies it into a tier
**with evidence**, gets ONE grill-style confirmation, then DRIVES the confirmed
tier's mode chain (the routing table above) end to end, and on a `validate` PASS
OFFERS to create the BMAD story. This is the default when the architect receives
untagged free text (see the routing rule above). No mode runs before the user
confirms the tier.

**Inputs (look them up — never ask for a fact, per the grill rules):** the
composed `_bmad/harness.yaml` snapshot `tiers` block, its `high_risk_areas`, its
`route:` data (or the built-in default routing table when the snapshot has no
`route:` key), and the idea text itself.

### 1. Classify WITH evidence

State the **recommended tier WITH evidence**, never a bare tier label. The
evidence names, concretely:

- **which risk pattern matched** — the specific `high_risk_areas` entry (or the
  concrete surface) the idea touches, quoted; and
- the **expected blast radius** — which modules / contracts / data the change is
  likely to reach, and why that sizes it at the recommended tier.

### 2. Overfit guard (skeptical R4 — floor, not ceiling)

`high_risk_areas` patterns are a **floor, not the ceiling**. They catch the
*declared* risks; they do not bound the real risk. Therefore:

- **before recommending any tier below T2**, the architect MUST ALSO state the
  risk it sees **beyond the declared patterns** — explicitly considering, at
  minimum, these unlisted-but-common surfaces:
  **novel integrations, data migration, and auth-adjacent surface**.

If any such risk is present, it floors the recommendation up (a T1-looking idea
with a data migration is not T1). "No declared pattern matched" is never
sufficient grounds to recommend below T2 on its own.

### 3. Confirm with ONE grill-style question

Ask exactly **ONE grill-style confirmation question** — one question, with your
**recommended answer + a one-line rationale** (the grill mechanics; see
`.opencode/skills/grill/SKILL.md`). The user may **override up or down**. Decisions
belong to the user: an override is honored, never blocked.

- An **override DOWN from T3 on a high-risk match is recorded in a durable
  decision artifact** — visible, never blocked. The record names the matched
  high-risk pattern, the user's chosen lower tier, and that the architect
  recommended T3.
  - Normally that artifact is the plan (`_bmad-output/arch/<id>.arch-plan.md`).
  - **But an override DOWN is exactly what can drop `plan` from the chain** (T0/T1
    routes need not include it), and then the record has nowhere to live. So when
    the confirmed chain does not run `plan`, **write the minimal record first** —
    `_bmad-output/arch/<id>.tier-override.md` with the three facts above — and
    only then drive the chain. The override is never honored silently.

### 4. Drive the confirmed tier's chain

**Read the chain and its conditionals FROM the `route:` data, not from this
prose.** For the confirmed tier, take `route:<tier>.chain` as the ordered mode
list, and the conditional fields as the honored switches.
**`route:` is the authority; the prose below only renders the shipped defaults.**

- **`chain`** — the ordered modes to run (execute exactly these, one at a time,
  reading the matching `references/*.md` before each non-plan mode).
- **`bugfix_when: root_cause_unclear`** (T1) — run the `bugfix` step ONLY when
  that condition holds; otherwise drop it from the chain.
- **`optional: [research]`** (T2) — the named steps are OPTIONAL: gate each on
  its one-question confirmation before running it.
- **`skeptical_when: high_risk`** (T3) — auto-include the `skeptical` step when
  the condition (a matched high-risk pattern) holds; otherwise offer it.

A project that tunes these fields in its snapshot `overrides` changes the actual
behavior — the fields are read, not decorative. When the snapshot has no
`route:` key, the built-in default routing table supplies the same fields.

The shipped defaults these fields encode (rendered from `profiles/_base.yaml`):

- **T0** — skip ceremony; hand straight to implementation. No plan artifact.
- **T1** — run `bugfix` mode ONLY if the **root cause is unclear**; if the root
  cause is clear, skip ceremony and go **straight to dev**.
- **T2** — `plan` → `grill` → **optional `research`** → `validate`. For the
  optional research step ask **exactly one question**, with a recommended answer
  and its rationale (grill-style):
  *"unknowns worth a research round? (recommended: yes/no + why)"*.
  Run `research` only if the user says yes.
- **T3** — `plan` → `grill` → `research` (always) → `validate` →
  **`skeptical`**. Skeptical is **auto-included when a high-risk pattern
  matched**; otherwise it is **offered** (one question, recommended answer).

### 5. Exit — offer the ticket (grill #11), never a silent write

On a `validate` **PASS**, the exit is a GATED offer executed strictly in this
order — it is **never a silent write**:

1. **Ask, then STOP and wait.** Present the offer to create the BMAD story and
   halt. **One human confirmation gates the write** — create NO file until the
   user answers yes.
   **A `validate` PASS is not itself consent: auto-writing the story on PASS is forbidden.**
2. **Only on an explicit yes, create:**
   - `docs/stories/<id>.md` — frontmatter (`id`, `tier`, `status: backlog`,
     `depends-on: []`, `plan-ref`) + `## Acceptance Criteria` **seeded from the
     validated plan** + `## Tasks / Subtasks` + empty `## Dev Agent Record` +
     `## QA Results` sections, mirroring the existing `docs/stories/*.md` files;
     and
   - a `prd-docs/sprint-status.yaml` entry (id → title, status, tier).
3. **On no, or on silence, decline.**
   **Declining leaves the validated plan as the artifact** — the
   `_bmad-output/arch/<id>.plan-validation.md` and
   `.arch-plan.md` stand on their own; nothing is written to `docs/stories/` or
   `sprint-status.yaml` without the explicit yes.

### 6. Tier-outcome mismatch is a kaizen signal

A tier-outcome **mismatch** — a T1/T2-classified idea whose dev loop later
**escalated or grew beyond its scoped tier** — is a named kaizen signal that
feeds `high_risk_areas` updates (see `skills/kaizen/references/signal-sources.md`).
The classifier learns from where it was wrong; the floor rises over time.

---

## Mode: plan (default for a bare story id)

1. Read `CLAUDE.md`, relevant `AGENTS.md`, `docs/decisions/` (ADRs),
   `docs/architecture/`, and the project's `_bmad/harness.yaml` (tiers,
   `high_risk_areas`).
2. Read the story `docs/stories/<id>.md` and any `docs/plans/*.md`.
3. Decide **ADR required: yes/no**; if yes, draft the ADR path.
4. Write `_bmad-output/arch/<id>.arch-plan.md` covering, as explicit sections:
   - **Modules** — components touched/created and their responsibilities.
   - **API contracts** — endpoints/signatures/events changed or added.
   - **Data model** — schema/migration deltas.
   - **Testing** — unit/integration/e2e strategy per the project's testing ADR.
   - **Rollout / rollback** — deploy steps, feature flags, the reverse path.
   - **ADR required: yes/no** — with the drafted ADR path when yes.
5. Update the story `Decision Log` / Dev Agent Record; hand off to `grill`
   (sharpen) then `validate` (gate).

Do NOT edit production source. Do NOT skip the ADR check for architecturally
significant changes.

---

## Mode: grill (NEW — one-question-at-a-time plan sharpening)

The relentless interview over a **draft** plan/ADR, run **before** `validate`.
It surfaces the decisions the plan is silently assuming and forces them to the
user, one at a time, so the plan that reaches `validate` is sharp. This is the
architect-scoped application of the standalone `grill` skill — see
`../grill/` for the generalized mechanics.

**The four rules (never violated):**

1. **One question at a time.** Ask exactly one question, wait for the answer,
   then ask the next. Never batch questions.
2. **Provide a recommended answer with every question.** State your recommended
   answer and a one-line rationale, so the user can accept, adjust, or reject —
   never ask an open question with no default.
3. **Look up facts, don't ask.** Anything discoverable from the repo, ADRs,
   docs, or the plan itself you look up with tools (Read/Grep/Glob) — you never
   ask the user for a fact you can find. Questions are reserved for **decisions**.
4. **Decisions belong to the user.** You recommend; the user decides. Record the
   user's decision verbatim; never silently substitute your recommendation.

**Procedure:**

1. Read `_bmad-output/arch/<id>.arch-plan.md` (or the targeted plan/ADR). If no
   draft exists, run `plan` first (or ask to target a `docs/plans/*.md`).
2. Build the **decision tree**: enumerate the plan's open decisions and their
   dependencies (a decision that unlocks others comes first). Look up every
   fact needed to frame each decision.
3. Walk the tree one question at a time. For each: state the decision, your
   **recommended answer + rationale**, and the facts you looked up. Wait for the
   user's decision. Update the plan in place as decisions land.
4. Continue until shared understanding is reached — no action beyond the plan
   update until then.
5. Write the full transcript to `_bmad-output/arch/<id>.grill.md` (each Q, the
   recommended answer, looked-up facts, the user's decision) and fold the
   resolved decisions into `_bmad-output/arch/<id>.arch-plan.md`.

---

## Mode: validate (pre-Ready gate)

Read `references/plan-validator.md`. Checks: AC quality, Gherkin happy+failure
paths, risks (rollback/migration/auth/observability), edge cases, project/ADR
fit, test strategy. Write `_bmad-output/arch/<id>.plan-validation.md` with
`Status: PASS | WARN | FAIL`.

**A FAIL blocks the story reaching Ready without an explicit human waiver.**
Record any waiver (who, why) in the story Dev Agent Record.

## Mode: skeptical (cold critic via external CLI)

Read `references/skeptical-reviewer.md`. Runs an **adversarial** cross-LLM
review of the plan through the P0 guarded worktree — the external CLI is
non-sandboxed and untrusted, so it runs inside a detached git worktree that
cannot move HEAD/branch or mutate the working tree.

**Run it via the runner (not by hand):**

```bash
bash harness/scripts/architect/run_cold_critic.sh <id>
```

The runner:
- resolves the effective reviewer CLI via the shared resolver
  `scripts/lib/resolve_reviewers.py` (R8-3 — doctor and every runner agree),
- builds the blind packet (`prompts/cold-critic-system.md` + the plan) into a
  `/tmp` scratch file passed by ABSOLUTE path,
- drives the CLI through `external_agent.sh` `ext_run_guarded`,
- writes the reviewer output to a `/tmp` scratch path (NOT the tracked repo, so
  the worktree guard does not trip — the landmine), then **copies it back** to
  `_bmad-output/arch/<id>.skeptical-review.md` after the guarded run returns.

**Convergence rule — documented and honored.** The cold-critic system
prompt enforces the **≥3-findings mandate** (at least 3 material findings per
round), so a literal zero-findings verdict is structurally unreachable. Do NOT
loop waiting for one, and **never weaken the ≥3-findings mandate** to reach it
(that is the down-ratchet the mandate exists to prevent). **Default stop rule:
3 consecutive zero-BLOCKER rounds = converged** — track the BLOCKER count per
round (the severity trajectory), not the verdict text. Stop earlier/later only
with a recorded justification. Verify WARN findings against live code before
counting a round as zero-blocker (the BLOCKER/WARN boundary drifts across
reviewer models). Resolve or waive each BLOCKER in the story Decision Log.

---

## Mode: research (parallel read-only option matrix)

Read `references/researcher-protocol.md`. Launch parallel **read-only**
subagents (official docs, GitHub, articles, community, this repo) in a single
message. **Research subagents never write — no parallel writes.** Only the
primary thread writes, serially, after the fan-out returns. Max **3 rounds**
(`max_research_rounds` in `config.yaml`); each round ends at a human checkpoint.
Synthesize an option matrix (pros/cons/risk/effort/ADR fit) with the recommended
option marked. Outputs: `_bmad-output/arch/<id>.research.md` +
`_bmad-output/arch/<id>.options.md`.

---

## Mode: bugfix (design helper)

Read `references/bugfix-helper.md`. Scope + **non-goals** (mandatory). Propose
2–3 approaches with edge cases and a test strategy each; no code edits. Write
`_bmad-output/arch/<id>.bugfix-design.md`; hand off to `/dev-story`.

---

## Critical rules

- Do not edit production source in any architect mode.
- Do not skip the ADR check for architecturally significant changes.
- Research subagents are **read-only** (no parallel writes).
- Skeptical review uses a **blind packet** (plan only, no author voice) and the
  guarded worktree — see `references/skeptical-reviewer.md`.
- Grill: one question at a time, a recommended answer every time, look up facts
  (don't ask), decisions belong to the user.

## Gitignore (R8-2)

Harness `init`/`upgrade-profile` gitignore the scratch artifacts
(`_bmad-output/arch/*.skeptical-review.md`, `_bmad-output/arch/*.grill.md`) and
**commit** the durable plan artifacts (`_bmad-output/arch/*.arch-plan.md`,
`_bmad-output/arch/*.plan-validation.md`).

## References

- `references/skeptical-reviewer.md`
- `references/researcher-protocol.md`
- `references/plan-validator.md`
- `references/bugfix-helper.md`
- `prompts/cold-critic-system.md`
- `config.yaml`
