# Option matrix — slots-demo research round 1

## O1. Coverage ratchet mechanism

| Option                                                             | Pros                                                                                 | Cons                                                         | Risk | Effort |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------ | ------------------------------------------------------------ | ---- | ------ |
| **Fixed thresholds + `npm run ratchet` bump script (RECOMMENDED)** | Human-gated raise mirrors the talk's ratchet invariant; zero stage flakiness; simple | Manual bump step                                             | Low  | S      |
| `thresholds.autoUpdate` always on                                  | Built-in, zero code                                                                  | Rewrites config on stage; V8 variance history (#9227 et al.) | Med  | XS     |
| Slip-detector (committed baseline JSON + diff script)              | Per-file signal, best narrative                                                      | DIY script to explain/maintain                               | Med  | M      |

## O2. better-sqlite3 safety posture

| Option                                                                                                         | Pros                                 | Cons                                                 | Risk | Effort |
| -------------------------------------------------------------------------------------------------------------- | ------------------------------------ | ---------------------------------------------------- | ---- | ------ |
| **Pin latest + `pool:'forks'` default + `.nvmrc` + warm `npm ci` + node_modules tarball backup (RECOMMENDED)** | Covers every documented stage-killer | None material                                        | Low  | S      |
| Pin only, rely on prebuilds                                                                                    | Simple                               | Venue network / ABI drift can still bite             | Med  | XS     |
| Avoid native dep (sql.js / node:sqlite)                                                                        | No native risk                       | Diverges from user's grill decision (better-sqlite3) | —    | —      |

## O3. Stage time-travel mechanism

| Option                                                                  | Pros                                                                          | Cons                                                                              | Risk    | Effort |
| ----------------------------------------------------------------------- | ----------------------------------------------------------------------------- | --------------------------------------------------------------------------------- | ------- | ------ |
| **Zero-padded annotated tags + `goto.sh N` reset script (RECOMMENDED)** | Real git history as artifact; immutable pointers; script beats typed commands | Still live git                                                                    | Low-Med | S      |
| doitlive / Demo Time scripted replay                                    | Zero typo risk, looks live                                                    | The "live" loop segment must be genuinely live — replay only fits narration beats | Low     | M      |
| Problem/solution directories (epicweb-dev style)                        | No git state at all                                                           | Loses "history as artifact" beat and the SDD git narrative                        | Low     | M      |

## O4. Parachute for the live loop segment

| Option                                                                                                                                | Pros                                                                              | Cons                                                                    | Risk | Effort |
| ------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- | ----------------------------------------------------------------------- | ---- | ------ |
| **Asciinema/video of the converged loop, embedded in deck + pre-run canned prompt within 24h + second model hot spare (RECOMMENDED)** | Two ways to succeed for the one unbounded-risk segment; honest (labeled fallback) | Prep time                                                               | Low  | M      |
| No fallback                                                                                                                           | —                                                                                 | Temp-0 nondeterminism is real (80/1000 divergent); unbounded            | High | 0      |
| Fully canned "live" segment                                                                                                           | Zero risk                                                                         | Dishonest for a talk whose thesis is the live loop; reputational hazard | Med  | S      |

## O5. Harness-skill gap (referenced 5x by the eight vendored skills)

| Option                                                | Pros                                                                    | Cons                                               | Risk | Effort |
| ----------------------------------------------------- | ----------------------------------------------------------------------- | -------------------------------------------------- | ---- | ------ |
| **Vendor the harness skill as a ninth skill (RECOMMENDED)** | No dangling refs; `init harness`/doctor is literally the talk's subject | One more skill to strip (but it's small)           | Low  | S      |
| Neutralize harness refs in the eight                  | Keeps the chosen set                                                    | Broken-sentence edits across 5 files; audit burden | Med  | M      |

## O6. Referenced-but-out-of-scope skills (teach 2x, coderabbit-loop 1x)

| Option                                  | Pros                   | Cons                                         | Risk | Effort |
| --------------------------------------- | ---------------------- | -------------------------------------------- | ---- | ------ |
| **Neutralize references (RECOMMENDED)** | Talk scope stays tight | Minor prose edits                            | Low  | XS     |
| Vendor them too                         | Complete family        | More concepts than the 40-min talk can carry | Med  | M      |

## O7. AE-#### rule-name stripping convention

| Option                                                                                          | Pros                                       | Cons                                         | Risk | Effort |
| ----------------------------------------------------------------------------------------------- | ------------------------------------------ | -------------------------------------------- | ---- | ------ |
| **Drop the AE numbers, keep the rule description — e.g. "guarded-worktree rule" (RECOMMENDED)** | Prose stays meaningful; no project leakage | 49 occurrences need careful rewrite          | Low  | M      |
| Delete rule citations wholesale                                                                 | Fast                                       | Gutted prose, dangling "the rule" references | Med  | S      |
