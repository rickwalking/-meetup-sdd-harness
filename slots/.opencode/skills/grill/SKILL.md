---
name: grill
description: 'Relentless one-question-at-a-time interview to sharpen any artifact — a plan, ADR, ticket, or design — before it is accepted or acted on. Asks exactly one question at a time, always offers a recommended answer, looks up facts with tools instead of asking, and leaves every decision to the user. Usable standalone or from the architect grill mode. Read-only on production code. Triggers: "grill", "grill this", "grill me on <artifact>", "stress-test this plan/ADR/ticket", "interview me about this design".'
---

# Grill

# Grill — Workflow

A **relentless interview** that sharpens any artifact — a plan, an ADR, a
ticket, a design doc — by walking its open decisions one at a time until author
and reviewer share the same understanding. Generalized from the plan-sharpening
grill in `architect`; usable **standalone** on any artifact, or invoked by
the `architect grill` mode.

Read-only on production code. Speak the project's `communication_language`.

## The point

An artifact "feels done" long before its silent assumptions are surfaced. Grill
drags each hidden decision into the open and forces a real choice — cheaply, on
paper, before the decision is baked into code. It is a thinking tool, not a
gate: it produces a sharper artifact and a decision transcript, not a verdict.

## The four rules (never violated)

1. **One question at a time.** Ask exactly one question, wait for the answer,
   then ask the next. Never batch. A wall of questions is not a grill — it is a
   form, and it gets skimmed.
2. **Provide a recommended answer with every question.** State your recommended
   answer and a one-line rationale, so the user can accept, adjust, or reject.
   Never ask an open-ended question with no default — that offloads your job.
3. **Look up facts, don't ask.** Anything discoverable from the repo, ADRs,
   docs, or the artifact itself, you look up with tools (Read/Grep/Glob/web) —
   you never ask the user for a fact you can find yourself. Questions are
   reserved for **decisions and judgments**, never for lookups.
4. **Decisions belong to the user.** You recommend; the user decides. Record the
   user's decision verbatim; never silently substitute your recommendation for
   their choice, even when you disagree (note your disagreement, then move on).

## Procedure

1. **Read the target artifact** in full (a plan, ADR, ticket, or design). If the
   user named no artifact, ask which one — that is the single allowed "which
   artifact?" question, not a fact lookup.
2. **Look up the surrounding facts** with tools: related ADRs, existing modules,
   the schema, prior decisions. Resolve everything factual before you ask
   anything.
3. **Build the decision tree.** Enumerate the open decisions the artifact leaves
   implicit and order them by dependency — a decision that unlocks others comes
   first. This is the walk order.
4. **Walk the tree, one question at a time.** For each node:
   - State the decision plainly.
   - Give your **recommended answer + one-line rationale**.
   - Show the facts you looked up that bear on it.
   - Wait for the user's decision. Fold it into the artifact (or note it for the
     author to fold in) before moving to the next node.
5. **Stop when shared understanding is reached** — every material decision made,
   no silent assumptions left. Do not act beyond sharpening the artifact.
6. **Emit the transcript.** Record each question, the recommended answer, the
   looked-up facts, and the user's decision, so the reasoning is durable. When
   run from `architect`, this is `_bmad-output/arch/<id>.grill.md`;
   standalone, write next to the artifact (or to
   `_bmad-output/grill/<name>.grill.md`) and tell the user the path.

## Anti-patterns (do not)

- Asking two things in one turn ("and also, what about…").
- Asking a question whose answer is a fact you could grep for.
- Presenting a bare question with no recommendation.
- Overriding the user's decision with your recommendation.
- Turning the grill into a gate/verdict — that is `architect validate` /
  `qa`, not this.

## Relationship to other skills

- **`architect grill`** invokes exactly these mechanics scoped to a BMAD
  arch plan/ADR, writing the transcript to `_bmad-output/arch/<id>.grill.md`.
