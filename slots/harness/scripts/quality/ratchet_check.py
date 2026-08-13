#!/usr/bin/env python3
"""ratchet_check.py — THE deterministic quality-ratchet comparator.

The measurement cage around the LLM dev loop. It compares a tool's JSON output
against the committed `_bmad/quality-baseline.json` and emits a machine-readable
JSON verdict per metric. NO LLM ANYWHERE IN THE VERDICT PATH — every decision is
a deterministic comparison. The comparator is READ-ONLY: it never writes the
baseline (tighten is propose→human-approve, grill #3) and therefore takes NO
lockfile (state that: only WRITERS lock — see scripts/lib/harness_lock.py).

Exit-code classes (each DISTINCT and documented — `test/in-container.sh`'s
`phase-q3-quality-ratchet` has a fixture for every one of them, including the
usage class 2, and each fixture is mutation-verified):
  0   PASS   — metric equal or better vs baseline; BETTER emits a tighten-PROPOSAL
              line (never auto-writes the baseline).
  20  metric WORSE than baseline (direction-aware).
  21  denominator shrink beyond tolerance (scope shrank — "measure less to look
              better"); names the files that left scope. Renames do NOT count as
              shrinkage; deletions within tolerance PASS with a note.
  22  config-hash mismatch — the config_owner file changed outside a reviewed
              upgrade; names the file.
  23  unsupported tool version / output schema — tool_version drift, or the
              metric_extract path did not resolve (never a generic metric FAIL).
  24  no baseline — "run init/suggest-gates" (never PASS, never a crash).
  25  git conflict markers detected in baseline/log — refuses (merge divergence
              stays manual, single-dev prototype).
  26  ratchet DECAYED — 2 down-waivers on this metric within the rolling decay
              window (default 90 days); the gate hard-fails until a kaizen review
              (distinct, reuses the 20-range as the story specifies).
  30  BAD CONFIG — a quality_gates knob (denominator_tolerance / decay_days) is
              out of its sane range; REFUSE loudly, never silently clamp.
  31  NO SCOPE EVIDENCE — the denominator cannot be judged: the baseline records
              no measured scope at all, or its scope has no `file_list` (the
              identity half would silently not run), or this run produced no
              sidecar / an unreadable one / one whose `files` are not real files on
              disk. FAILS CLOSED (QA Iter4 B3, widened Iter5): the sidecar lives in
              gitignored scratch, so `rm` used to silently disable the denominator
              ratchet with a PASS verdict and no audit trail — and a baseline with
              no scope block did the same thing from the other direction.
  33  CATALOG CONTRACT MISMATCH / INVALID ENTRY — the catalog's MEASUREMENT
              SEMANTICS for this tool (measures, direction, metric_kind,
              metric_extract, never_regress, measures_extensions, command,
              config_owner, output, output_file) differ from the ones the baseline
              locked, or the live entry does not pass schema validation at all. The
              catalog defines what "better" MEANS *and what gets measured*, and in
              a consumer project it lives outside the project's git history, so a
              `direction:` flip or an appended `--min-tokens 999999` is invisible
              to "review the committed diff" (QA Iter4 H2, completed Iter5).
              Symmetric with the config_owner hash lock (22).
  34  UNCOMMITTED BASELINE WEAKENING — the working-tree baseline for this tool is
              LOOSER than the one committed at HEAD (metric bar raised, watermark
              lowered, file_list trimmed, config_hash/tool_version cleared, or the
              contract re-recorded). The containment argument rests entirely on the
              committed audit trail, so a loosening that never reaches git is the
              same laundering the decay authentication closes, reached through the
              other committed artifact (QA Iter5).
  45  NOT A PROVENANCED MEASUREMENT — the scope sidecar does not bind to THIS
              output (no provenance stamp, or `provenance.output_sha256` != the
              output's bytes). Same check, same exit number as rebaseline.py: Iter4
              verified the stamp on the WRITE path only, so overwriting a
              gitignored `o.json` while leaving its sidecar untouched turned a FAIL
              into a PASS with a tighten-proposal (QA Iter5).
  2   usage / IO (bad args, unknown tool, unreadable catalog/output/baseline).

Denominator ratchet has TWO halves, both required (AC-3):
  * COUNT — cumulative vs the committed per-tool `scope.watermark_files`
    (largest-ever count), so stepwise erosion crosses the line even when each step
    is under tolerance (rc.scope_shrink_beyond_tolerance, shared with rebaseline).
  * IDENTITY — MEMBERSHIP of the baseline's `file_list` (rename-resolved), so
    padding cannot defeat it (rc.scope_identity_loss). Before QA Iter4 the identity
    fields were written and never read: deleting 10 real modules and adding 10
    pad files held the count, dropped the metric, and PASSED.
Only files the tool actually measures count — run_tool.py filters the scope by the
entry's declared `measures_extensions`, and the comparator re-applies that filter.

Baseline schema (committed, reviewed like code):
  {
    "schema_version": 1,
    "tools": {
      "<tool-id>": {
        "metric_value": <number>,
        "contract": {                        # catalog MEASUREMENT SEMANTICS, locked (33)
          "measures": "<id>", "direction": "...", "metric_kind": "...",
          "metric_extract": "$...", "never_regress": <bool>,
          "measures_extensions": [".py", ...],
          "command": ["<argv>", ...],        # WHAT is measured, not just how judged
          "config_owner": "<path>"|null,     # the file the 22 hash-lock protects
          "output": "file|stdout|directory", "output_file": "<name>"|null
        },
        "scope": {
          "files": <int>, "lines": <int>,
          "file_list": [<path>, ...],       # identity half + rename detection
          "file_list_hash": "<sha256>",
          "watermark_files": <int>,          # largest-ever count (count half)
          "config_hash": "<sha256>" | null,
          "tool_version": "<str>",
          "git_commit": "<sha>" | null       # commit the baseline was measured at
        },
        "measured_at": "<iso8601>"
      }
    }
  }

Current scope comes from a sidecar `<output>.scope.json` (written by run_tool.py,
or passed via --scope). It must be a PROVENANCED measurement of THIS output —
`provenance.output_sha256` must equal the output's bytes and its mandatory
`file_list_hash` must match its own `files` list (else exit 45), the files it
claims must actually exist (else 31), and the baseline must itself record a scope
WITH a `file_list` (else 31). Every one of those is fail-closed: both the output
and the sidecar are gitignored scratch, so any hole here is a PASS that leaves
nothing in git for the integrity dimension or kaizen to read.

pyyaml is optional (yamlite fallback; FORCE_YAMLITE=1 forces it) — only the
catalog is YAML; the baseline and tool outputs are JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ratchet_common as rc  # noqa: E402

RC_OK = 0
RC_METRIC_WORSE = 20
RC_DENOM_SHRINK = 21
RC_CONFIG_HASH = 22
RC_UNSUPPORTED = 23
RC_NO_BASELINE = 24
RC_CONFLICT = 25
RC_DECAYED = 26
RC_BAD_CONFIG = 30     # quality_gates knob out of sane range (Iter3 #3) — refuse, never clamp
RC_NO_SCOPE = 31       # the denominator cannot be judged (Iter4 B3, widened Iter5) — fail CLOSED
RC_CONTRACT = 33       # catalog semantics differ from the lock, or the entry is invalid (Iter4 H2 / Iter5)
RC_UNCOMMITTED = 34    # working-tree baseline is LOOSER than HEAD's (Iter5)
RC_NO_PROVENANCE = 45  # the sidecar does not bind to THIS output — same number as rebaseline.py
RC_USAGE = 2

# The baseline is MEASURED, never hand-authored (AC-4): it is created only by a
# measurement run (Q3B suggest-gates) or a reviewed rebaseline — never edited by
# hand. This comparator READS it; the tighten path is propose→human-approve.
# Tolerance + decay-window defaults live in ratchet_common (rc.DEFAULT_TOLERANCE /
# rc.DEFAULT_DECAY_DAYS) and are resolved via rc.load_quality_config so the code
# default and the snapshot `quality_gates` keys are ONE source of truth (QA F11);
# out-of-range values REFUSE (exit 30), never silently clamp (Iter3 #3).


def _emit(verdict: dict, rc_code: int) -> int:
    verdict["exit_code"] = rc_code
    verdict["backend"] = rc.backend_name()
    print(json.dumps(verdict, indent=2, sort_keys=True))
    return rc_code


def _watermark(baseline_scope) -> int:
    """Largest-ever file count for the tool (QA Iter3 item 2). Falls back to the
    stored `files` count for baselines written before the watermark existed."""
    wm = baseline_scope.get("watermark_files")
    if isinstance(wm, int):
        return wm
    files = baseline_scope.get("files")
    return int(files) if isinstance(files, int) else 0


def _classify_scope(baseline_scope, cur_files, project_root, tolerance):
    """Return (ok, note, offending). BOTH halves of AC-3 are applied:

      COUNT    — cumulative shrink vs the watermark (largest-ever count), so many
                 sub-tolerance steps still cross the line (QA Iter3 #2/#12).
      IDENTITY — membership loss from the baseline's `file_list`, rename-resolved
                 (QA Iter4 B2). Count alone is defeated by substitution: delete 10
                 real modules, add 10 pads, count holds, metric collapses.

    Either half over tolerance ⇒ ok=False. Renames preserve the count AND are
    resolved out of the identity set, so a rename is never shrinkage."""
    cur_set = set(str(x) for x in cur_files)
    watermark = _watermark(baseline_scope)
    beyond_count, deleted, allowed = rc.scope_shrink_beyond_tolerance(watermark, len(cur_set), tolerance)

    base_list = baseline_scope.get("file_list")
    base_list = base_list if isinstance(base_list, list) else []
    renames, git_ok = rc.git_renames(project_root, baseline_scope.get("git_commit"))
    beyond_identity, missing, id_allowed = rc.scope_identity_loss(
        base_list, cur_set, renames, tolerance
   )
    offending = missing

    count_note = (
        f"count: cumulative shrink vs watermark {watermark} is {deleted} file(s); "
        f"tolerance={allowed} ({tolerance:.0%} of {watermark})"
   )
    # NEVER emit an attestation for a check that did not run (QA Iter5 MEDIUM):
    # with an empty baseline file_list the identity half is vacuous, yet the
    # verdict still reported "identity: 0 baseline file(s) left scope
    # (rename-resolved)" — a string asserting a comparison that never happened.
    # (A baseline that reaches here always HAS a file_list: main() refuses one
    # without it with exit 31. This branch is the belt to that braces.)
    if not base_list:
        id_note = "identity: NOT CHECKED — the baseline records no file_list"
    else:
        how = (
            "rename-resolved" if git_ok else
            "git UNAVAILABLE — renames NOT resolved, every removed file counted as "
            "a deletion (conservative)"
       )
        id_note = (
            f"identity: {len(missing)} of {len(base_list)} baseline file(s) left scope "
            f"({how}); tolerance={id_allowed}"
       )
    note = f"{count_note}; {id_note}"
    if beyond_count:
        return False, "beyond tolerance (COUNT) — " + note, offending
    if beyond_identity:
        return False, "beyond tolerance (SCOPE IDENTITY — padding does not hide a deletion) — " + note, offending
    kind = "scope grew or held" if deleted <= 0 else "within tolerance"
    return True, f"{kind} — {note}", offending


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Quality-ratchet comparator (deterministic).")
    ap.add_argument("--tool", required=True, help="catalog tool id (e.g. jscpd)")
    ap.add_argument("--output", required=True, help="tool JSON output file")
    ap.add_argument("--baseline", default="_bmad/quality-baseline.json")
    default_catalog = str(Path(__file__).resolve().parents[2] / "assets" / "quality-tool-catalog.yaml")
    ap.add_argument("--catalog", default=default_catalog)
    ap.add_argument("--extension", default=None,
                    help="project extension _bmad/quality-tools.yaml (same lookup run_tool.py uses)")
    ap.add_argument("--project-root", default=os.getcwd())
    ap.add_argument("--rebaseline-log", default="_bmad/rebaseline-log.md")
    ap.add_argument("--snapshot", default=None, help="project snapshot for quality_gates config (default: <root>/_bmad/harness.yaml)")
    ap.add_argument("--scope", default=None, help="scope sidecar JSON (default: <output>.scope.json)")
    ap.add_argument("--tolerance", type=float, default=None, help="denominator-shrink tolerance (overrides snapshot)")
    ap.add_argument("--decay-days", type=int, default=None, help="down-waiver decay window days (overrides snapshot)")
    ap.add_argument("--tool-version", default=None, help="version of the tool that produced --output")
    args = ap.parse_args(argv)

    project_root = Path(args.project_root).resolve()
    tool = args.tool

    # Quality config: snapshot `quality_gates` block, CLI flags override (QA F11).
    # Out-of-range knobs REFUSE loudly (exit 30) — never silently clamped (Iter3 #3).
    snap_path = Path(args.snapshot) if args.snapshot else project_root / "_bmad" / "harness.yaml"
    qc = rc.load_quality_config(snap_path)
    tolerance = args.tolerance if args.tolerance is not None else qc["tolerance"]
    decay_days = args.decay_days if args.decay_days is not None else qc["decay_days"]
    try:
        rc.check_thresholds(tolerance, decay_days)
    except rc.ConfigError as exc:
        return _emit({"valid": False, "verdict": "BAD_CONFIG", "message": str(exc)}, RC_BAD_CONFIG)

    # ── catalog entry (base catalog THEN project extension — the same lookup
    #    run_tool.py uses, so a tool that can be RUN can also be COMPARED). Before
    #    QA Iter5 the comparator had no --extension at all: an extension-declared
    #    tool exited 2 here, i.e. a gate that could never fail. ──
    try:
        entry, entry_trust, entry_source = rc.find_entry(
            Path(args.catalog), Path(args.extension) if args.extension else None, tool
       )
    except Exception as exc:  # noqa: BLE001
        return _emit({"valid": False, "error": f"catalog unreadable: {exc}"}, RC_USAGE)
    if entry is None:
        return _emit({"valid": False, "error": f"tool {tool!r} not in catalog/extension"}, RC_USAGE)
    metric_id = str(entry.get("measures"))
    metric_key = f"{tool}:{metric_id}"
    direction = entry.get("direction")
    never_regress = bool(entry.get("never_regress"))

    verdict = {
        "tool": tool,
        "metric": metric_id,
        "direction": direction,
        "never_regress": never_regress,
        "valid": False,
    }

    # ── baseline present? (24 — never PASS, never crash) ──
    base_path = rc.project_path(project_root, args.baseline)
    if not base_path.is_file():
        verdict["verdict"] = "NO_BASELINE"
        verdict["message"] = (
            f"no baseline at {base_path} — run `harness init` / "
            "`doctor --suggest-gates` to measure and commit one"
       )
        return _emit(verdict, RC_NO_BASELINE)

    base_text = base_path.read_text()

    # ── git conflict markers in baseline OR log (25) ──
    # Checked on BOTH copies of the log for the same reason decay accrual is: the
    # working-tree copy is not the only one the verdict depends on, and markers in
    # the COMMITTED copy would silently corrupt the authenticated evidence.
    log_path = rc.project_path(project_root, args.rebaseline_log)
    log_text = log_path.read_text() if log_path.is_file() else ""
    committed_log, _clog_ok = rc.committed_file_text(project_root, log_path)
    if rc.has_conflict_markers(base_text) or rc.has_conflict_markers(log_text) \
            or rc.has_conflict_markers(committed_log):
        which = base_path if rc.has_conflict_markers(base_text) else log_path
        verdict["verdict"] = "CONFLICT_MARKERS"
        verdict["message"] = (
            f"git conflict markers detected in {which} — refusing. Resolve the "
            "merge divergence manually (single-dev prototype: no auto-merge)."
       )
        return _emit(verdict, RC_CONFLICT)

    try:
        baseline = json.loads(base_text)
    except json.JSONDecodeError as exc:
        return _emit({"valid": False, "error": f"baseline JSON invalid: {exc}"}, RC_USAGE)
    tool_base = (baseline.get("tools") or {}).get(tool)
    if not isinstance(tool_base, dict):
        verdict["verdict"] = "NO_BASELINE"
        verdict["message"] = f"no baseline entry for tool {tool!r} — run suggest-gates"
        return _emit(verdict, RC_NO_BASELINE)
    base_scope = tool_base.get("scope") or {}

    # ── catalog CONTRACT lock (33) — the catalog defines what "better" means ──
    locked = tool_base.get("contract")
    current_contract = rc.catalog_contract(entry)
    if not isinstance(locked, dict):
        verdict["verdict"] = "CATALOG_CONTRACT_MISSING"
        verdict["message"] = (
            f"baseline entry for {tool!r} locks no catalog `contract` block — refusing. "
            "The catalog's measurement semantics (measures, direction, metric_kind, "
            "metric_extract, never_regress, measures_extensions, command, config_owner, "
            "output, output_file) decide what 'better' MEANS and WHAT GETS MEASURED, and "
            "the catalog can live outside this project's git history, so they must be "
            "pinned in the committed baseline. Re-measure via "
            f"`harness doctor --rebaseline {metric_id}` to record them."
       )
        return _emit(verdict, RC_CONTRACT)
    diffs = rc.contract_diff(locked, current_contract)
    if diffs:
        verdict["verdict"] = "CATALOG_CONTRACT_MISMATCH"
        verdict["contract_delta"] = diffs
        verdict["message"] = (
            f"catalog semantics for {tool!r} changed outside a reviewed rebaseline: "
            + "; ".join(diffs)
            + f". Refusing (a flipped `direction` turns a regression into a tighten-"
              f"proposal; an appended `--min-tokens 999999` makes the tool measure "
              f"nothing). Route to `harness doctor --rebaseline {metric_id}`."
       )
        return _emit(verdict, RC_CONTRACT)

    # ── the live catalog ENTRY must itself be valid (33) ──
    # run_tool.py refused a malformed entry at schema time; the comparator used the
    # same entry's `direction` / `metric_extract` / `measures_extensions` without
    # ever validating it, and so did rebaseline.py — the same "one path validates,
    # the twin path does not" class as the blocker (QA Iter5). Trust is PROVENANCE
    # (which FILE the entry came from), never self-declared.
    entry_errors = rc.validate_entry(entry, entry_trust)
    if entry_errors:
        verdict["verdict"] = "CATALOG_ENTRY_INVALID"
        verdict["entry_source"] = str(entry_source)
        verdict["entry_trust"] = entry_trust
        verdict["errors"] = entry_errors
        verdict["message"] = (
            f"the catalog entry for {tool!r} in {entry_source} does not pass schema "
            f"validation at {entry_trust} trust — refusing to judge a metric defined by "
            "an invalid entry: " + "; ".join(entry_errors)
       )
        return _emit(verdict, RC_CONTRACT)

    # ── the baseline must not have been LOOSENED without landing in git (34) ──
    weak, weak_checked = rc.baseline_weakening(project_root, base_path, baseline, tool)
    verdict["baseline_vs_head_checked"] = weak_checked
    if weak:
        verdict["verdict"] = "UNCOMMITTED_BASELINE_WEAKENING"
        verdict["weakening"] = weak
        verdict["message"] = (
            f"the working-tree baseline for {tool!r} is LOOSER than the one committed at "
            "HEAD: " + "; ".join(weak) + ". Refusing — the containment argument rests on "
            "the COMMITTED audit trail, so a loosening that never reaches git is exactly "
            "the laundering the decay authentication closes, reached through the other "
            f"committed artifact. Commit the rebaseline (`doctor --rebaseline {metric_id}` "
            "commits it for you) or revert the edit."
       )
        return _emit(verdict, RC_UNCOMMITTED)

    # ── decayed? (26) — hard-fail regardless of current metric ──
    # BOTH SIDES of the decay record are AUTHENTICATED (QA Iter5 — the REPEAT
    # blocker). Iter4 authenticated decay CLEARING against git HEAD and left decay
    # ACCRUAL being read from the working-tree file, so the ratchet was still
    # resettable — from the other side: a committed log with 2 in-window
    # down-waivers gave 26 DECAYED, then `: > _bmad/rebaseline-log.md` (uncommitted)
    # gave 0 PASS. Accrual is now the UNION of the committed and working-tree
    # entries (the working tree may only ADD a waiver, never remove one); clearing
    # stays committed-only.
    count, decayed, reviews, log_git_ok = rc.decay_state_authenticated(
        project_root, log_path, log_text, metric_key, decay_days
   )
    if decayed:
        verdict["verdict"] = "DECAYED"
        verdict["down_waivers_in_window"] = count
        verdict["committed_kaizen_reviews_in_window"] = len(reviews)
        verdict["decay_evidence_authenticated"] = log_git_ok
        verdict["message"] = (
            f"ratchet decayed — {count} down-waivers on {metric_key} within the "
            f"rolling {decay_days} days; gate hard-fails until a kaizen pass reviews "
            "the metric and COMMITS the review. Waivers are counted from the UNION of "
            f"`git show HEAD:{log_path}` and the working-tree log, so truncating or "
            "rewriting the file removes nothing; and only a kaizen-review entry present "
            "in the COMMITTED log clears this — an uncommitted append does not."
       )
        return _emit(verdict, RC_DECAYED)

    # ── read tool output + extract metric (23 on schema mismatch) ──
    out_path = Path(args.output)
    if not out_path.is_file():
        return _emit({"valid": False, "error": f"tool output not found: {out_path}"}, RC_USAGE)
    try:
        data = json.loads(out_path.read_text())
    except json.JSONDecodeError as exc:
        verdict["verdict"] = "UNSUPPORTED_SCHEMA"
        verdict["message"] = f"tool output is not valid JSON: {exc}"
        return _emit(verdict, RC_UNSUPPORTED)

    # tool_version drift (23 — distinct from a metric FAIL; a tool upgrade is a
    # rebaseline event, never a silent apples-to-oranges compare).
    # The version contract is NOT opt-in (QA Iter4 M5): when the baseline records a
    # tool_version, OMITTING --tool-version used to skip the check entirely, so the
    # cheapest bypass was to drop a flag. A missing flag is now the same distinct
    # refusal as a mismatch.
    base_version = base_scope.get("tool_version")
    if base_version is not None and args.tool_version is None:
        verdict["verdict"] = "UNSUPPORTED_VERSION"
        verdict["baseline_tool_version"] = base_version
        verdict["message"] = (
            f"baseline pins tool_version {base_version} but --tool-version was not "
            "supplied — the version contract is not opt-in; pass the version of the "
            "tool that produced this output"
       )
        return _emit(verdict, RC_UNSUPPORTED)
    if args.tool_version is not None and base_version is not None and str(args.tool_version) != str(base_version):
        verdict["verdict"] = "UNSUPPORTED_VERSION"
        verdict["baseline_tool_version"] = base_version
        verdict["current_tool_version"] = args.tool_version
        verdict["message"] = (
            f"tool version {args.tool_version} != baseline {base_version} — upgrading "
            "a tool is a rebaseline event (re-measure under the new version); refusing "
            "to compare semantically different numbers"
       )
        return _emit(verdict, RC_UNSUPPORTED)

    try:
        current = rc.extract_metric(data, str(entry.get("metric_extract")))
    except rc.ExtractError as exc:
        verdict["verdict"] = "UNSUPPORTED_SCHEMA"
        verdict["message"] = f"metric_extract did not resolve — output schema changed: {exc}"
        return _emit(verdict, RC_UNSUPPORTED)

    try:
        baseline_value = float(tool_base.get("metric_value"))
    except (TypeError, ValueError):
        # A malformed baseline is a documented refusal, not an uncaught traceback
        # outside the exit taxonomy (QA Iter4 LOW).
        verdict["verdict"] = "UNSUPPORTED_SCHEMA"
        verdict["message"] = (
            f"baseline entry for {tool!r} has no numeric `metric_value` "
            f"({tool_base.get('metric_value')!r}) — the baseline is malformed; "
            "re-measure via suggest-gates / doctor --rebaseline"
       )
        return _emit(verdict, RC_UNSUPPORTED)
    verdict["baseline_value"] = baseline_value
    verdict["current_value"] = current

    # ── config-owner hash integrity (22) ──
    config_owner = entry.get("config_owner")
    base_cfg_hash = base_scope.get("config_hash")
    # Only enforce when the baseline actually LOCKED a config hash. A baseline
    # with config_hash null (e.g. config not yet materialized) does not enforce
    # integrity for that file — nothing to compare against.
    if config_owner and base_cfg_hash is not None:
        cfg_path = project_root / str(config_owner)
        if not cfg_path.is_file():
            verdict["verdict"] = "CONFIG_HASH_MISMATCH"
            verdict["config_owner"] = str(config_owner)
            verdict["message"] = (
                f"config_owner file '{config_owner}' is missing but the baseline "
                "locked its hash — changed outside a reviewed upgrade"
           )
            return _emit(verdict, RC_CONFIG_HASH)
        cur_cfg_hash = rc.sha256_file(cfg_path)
        if cur_cfg_hash != base_cfg_hash:
            verdict["verdict"] = "CONFIG_HASH_MISMATCH"
            verdict["config_owner"] = str(config_owner)
            verdict["message"] = (
                f"config file '{config_owner}' changed outside a reviewed upgrade "
                f"(hash {cur_cfg_hash[:12]} != baseline {str(base_cfg_hash)[:12]})"
           )
            return _emit(verdict, RC_CONFIG_HASH)

    # ── denominator ratchet + scope identity (21) — FAILS CLOSED (31 / 45) ──
    scope_path = Path(args.scope) if args.scope else out_path.with_suffix(out_path.suffix + ".scope.json")

    def _no_scope(why: str) -> int:
        verdict["verdict"] = "NO_SCOPE_EVIDENCE"
        verdict["scope_sidecar"] = str(scope_path)
        verdict["message"] = (
            f"the denominator ratchet for {tool!r} cannot be judged: {why}. Refusing "
            "(a missing or unverifiable denominator is not a pass) — re-run the tool via "
            "scripts/quality/run_tool.py so a provenanced scope sidecar is written."
       )
        return _emit(verdict, RC_NO_SCOPE)

    # The BASELINE side is fail-closed too (QA Iter5 MEDIUM). Iter4 closed the
    # "sidecar deleted" hole and left the mirror image open: a baseline whose
    # `scope` block lacked files/watermark_files/file_list required no sidecar at
    # all, so the whole denominator ratchet switched itself off with a PASS —
    # inconsistent with the fail-closed treatment of a missing contract (33) and a
    # missing sidecar (31). A baseline is always machine-written and always carries
    # a scope, so an absent one is a broken baseline, not an exemption.
    if not (
        isinstance(base_scope.get("files"), int)
        or isinstance(base_scope.get("watermark_files"), int)
        or base_scope.get("file_list")
   ):
        return _no_scope(
            f"the baseline entry for {tool!r} records NO measured scope (no files / "
            "watermark_files / file_list) — every machine-written baseline has one, so "
            "this baseline is malformed; re-measure it"
       )
    # …and a scope with no `file_list` would make the IDENTITY half vacuous while
    # the verdict still reported it as performed. Require the evidence the check
    # needs instead of narrating a check that did not run.
    if not (isinstance(base_scope.get("file_list"), list) and base_scope["file_list"]):
        return _no_scope(
            f"the baseline scope for {tool!r} records no `file_list` — the SCOPE IDENTITY "
            "half of the denominator ratchet (which is what catches padding) cannot run "
            "against it; re-measure the baseline"
       )

    # The sidecar must be a PROVENANCED measurement OF THIS OUTPUT — the SAME
    # rc.verify_measurement() the write path calls. QA Iter5 HIGH: Iter4 verified
    # the stamp in rebaseline.py only, so the comparator (which is the gate the dev
    # loop actually faces every iteration) contained zero `provenance` references:
    # overwriting the gitignored output while leaving its sidecar untouched turned
    # a 20 FAIL into a 0 PASS with a tighten-proposal.
    # An absent / self-inconsistent sidecar stays NO_SCOPE_EVIDENCE (31); a sidecar
    # that is fine but not BOUND to this output is the distinct 45.
    prov_ok, prov_why, prov_kind, scope_data = rc.verify_measurement(out_path, scope_path)
    if not prov_ok:
        if prov_kind == "evidence":
            return _no_scope(prov_why)
        verdict["verdict"] = "NOT_A_MEASUREMENT"
        verdict["scope_sidecar"] = str(scope_path)
        verdict["message"] = (
            f"{prov_why}. Refusing — the comparator judges a MEASUREMENT, and both the "
            "tool output and its sidecar live in gitignored scratch, so an unbound pair "
            "leaves nothing in git for the integrity dimension or kaizen to read."
       )
        return _emit(verdict, RC_NO_PROVENANCE)

    raw_files = [str(x) for x in scope_data.get("files", [])]
    # The claimed files must EXIST (QA Iter5 MEDIUM): the sidecar's self-hash only
    # proves it is internally consistent, so 5 real files plus 1000 fabricated pads
    # hashed fine and inflated the denominator past every ratchet.
    ghosts = rc.missing_scope_files(project_root, raw_files)
    if ghosts:
        return _no_scope(
            f"the scope sidecar lists file(s) that do not exist under {project_root}: "
            f"{ghosts} — a fabricated file list is not a denominator"
       )
    # Count ONLY what this tool measures (B2) — a sidecar from an older runner
    # (or a hand-made one) cannot inflate the denominator with unmeasured files.
    cur_files = rc.measured_files(raw_files, entry.get("measures_extensions"))
    ok, note, offending = _classify_scope(base_scope, cur_files, project_root, tolerance)
    verdict["scope_note"] = note
    verdict["scope_measured_files"] = len(cur_files)
    if not ok:
        verdict["verdict"] = "DENOMINATOR_SHRINK"
        verdict["files_left_scope"] = offending
        verdict["message"] = (
            f"scope shrank beyond tolerance ({note}) — files that left scope: "
            f"{offending}. Route to `harness doctor --rebaseline {metric_id}`."
       )
        return _emit(verdict, RC_DENOM_SHRINK)

    # ── metric comparison (20 / PASS / tighten-proposal) ──
    if direction == "lower-is-better":
        worse = current > baseline_value
        better = current < baseline_value
    else:  # higher-is-better
        worse = current < baseline_value
        better = current > baseline_value

    if worse:
        verdict["verdict"] = "FAIL"
        verdict["message"] = (
            f"{metric_id} regressed: {current} vs baseline {baseline_value} "
            f"({direction})"
            + (" [never_regress metric]" if never_regress else "")
       )
        return _emit(verdict, RC_METRIC_WORSE)

    verdict["valid"] = True
    verdict["verdict"] = "PASS"
    if better:
        verdict["tighten_proposal"] = (
            f"PROPOSAL: {metric_id} improved to {current} (baseline {baseline_value}). "
            "Tighten the baseline via `harness doctor --rebaseline` (human-approved; "
            "the comparator never auto-writes)."
       )
        verdict["message"] = f"{metric_id} better than baseline — tighten-proposal emitted"
    else:
        verdict["message"] = f"{metric_id} holds the line ({current} == baseline {baseline_value})"
    return _emit(verdict, RC_OK)


if __name__ == "__main__":
    raise SystemExit(main())
