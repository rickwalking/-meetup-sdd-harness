# Signal Sources — Phase 0 collection & clustering

Ported from the upstream project `kaizen-skill/references/signal-sources.md`, path-adapted to
the `_bmad/` + `_bmad-output/` state tree.

The collector subagent gathers from every source below, then **clusters into
failure classes** (recurring patterns), not a flat list of incidents. Rank
classes by `frequency × severity` and record example `file:line` refs for each.

## 0. Measurement rigor (read FIRST — false signal poisons every downstream stub)

Two mistakes shipped false facts in real kaizen tickets; both were only caught by
the Phase-3.6 external skeptical. Do NOT repeat them:

- **Word-boundary / AST patterns, never bare substrings.** `grep 'fetch('`
  matches `refetch(` → a false count. Use `grep -E '\bfetch\('` (or AST). The
  same applies to `isLoading`, `loading`, etc. — they are overloaded.
- **Verify "gate today / enforced" claims against the actual gate script** —
  never assume. Read the project's gate runner (the commands under
  `_bmad/harness.yaml` `gates.fast` / `gates.full`) and the linter config.
  Example trap: a `lint:changed` script that runs `eslint --quiet` gives
  warn-level rules **zero** CI enforcement despite "showing" in a full lint.
- **Triage tool output — detectors have false positives.** depcheck flags
  config-only devDeps (tailwindcss, eslint plugins, commitlint) as "unused";
  confirm before proposing removal.
- Every failure-class row must cite a **reproducible command + a real `file:line`.**

## 1. Loop trajectory + QA verdicts (`_bmad-output/harness/*.qa.json`)

```bash
ls -t _bmad-output/harness/*.qa.json
# recurring finding fingerprints across iterations (oscillation / plateau signal)
python3 - <<'PY'
import glob, json
from collections import Counter
c = Counter()
for p in glob.glob("_bmad-output/harness/*.qa.json"):
    try: d = json.load(open(p))
    except Exception: continue
    for f in d.get("findings", []):
        c[(f.get("dim"), f.get("fingerprint"))] += 1
for (dim, fp), n in c.most_common(20):
    print(n, dim, fp)
PY
```
A finding fingerprint recurring across iterations/stories is a top failure class:
"why does the loop keep producing this, and what upstream rule/gate prevents it?"

## 2. Story Dev Agent Records & review sections

```bash
grep -l "Dev Agent Record\|QA Results" docs/stories/*.md
```
Recurring blocker/warning themes (same rule cited, same dimension failing) across
stories in an epic are failure classes. Cross-reference the dimension
(ac_coverage / orphan / integrity) to target the right enforcement.

## 3. Code-reviewer comments (human + CodeRabbit)

```bash
gh pr list --state all --limit 30 --json number
gh pr view <PR#> --comments
```
Cluster by topic ("missing error handling", "magic strings", "N+1 query"). A
topic raised on many PRs is a class a lint rule / doc / template should pre-empt.

## 4. Integrity & suppression markers (sanctioned exceptions = rule candidates)

```bash
# every active suppression / sanctioned exception in the tree
grep -rnE "# *(noqa|type: *ignore|nosec|pragma: *no *cover)|eslint-disable|integrity-ok:" src app 2>/dev/null
```
Each long-lived suppression is a place the team chose to bypass a rule. If the
*same* bypass recurs, either the rule needs refinement (too broad) or a real fix
is overdue — Kaizen decides which. **Never** propose widening the suppression;
that violates the ratchet invariant.

## 5. Debt markers

```bash
grep -rnE "TODO|FIXME|HACK|XXX" src app 2>/dev/null
```
Cluster by area; a hotspot file accumulating debt is an architecture-improvement
class.

## Clustering output (`_bmad-output/harness/kaizen-<id>.signal.md`)

```markdown
# Kaizen Signal — <id>
Window: <range> | Sources: loop/QA, story records, reviewers, integrity, debt

## Failure Classes (ranked by frequency × severity)
| # | Class | Freq | Severity | Gate that should catch it | Example refs |
|---|-------|------|----------|---------------------------|--------------|
| 1 | New `# type: ignore` to pass typecheck | 7 | High | integrity | src/x.ts:42, … |
| 2 | Missing failure-path test for new AC | 5 | High | ac_coverage | src/y.ts:88, … |

