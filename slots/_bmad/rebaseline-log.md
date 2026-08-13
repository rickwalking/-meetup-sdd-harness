# Rebaseline Log (append-only, committed)

Every ratchet rebaseline is a committed, reviewable event . This log + the baseline diff are the DURABLE containment: kaizen reads the log; repeated down-waivers surface as a failure class (signal-sources §8).

## 2026-08-13T02:29:50+0000 — jscpd:duplication_pct — direction: hold

- tool: jscpd
- metric: duplication_pct
- old: None
- new: 0.0
- file_scope_delta: +5/-0 files; watermark 0 -> 5 (cumulative 0 fewer); identity: 0 baseline file(s) left scope
- config_hash_delta: none -> 1cb9ab267c93
- tool_version_delta: none -> 5.0.14
- catalog_contract_delta: unchanged
- measured_at: 2026-08-13T02:13:43+0000
- reason: initial baseline (S1 done)
- story_ref: n/a
- never_regress_artifact: n/a
- approver: Pedro Marins <ph.marins@hotmail.com>

## 2026-08-13T02:30:08+0000 — knip:dead_code_files — direction: hold

- tool: knip
- metric: dead_code_files
- old: None
- new: 0.0
- file_scope_delta: +5/-0 files; watermark 0 -> 5 (cumulative 0 fewer); identity: 0 baseline file(s) left scope
- config_hash_delta: none -> d0adb64bd3b2
- tool_version_delta: none -> 6.32.2
- catalog_contract_delta: unchanged
- measured_at: 2026-08-13T02:15:02+0000
- reason: initial baseline (S1 done)
- story_ref: n/a
- never_regress_artifact: n/a
- approver: Pedro Marins <ph.marins@hotmail.com>

## 2026-08-13T02:30:09+0000 — eslint-quality:quality_lint_problems — direction: hold

- tool: eslint-quality
- metric: quality_lint_problems
- old: None
- new: 0.0
- file_scope_delta: +5/-0 files; watermark 0 -> 5 (cumulative 0 fewer); identity: 0 baseline file(s) left scope
- config_hash_delta: none -> 8519e061032e
- tool_version_delta: none -> 10.8.1
- catalog_contract_delta: unchanged
- measured_at: 2026-08-13T02:13:44+0000
- reason: initial baseline (S1 done)
- story_ref: n/a
- never_regress_artifact: n/a
- approver: Pedro Marins <ph.marins@hotmail.com>

## 2026-08-13T02:30:09+0000 — stryker:mutation_score — direction: hold

- tool: stryker
- metric: mutation_score
- old: None
- new: 82.98
- file_scope_delta: +5/-0 files; watermark 0 -> 5 (cumulative 0 fewer); identity: 0 baseline file(s) left scope
- config_hash_delta: none -> 56dc3513198e
- tool_version_delta: none -> 9.6.1
- catalog_contract_delta: unchanged
- measured_at: 2026-08-13T02:29:03+0000
- reason: initial baseline (S1 done)
- story_ref: n/a
- never_regress_artifact: n/a
- approver: Pedro Marins <ph.marins@hotmail.com>
