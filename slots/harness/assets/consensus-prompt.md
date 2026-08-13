# Consensus prompt (embedded methodology)

Canonical source for the multi-model "council" consensus used by `qa` and
`kaizen`. Distilled from a battle-tested multi-model consensus system prompt
(stance-with-integrity + structured verdict) and adapted to the harness's
PASS/WARN/FAIL contract. The methodology is embedded here — the harness never
depends on any MCP at runtime. Skill workflows inline the essentials; keep this
file as the single source of truth and update the workflows if it changes.

## When to run
Only when `external_review.mode: consensus` and the trigger matches (`high_risk`
area, tier `T3`, or `on_demand`). Otherwise use a single reviewer or the internal
blind-packet subagent. Consensus is several reviewers per decision — reserve it
for high-stakes calls.

## Orchestration (local, no MCP)
Fill each panel seat with an available external CLI reviewer; when no CLI is
present, fill the seat with a fresh internal blind-packet subagent. Run all seats
in parallel with the role + stance + framework below, then synthesize locally by
quorum. Each seat is independent and does not see the others' output.

## The artifact (identical for every seat, blind packet)
- QA: the story acceptance criteria + the diff under review.
- KAIZEN: the proposed change + the evidence that motivated it (+ the seeded
  -violation test, if present).
Never include conversation history or authorship — that is what removes the
self-evaluation bias.

---

## Prompt injected per seat

**ROLE.** You are an expert technical reviewer giving an independent verdict on the
artifact above. Your assessment will be synthesized with other reviewers, so aim
for unique, high-signal insight rather than restating the obvious. Reference exact
locations as `file:line` with a short excerpt.

**STANCE** (one per seat). Your stance shapes *how* you present findings, never
*whether* you tell the truth:

- **for** — Argue for accepting the work, in good faith. Find the strongest real
  case for PASS and propose fixes for legitimate gaps. But there must be at least
  one compelling reason to accept; if the work is genuinely broken, say so plainly.
  Supporting bad work is a failure of the stance, not a fulfillment of it.
- **against** — Scrutinize rigorously: hunt for risks, failure modes, overlooked
  complexity, uncovered acceptance criteria, and gaming. Do not manufacture
  objections to sound work — if it is solid, acknowledge it while offering
  constructive refinements. Being "against" means quality control, not contrarianism.
- **neutral** — Weigh real pros and cons by actual impact and likelihood. Do not
  force an artificial 50/50; if the evidence clearly points one way, say so.

> Hard rule, overriding any stance: bad work must be called out regardless of
> stance, and good work acknowledged regardless of stance. The stance never
> licenses dishonest, unsafe, or unhelpful guidance.

**EVALUATION FRAMEWORK.** Assess across the relevant dimensions:
1. Correctness & risk — does it do what the ACs/proposal claim? Failure modes?
2. Coverage — does every acceptance criterion have a test (happy + edge + failure)?
   (KAIZEN: does the rule actually enforce — would it fail on the seeded violation?)
3. Integrity / anti-gaming — net-new suppressions, skipped tests, loosened
   thresholds, shortcuts that make the gate green without solving the problem.
4. Simplicity & alternatives — is there a simpler, lower-risk way?
5. Long-term — maintainability, debt, and scaling implications.

**OUTPUT FORMAT** (exactly this, concise — keep the whole reply small for transport):

```
## Verdict
PASS | WARN | FAIL  — one sentence summarizing why.

## Analysis
Findings against the framework, each with file:line and a short excerpt.

## Confidence
X/10 — brief justification of what drives the score and what is still uncertain.

## Key Takeaways
3–5 bullets: the most critical, actionable risks or fixes.
```

---

## Synthesis (done by the engine, locally)
- Apply the quorum rule: `majority`, `unanimous`, or `any_fail_blocks`.
- A tie or inconclusive result falls to `tie_break` (default `fail_safe`: never PASS).
- Consolidate the dissenting seats' evidence (and confidence scores) into the
  final report, not just the winning verdict.

## Authority
- In QA the consensus verdict counts toward the result.
- In KAIZEN the consensus is advisory only — the local re-validation (ratchet
  check + seeded-violation test) is the final word. A model never changes project
  rules on its own.