## Notes
- which classes a *new* gate would have caught vs which need a doc/template/refactor
```

## Sweep vs incident scope

- **incident**: restrict every query to the one story/PR (its loop verdicts, its
  review section, its PR comments, its diff).
- **sweep**: widen to the last N days / last M PRs (default 7 days) and prefer
  classes appearing in **≥2 incidents** — single occurrences are usually better
  handled by a normal bugfix, not a rule change.

## 6. Session learnings (smart-handoff loop,) — `session` mode

`/handoff` distils each session into `_bmad/handoff/learnings-log.jsonl` (one
JSON record per session: `mission`, `problems[]` with
`root_cause`/`solution`/`status`, `landmines[]`, `decisions[]`). This is **lived
signal** — what sessions actually discovered — complementing the artifact signals
above.

```bash
# read only records newer than the watermark (what kaizen has not yet processed)
WM="$(cat _bmad/handoff/.kaizen-watermark 2>/dev/null || echo '')"
python3 - "$WM" <<'PY'
import json, sys
wm = sys.argv[1]
for line in open("_bmad/handoff/learnings-log.jsonl", encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    rec = json.loads(line)
    if not wm or str(rec.get("created_at", "")) > wm:
        print(json.dumps(rec, ensure_ascii=False))
PY
```

Clustering rules specific to this source:
- A `problem` with `status: open|workaround` is a **recurring-class candidate** —
  ask "what gate/lint/check/doc stops this whole class?", not "patch this one".
- A `landmine` is a **guard candidate** → `CLAUDE.md` / `AGENTS.md` / `docs/`
  (or an `integrity_patterns` entry) so the next session can't repeat it.
- A recurring `decision` across sessions is an **ADR candidate**.
- Apply the same measurement rigor (§0): verify each learning against live code
  before proposing — a session note can be stale or wrong.
- Prefer classes appearing in **≥2 sessions**; a one-off is usually a bugfix, not
  a rule change. The ratchet invariant still holds (UP/HOLD only).
- Advance `_bmad/handoff/.kaizen-watermark` ONLY after the Phase-4 human gate (or
  a documented abort) — never before.

## 7. Tier-outcome mismatch (architect idea-mode classifier feedback,)

A **tier-outcome mismatch** is a named signal: an idea the architect `idea` mode
classified at a LOW tier (T1/T2) whose dev loop later **escalated or grew beyond
its scoped tier** — e.g. a T1 hotfix that fanned out into new modules, triggered
a migration, or touched auth-adjacent surface it was not sized for.

```bash
# stories whose loop escalated / grew past their classified tier: cross-reference
# the story's tier frontmatter against escalation/handoff markers in its record
grep -lE "escalat|beyond scope|grew|re-tier|tier bump|handoff_on_blocker" docs/stories/*.md 2>/dev/null
```

Why it matters: `high_risk_areas` patterns are a **floor, not a ceiling** (the
idea-mode overfit guard). A mismatch is evidence the floor was too low — the
classifier under-tiered a real risk it did not yet have a declared pattern for.

Clustering rules specific to this source:
- A mismatch recurring on the SAME risk surface (novel integration, data
  migration, auth-adjacent) across **≥2 stories** is a **`high_risk_areas`
  update candidate** — propose the new pattern so the next idea gets floored up.
- A one-off mismatch is usually a bugfix/re-plan, not a rule change; apply the
  §0 measurement rigor (verify against the live record before proposing).
- The ratchet invariant still holds: `high_risk_areas` only GROWS (adds
  patterns) — never removes a pattern to make classification "pass" more often.

## 8. Quality-ratchet rebaseline log — `_bmad/rebaseline-log.md`

The committed, append-only log of every quality-ratchet rebaseline
(`harness doctor --rebaseline`). Each entry records a metric old→new, its
`direction`, the stated reason, the linked story/issue id, and the approver.
The `direction` values are `hold`, `up`, **`down (waived)`** (the metric got
worse) and **`down (scope)`** (the measured file set shrank beyond tolerance —
waiver-class regardless of what the metric did, and it counts toward decay
exactly like a metric waiver). **Down-waivers of EITHER kind are the failure signal** — a
rebaseline that made a metric worse, or that shrank what is measured, is a
deliberate loosening forced through the escape hatch; repeated ones are a class,
not a one-off.

**Read the COMMITTED log, not the working-tree file.** The ratchet itself counts
waivers from the union of `git show HEAD:_bmad/rebaseline-log.md` and the working
tree, and accepts clearing events only from HEAD; a kaizen pass that reads an
uncommitted working copy is reading something the ratchet does not believe.

```bash
# down-waivers per metric (the anti-Goodhart signal), most recent first — read
# the COMMITTED log, which is what the ratchet authenticates against
git show HEAD:_bmad/rebaseline-log.md 2>/dev/null | grep -E '^## .* — direction: down'
# cluster: which metric is being re-waived, and with which story refs
python3 - <<'PY'
import re, collections, subprocess
p = subprocess.run(["git", "show", "HEAD:_bmad/rebaseline-log.md"],
                   capture_output=True, text=True)
if p.returncode != 0:
    raise SystemExit           # never committed ⇒ no authenticated signal yet
txt = p.stdout
c = collections.Counter()
for m in re.finditer(r'^## (\S+) — (\S+) — direction: (down[^\n]*)', txt, re.M):
    c[m.group(2)] += 1
for metric, n in c.most_common():
    print(n, metric)
PY
```

Clustering rules specific to this source:
- **≥2 down-waivers on the SAME metric inside the configured decay window** is
  exactly the DECAY threshold the comparator hard-fails on (`ratchet_check.py`
  exit 26). The window is **configurable** — read it from the project snapshot
  (`quality_gates.down_waiver_decay_days`, shipped default 90, minimum 30);
  the comparator's own message names the window it actually used, so trust that
  over any number written here. A decayed metric is a **required kaizen review**:
  restore the baseline or re-tier the gate, record it in the kaizen report, then
  append an `- event: kaizen-review` entry **AND COMMIT IT**.
  **Committing is not optional and not a tidiness note:**
  decay is cleared ONLY by a kaizen-review entry present in
  `git show HEAD:_bmad/rebaseline-log.md`. An uncommitted append clears nothing —
  the gate stays red on both the read path (26) and the write path (43) — so a
  kaizen pass that appends and stops would see the metric stay decayed and
  wrongly conclude the ratchet is broken. The sequence is: append the entry →
  `git add _bmad/rebaseline-log.md` → commit → re-run the gate to confirm it is
  green. Never widen the metric to make it "pass" — that violates the
  up-or-hold-only ratchet invariant.
- A recurring reason theme across down-waivers ("generated code", "third-party
  types") is a **config/exclusion candidate** — the exclusion belongs in the
  hash-locked tool config (reviewed), not repeated per-rebaseline.
- Apply §0 rigor: verify each waiver against the linked story/artifact before
  proposing — a stale reason is not evidence.
