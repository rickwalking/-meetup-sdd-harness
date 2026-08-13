#!/usr/bin/env python3
"""rebaseline.py — the ONE human-gated ratchet escape hatch (grill #10,
skeptical S4/S9). Backs `harness doctor --rebaseline <metric>`.

CONTAINMENT — honest, TTY-only (QA Iter3). Rebaseline requires a REAL interactive
terminal (stdin AND stdout are a TTY); a headless invocation REFUSES (exit 40),
full stop. Headless rebaseline is UNSUPPORTED BY DESIGN. There is NO approval
file, token, or any other non-TTY path.

Containment is BEST-EFFORT within the trusted-repository threat model, and we say
so plainly: the dev loop runs with the user's full filesystem permissions, so no
on-disk "approval location" is beyond its reach and no such mechanism can gate it
(an earlier nonce-file design was removed for exactly this reason). A process that
fakes a TTY, or edits `_bmad/quality-baseline.json` directly, is OUTSIDE the
model. The real detection net is the COMMITTED AUDIT TRAIL — baseline diffs and
the append-only `_bmad/rebaseline-log.md` in git history — plus the QA integrity
dimension (which flags loosening) and kaizen reading the log (repeated
down-waivers surface as a failure class). The TTY gate stops the ACCIDENTAL
headless self-approval; the audit trail catches the deliberate one.

Design decision (DAR): "re-measure" here = the caller (doctor) runs the tool via
run_tool.py, then hands rebaseline.py the FRESH output (+ --tool-version).
rebaseline.py re-extracts the metric, re-hashes the config, recomputes the
file-list hash + watermark, and writes both artifacts — deterministic + testable.

MEASURED, NEVER HAND-AUTHORED — and here is EXACTLY what that is worth (QA Iter4
M4 / Iter5 overclaim correction, AC-4). The `--output` must be accompanied by a
scope sidecar carrying a provenance stamp whose `output_sha256` matches the output
file byte-for-byte, whose mandatory `file_list_hash` matches its own file list, and
whose listed files exist. The SAME check now runs on the READ path too
(`ratchet_check.py`, same exit 45) — Iter4 verified it only here, which is why the
comparator accepted an overwritten output beside an untouched sidecar.

What that PROVES: the output is BOUND to its sidecar, so an output edited or
swapped after the measurement is refused, and the denominator recorded next to it
is the one that was actually measured. What it does NOT prove: that a human did
not write both halves. A hand-authored output PLUS a hand-authored sidecar
carrying `produced_by: run_tool.py` and a matching sha256 is accepted — the stamp
is a binding, not a signature, and nothing in a trusted-repository model can make
it one (the same reason the approval-nonce design was removed). The durable check
on WHERE a baseline came from is the committed audit trail, not this stamp.

It WRITES shared state, so it takes `_bmad/.harness.lock`; a second concurrent
writer refuses naming the holder.

Waiver-class rules (S4/S9, hardened per QA):
  * A rebaseline making a metric WORSE ⇒ waiver: reason MUST name a story/issue id
    (--story-ref), else refused; logged `direction: down (waived)`.
  * A rebaseline whose DENOMINATOR shrank beyond tolerance ⇒ ALSO waiver-class
    regardless of metric direction: requires --story-ref, counts toward decay,
    logged `direction: down (scope)`. BOTH halves are judged here, exactly as the
    comparator judges them (QA Iter5 — this path used to judge only the count):
      - COUNT: cumulative vs the committed per-tool WATERMARK (largest-ever file
        count), so stepwise sub-tolerance erosion is caught;
      - IDENTITY: membership loss from the baseline's file_list, rename-resolved,
        so a SUBSTITUTION (delete ten real modules, add ten pads, count holds)
        cannot be classified `hold` and written in as the new baseline.
    The confirmation prompt shows both. The watermark ratchets UP automatically; it
    is only LOWERED as part of a (sanctioned) scope waiver.
  * `never_regress` metrics whose METRIC regressed additionally require a
    non-empty, git-TRACKED validate/skeptical --artifact.
  * DECAY: 2 down-waivers on the same metric within the window ⇒ the THIRD attempt
    is refused; the comparator ALSO hard-fails while decayed (ratchet_check 26).
    BOTH SIDES of the decay record are authenticated against git (QA Iter5): the
    waiver count is the UNION of the COMMITTED log and the working-tree log, so
    truncating or rewriting the file removes nothing, and clearing requires a
    kaizen-review entry present AS COMMITTED at HEAD (Iter4 H3) — an uncommitted
    markdown append neither adds nor removes anything the ratchet believes.
  * Self-approval is permitted (single-dev prototype scope — recorded decision).

Exit-code classes (distinct, documented):
  0   OK — baseline + rebaseline-log written (and committed unless --no-commit).
  2   usage / IO (unknown tool/metric, unreadable catalog or output).
  25  git conflict markers in baseline/log — refuse (merge divergence manual).
  28  SCHEMA REFUSAL — the live catalog entry does not validate at its PROVENANCE
      trust. Same check and same exit number as run_tool.py: Iter4 validated
      entries before EXECUTING them and not before writing a baseline FROM them
      (QA Iter5).
  30  BAD CONFIG — a quality_gates knob out of range (refuse, never clamp).
  40  NON-TTY / TTY-mismatch containment refusal — no real terminal.
  41  down/scope waiver with no --story-ref — refused.
  42  never_regress metric down-waiver with no non-empty git-tracked artifact — refused.
  43  ratchet DECAYED — third down-waiver within the window refused here.
  44  lock held by another writer — refused (named).
  45  the --output is NOT a provenanced measurement (no run_tool.py sidecar, or the
      sidecar does not describe this exact output) — refused (AC-4).
  46  NOT CONFIRMED at a real terminal — the operator typed the wrong metric id, or
      the prompt hit EOF. Distinct from 40: a terminal WAS present.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import ratchet_common as rc  # noqa: E402
from harness_lock import HarnessLock, LockHeld  # noqa: E402

RC_OK = 0
RC_USAGE = 2
RC_CONFLICT = 25
RC_SCHEMA_REFUSAL = 28
RC_BAD_CONFIG = 30
RC_NON_TTY = 40
RC_DOWN_NO_STORY = 41
RC_NEVER_REGRESS_NO_ARTIFACT = 42
RC_DECAYED = 43
RC_LOCK_HELD = 44
RC_NO_PROVENANCE = 45
# 40 is the HEADLESS-CONTAINMENT refusal. A wrong answer typed at a REAL
# terminal is an operator typo, not a containment event; collapsing both into
# 40 makes the documented "distinct, documented" contract undiagnosable for
# automation, which reads 40 as "no TTY here".
RC_NOT_CONFIRMED = 46


def _err(msg: str) -> None:
    sys.stderr.write(f"rebaseline.py: {msg}\n")


def _git_author(root: Path) -> str:
    try:
        name = subprocess.run(["git", "-C", str(root), "config", "user.name"],
                              capture_output=True, text=True, check=False).stdout.strip()
        email = subprocess.run(["git", "-C", str(root), "config", "user.email"],
                               capture_output=True, text=True, check=False).stdout.strip()
        if name or email:
            return f"{name} <{email}>".strip()
    except OSError:
        pass
    return os.environ.get("USER", "unknown")


def _confirm(metric_id: str, delta: str):
    """TTY-ONLY confirmation (QA Iter3). Requires stdin AND stdout to be a real
    terminal; anything else (headless, redirected, or a faked single side) refuses
    with exit 40. A terminal that answers WRONG refuses with 46 instead — the
    containment refusal and an operator typo are different events.
    Returns (ok, refusal_message_or_None, exit_code)."""
    sys.stderr.write(delta + "\n")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False, (
            "headless rebaseline is UNSUPPORTED BY DESIGN — a real interactive "
            "terminal (stdin AND stdout a TTY) is required. Containment is "
            "best-effort within the trusted-repo threat model; the durable "
            "safeguard is the committed baseline diff + rebaseline-log audit "
            "trail, not this prompt. Run `harness doctor --rebaseline` in a "
            "terminal."
       ), RC_NON_TTY
    try:
        typed = input(f"Type the metric id '{metric_id}' to confirm the rebaseline: ").strip()
    except EOFError:
        return False, "confirmation aborted (EOF)", RC_NOT_CONFIRMED
    if typed != metric_id:
        return False, "metric id mismatch — not confirmed", RC_NOT_CONFIRMED
    return True, None, RC_OK


def _artifact_ok(project_root: Path, artifact: str | None):
    """The never_regress artifact must be a NON-EMPTY, git-TRACKED regular file
    (QA F3) — existence alone (empty/untracked scratch) is not evidence."""
    if not artifact:
        return False, "no --artifact provided"
    p = (project_root / artifact) if not os.path.isabs(artifact) else Path(artifact)
    if not p.is_file():
        alt = Path(artifact)
        if alt.is_file():
            p = alt
        else:
            return False, f"artifact {artifact!r} is not a regular file"
    if p.stat().st_size == 0:
        return False, f"artifact {artifact!r} is empty — not evidence"
    try:
        rel = str(p.resolve().relative_to(project_root.resolve()))
    except ValueError:
        rel = artifact
    r = subprocess.run(["git", "-C", str(project_root), "ls-files", "--error-unmatch", rel],
                       capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return False, f"artifact {artifact!r} is not git-tracked (ls-files --error-unmatch failed)"
    return True, None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Human-gated ratchet rebaseline hatch (TTY-only).")
    ap.add_argument("--tool", required=True)
    ap.add_argument("--metric", required=True, help="metric id (must match the tool's `measures`)")
    ap.add_argument("--output", required=True, help="FRESH tool JSON output (re-measured)")
    ap.add_argument("--tool-version", required=True)
    ap.add_argument("--reason", required=True)
    ap.add_argument("--story-ref", default=None, help="story/issue id (required for down/scope waivers)")
    ap.add_argument("--artifact", default=None, help="validate/skeptical artifact (required for never_regress metric down-waivers)")
    ap.add_argument("--baseline", default="_bmad/quality-baseline.json")
    default_catalog = str(Path(__file__).resolve().parents[2] / "assets" / "quality-tool-catalog.yaml")
    ap.add_argument("--catalog", default=default_catalog)
    ap.add_argument("--extension", default=None,
                    help="project extension _bmad/quality-tools.yaml (same lookup run_tool.py uses)")
    ap.add_argument("--rebaseline-log", default="_bmad/rebaseline-log.md")
    ap.add_argument("--project-root", default=os.getcwd())
    ap.add_argument("--snapshot", default=None, help="project snapshot for quality_gates config (default: <root>/_bmad/harness.yaml)")
    ap.add_argument("--scope", default=None, help="scope sidecar JSON (default: <output>.scope.json)")
    ap.add_argument("--tolerance", type=float, default=None, help="denominator-shrink tolerance (overrides snapshot)")
    ap.add_argument("--decay-days", type=int, default=None, help="down-waiver decay window days (overrides snapshot)")
    ap.add_argument("--no-commit", dest="commit", action="store_false", default=True,
                    help="write the artifacts but do NOT git-commit them (the audit trail then lives only in the working tree)")
    args = ap.parse_args(argv)

    project_root = Path(args.project_root).resolve()
    tool, metric_id = args.tool, args.metric
    metric_key = f"{tool}:{metric_id}"

    # ── quality config (snapshot; CLI overrides) — refuse out-of-range (exit 30) ──
    snap_path = Path(args.snapshot) if args.snapshot else project_root / "_bmad" / "harness.yaml"
    qc = rc.load_quality_config(snap_path)
    tolerance = args.tolerance if args.tolerance is not None else qc["tolerance"]
    decay_days = args.decay_days if args.decay_days is not None else qc["decay_days"]
    try:
        rc.check_thresholds(tolerance, decay_days)
    except rc.ConfigError as exc:
        _err(str(exc))
        return RC_BAD_CONFIG

    # ── catalog entry (base catalog THEN project extension — one shared lookup) ──
    try:
        entry, entry_trust, entry_source = rc.find_entry(
            Path(args.catalog), Path(args.extension) if args.extension else None, tool
       )
    except Exception as exc:  # noqa: BLE001
        _err(f"catalog unreadable: {exc}")
        return RC_USAGE
    if entry is None or str(entry.get("measures")) != metric_id:
        _err(f"tool/metric {metric_key} not found in catalog/extension")
        return RC_USAGE
    # The entry must VALIDATE before a baseline is written FROM it (QA Iter5).
    # run_tool.py refused a malformed entry before EXECUTING it; this hatch happily
    # recorded a contract lock from one — including a `direction` that contradicts
    # its own `metric_kind`, which would then be the "reviewed" semantics every
    # later comparison is measured against.
    entry_errors = rc.validate_entry(entry, entry_trust)
    if entry_errors:
        _err(f"catalog entry for {tool!r} in {entry_source} does not pass schema validation "
             f"at {entry_trust} trust — refusing to write a baseline from an invalid entry: "
             + "; ".join(entry_errors))
        return RC_SCHEMA_REFUSAL
    direction = entry.get("direction")
    never_regress = bool(entry.get("never_regress"))

    # ── fresh measurement ──
    try:
        data = json.loads(Path(args.output).read_text())
        new_value = rc.extract_metric(data, str(entry.get("metric_extract")))
    except (OSError, json.JSONDecodeError) as exc:
        _err(f"tool output unreadable: {exc}")
        return RC_USAGE
    except rc.ExtractError as exc:
        _err(f"metric_extract did not resolve: {exc}")
        return RC_USAGE

    # ── PROVENANCE: the output must be a real run_tool.py measurement (AC-4) ──
    # ONE shared implementation (rc.verify_measurement), called identically by the
    # comparator. The old inline copy also made the sidecar self-hash OPTIONAL
    # (`sd.get("file_list_hash") or <recomputed>`), i.e. omitting the key skipped
    # the check — the same opt-in defect the comparator had (QA Iter5).
    scope_path = Path(args.scope) if args.scope else Path(args.output + ".scope.json")
    # Both kinds ("evidence" and "provenance") are the same refusal here: the write
    # path has nothing to fall back on — either it has a real measurement or it
    # must not write a baseline.
    prov_ok, prov_why, _prov_kind, sd = rc.verify_measurement(Path(args.output), scope_path)
    if not prov_ok:
        _err(f"{prov_why}. Refusing (AC-4: a baseline is created ONLY by a MEASUREMENT "
             "run — scripts/quality/run_tool.py writes the sidecar).")
        return RC_NO_PROVENANCE
    raw_files = [str(x) for x in sd.get("files", [])]
    ghosts = rc.missing_scope_files(project_root, raw_files)
    if ghosts:
        _err(f"measurement sidecar {scope_path} lists file(s) that do not exist under "
             f"{project_root}: {ghosts} — a fabricated file list is not a denominator. Refusing.")
        return RC_NO_PROVENANCE
    # Only files this tool MEASURES count toward the denominator (QA Iter4 B2).
    new_files = rc.measured_files(raw_files, entry.get("measures_extensions"))
    try:
        new_lines = int(sd.get("lines", 0) or 0)
    except (TypeError, ValueError):
        _err(f"measurement sidecar {scope_path} has a non-numeric `lines` value "
             f"({sd.get('lines')!r}) — not a denominator. Refusing.")
        return RC_NO_PROVENANCE
    git_commit = sd.get("git_commit")
    measured_at_stamp = str((sd.get("provenance") or {}).get("measured_at") or "unknown")

    # ── acquire the lock BEFORE reading shared state, not just before writing it
    #    (skeptical S6). `baseline`, `old_value`, `old_watermark`, `old_files` and
    #    `log_text` are read below and the whole baseline file is rewritten from the
    #    in-memory copy at the end; taking the lock after the read let a concurrent
    #    writer land in between, and this run would then silently overwrite it and
    #    classify direction/decay against state that is already stale.
    #    The comparator (ratchet_check.py) is read-only and takes no lock.
    lock = HarnessLock(project_root, purpose=f"rebaseline {metric_key}")
    try:
        lock.acquire()
    except LockHeld as exc:
        _err(str(exc))
        return RC_LOCK_HELD

    try:
        # ── existing baseline (old value + old scope + watermark) ──
        base_path = rc.project_path(project_root, args.baseline)
        baseline = {"schema_version": 1, "tools": {}}
        old_value = None
        old_files: list[str] = []
        old_scope: dict = {}
        old_watermark = 0
        if base_path.is_file():
            base_text = base_path.read_text()
            if rc.has_conflict_markers(base_text):
                _err(f"git conflict markers in {base_path} — resolve manually, refusing")
                return RC_CONFLICT
            try:
                baseline = json.loads(base_text)
            except json.JSONDecodeError as exc:
                _err(f"baseline JSON invalid: {exc}")
                return RC_USAGE
            tb = (baseline.get("tools") or {}).get(tool)
            if isinstance(tb, dict):
                # A hand-edited or half-merged baseline can carry a missing/null/string
                # metric_value; float() would then exit by traceback instead of the
                # documented exit 2. The write paths below already guard this dict.
                try:
                    old_value = float(tb.get("metric_value"))
                except (TypeError, ValueError):
                    _err(f"baseline entry for {tool!r} has a non-numeric metric_value "
                         f"({tb.get('metric_value')!r}) — resolve manually, refusing")
                    return RC_USAGE
                old_scope = tb.get("scope") or {}
                old_files = [str(x) for x in old_scope.get("file_list", [])]
                wm = old_scope.get("watermark_files")
                if isinstance(wm, int):
                    old_watermark = wm
                elif isinstance(old_scope.get("files"), int):
                    old_watermark = old_scope["files"]
                else:
                    old_watermark = len(old_files)

        log_path = rc.project_path(project_root, args.rebaseline_log)
        log_text = log_path.read_text() if log_path.is_file() else ""
        committed_log, _clog_ok = rc.committed_file_text(project_root, log_path)
        if rc.has_conflict_markers(log_text) or rc.has_conflict_markers(committed_log):
            _err(f"git conflict markers in {log_path} (working tree or HEAD) — resolve "
                 "manually, refusing")
            return RC_CONFLICT

        # ── classify metric direction ──
        if old_value is None:
            metric_change = "hold"  # initial measurement
        elif direction == "lower-is-better":
            metric_change = "down" if new_value > old_value else ("up" if new_value < old_value else "hold")
        else:  # higher-is-better
            metric_change = "down" if new_value < old_value else ("up" if new_value > old_value else "hold")
        metric_down = metric_change == "down"

        # ── denominator change: BOTH halves, exactly as the comparator judges them ──
        # COUNT: cumulative shrink vs the watermark (QA Iter3 #2, shared helper #12).
        # IDENTITY: membership loss from the baseline's file_list, rename-resolved
        # (QA Iter5 — ANOTHER instance of the blocker's class, found here rather than
        # reported: the comparator has judged BOTH halves since Iter4 while this write
        # path judged only the COUNT, so a SUBSTITUTION (delete ten real modules, add
        # ten pads, count holds) was classified `hold`, needed no --story-ref, accrued
        # no decay — and then wrote the padded set in as the new baseline file_list,
        # laundering through the sanctioned hatch exactly what exit 21 refuses.
        scope_shrink = False
        deleted_from_wm = 0
        identity_lost: list[str] = []
        if old_value is not None:
            scope_shrink, deleted_from_wm, _allowed = rc.scope_shrink_beyond_tolerance(
                old_watermark, len(new_files), tolerance
           )
            renames, _git_ok = rc.git_renames(project_root, old_scope.get("git_commit"))
            identity_beyond, identity_lost, _id_allowed = rc.scope_identity_loss(
                old_files, set(new_files), renames, tolerance
           )
            scope_shrink = scope_shrink or identity_beyond

        if metric_down:
            change = "down (waived)"
        elif scope_shrink:
            change = "down (scope)"
        elif metric_change == "up":
            change = "up"
        else:
            change = "hold"
        is_down = change.startswith("down")

        # ── waiver-class guards (S4/S9) — BEFORE the TTY prompt ──
        if is_down:
            if not (args.story_ref and args.story_ref.strip()):
                _err(f"waiver on {metric_key} ({change}) requires --story-ref (a story/issue "
                     "id naming the accepted regression/scope shrink) — refusing")
                return RC_DOWN_NO_STORY
            if never_regress and metric_down:
                ok, why = _artifact_ok(project_root, args.artifact)
                if not ok:
                    _err(f"never_regress metric {metric_key} down-waiver requires a non-empty "
                         f"git-tracked --artifact ({why}) — refusing")
                    return RC_NEVER_REGRESS_NO_ARTIFACT
            # BOTH SIDES authenticated (QA Iter5): accrual = UNION of the committed
            # and working-tree logs (truncating the file removes nothing), clearing
            # = committed kaizen-review only (Iter4 H3). Identical to the read path.
            count, _decayed, reviews, _git_ok = rc.decay_state_authenticated(
                project_root, log_path, log_text, metric_key, decay_days
           )
            if count >= 2:
                _err(f"ratchet decayed — {count} down-waivers on {metric_key} within the "
                     f"rolling {decay_days} days (counted from the UNION of the committed "
                     f"and working-tree log, so editing the file removes nothing); third "
                     f"attempt refused. A kaizen pass must review the metric and COMMIT the "
                     f"review — only a kaizen-review entry in `git show HEAD:{log_path}` "
                     f"clears this ({len(reviews)} found).")
                return RC_DECAYED

        # ── confirmation (TTY-only; headless refuses 40) ──
        delta = (
            f"REBASELINE {metric_key}: {old_value} -> {new_value}  (direction: {change})\n"
            f"  scope: {len(new_files)} files vs watermark {old_watermark} "
            f"(cumulative {deleted_from_wm} fewer than largest-ever; "
            f"{len(identity_lost)} baseline file(s) left scope, rename-resolved)\n"
            f"  reason: {args.reason}\n"
            f"  story-ref: {args.story_ref or '(none)'}\n"
            f"  never_regress: {never_regress}  artifact: {args.artifact or '(none)'}"
       )
        ok, why, rc_confirm = _confirm(metric_id, delta)
        if not ok:
            _err(why or "not confirmed — refusing")
            return rc_confirm

        # ── re-hash config + recompute scope hash + watermark + WRITE baseline ──
        config_owner = entry.get("config_owner")
        config_hash = None
        old_cfg_hash = None
        if config_owner:
            cfg = project_root / str(config_owner)
            if cfg.is_file():
                config_hash = rc.sha256_file(cfg)
            tb_old = (baseline.get("tools") or {}).get(tool) or {}
            old_cfg_hash = (tb_old.get("scope") or {}).get("config_hash")

        # Watermark ratchets UP automatically; a SANCTIONED scope shrink (this
        # rebaseline shrank beyond tolerance and was waived) LOWERS it to the new
        # count so the next erosion is measured from here.
        if scope_shrink:
            new_watermark = len(new_files)
        else:
            new_watermark = max(old_watermark, len(new_files))

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
        old_version = ((baseline.get("tools") or {}).get(tool, {}).get("scope") or {}).get("tool_version")
        # Catalog CONTRACT lock (QA Iter4 H2): re-record the semantic fields the
        # comparator refuses on (exit 33). A `direction:` flip in a catalog that
        # lives outside this project's git history is therefore only ever adopted
        # through THIS human-gated, logged path.
        old_contract = ((baseline.get("tools") or {}).get(tool) or {}).get("contract")
        new_contract = rc.catalog_contract(entry)
        contract_delta = rc.contract_diff(old_contract, new_contract) if isinstance(old_contract, dict) else []
        baseline.setdefault("tools", {})[tool] = {
            "metric_value": new_value,
            "contract": new_contract,
            "scope": {
                "files": len(new_files),
                "lines": new_lines,
                "file_list": new_files,
                "file_list_hash": rc.file_list_hash(new_files),
                "watermark_files": new_watermark,
                "config_hash": config_hash,
                "tool_version": args.tool_version,
                "git_commit": git_commit,
            },
            "measured_at": now_iso,
        }
        base_path.parent.mkdir(parents=True, exist_ok=True)
        base_path.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")

        # ── append rebaseline-log entry (append-only, committed) ──
        entered = sorted(set(new_files) - set(old_files))
        left = sorted(set(old_files) - set(new_files))
        approver = _git_author(project_root)
        lines = [
            f"## {now_iso} — {metric_key} — direction: {change}",
            f"- tool: {tool}",
            f"- metric: {metric_id}",
            f"- old: {old_value}",
            f"- new: {new_value}",
            f"- file_scope_delta: +{len(entered)}/-{len(left)} files; watermark {old_watermark} -> {new_watermark} (cumulative {deleted_from_wm} fewer); identity: {len(identity_lost)} baseline file(s) left scope",
            f"- config_hash_delta: {str(old_cfg_hash)[:12] if old_cfg_hash else 'none'} -> {str(config_hash)[:12] if config_hash else 'none'}",
            f"- tool_version_delta: {old_version or 'none'} -> {args.tool_version}",
            f"- catalog_contract_delta: {'; '.join(contract_delta) if contract_delta else 'unchanged'}",
            f"- measured_at: {measured_at_stamp}",
            f"- reason: {args.reason}",
            f"- story_ref: {args.story_ref or 'n/a'}",
            f"- never_regress_artifact: {args.artifact or 'n/a'}",
            f"- approver: {approver}",
            "",
        ]
        header = ""
        if not log_path.is_file():
            header = ("# Rebaseline Log (append-only, committed)\n\n"
                      "Every ratchet rebaseline is a committed, reviewable event "
                      ". This log + the baseline diff are the DURABLE "
                      "containment: kaizen reads the log; repeated down-waivers "
                      "surface as a failure class (signal-sources §8).\n\n")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(header + "\n".join(lines) + "\n")

        # ── COMMIT the two artifacts (AC-5 "commits", QA Iter4 M3) ──
        # The containment argument rests on the COMMITTED audit trail (and after
        # H3 the decay-clearing event must be committed to count), so a rebaseline
        # that leaves its evidence uncommitted leaves QA/kaizen nothing to read.
        # Explicit paths only — this never sweeps unrelated working-tree changes.
        committed, commit_note = _commit_artifacts(
            project_root, base_path, log_path, metric_key, old_value, new_value, change
       ) if args.commit else (False, "--no-commit requested")

        print(json.dumps({
            "ok": True, "tool": tool, "metric": metric_id, "direction": change,
            "old": old_value, "new": new_value, "approver": approver,
            "scope_shrink": scope_shrink, "metric_down": metric_down,
            "scope_identity_lost": identity_lost[:20],
            "watermark_files": new_watermark, "cumulative_shrink": deleted_from_wm,
            "tolerance": tolerance, "decay_days": decay_days,
            "contract_delta": contract_delta,
            "committed": committed, "commit_note": commit_note,
            "baseline": str(base_path), "log": str(log_path),
            "backend": rc.backend_name(),
        }, indent=2, sort_keys=True))
        return RC_OK
    finally:
        lock.release()


def _commit_artifacts(root: Path, base_path: Path, log_path: Path, metric_key: str,
                      old_value, new_value, change: str):
    """git add + commit the baseline and the log. Returns (committed, note). A
    failure is REPORTED, never fatal: the artifacts are already written and the
    human is at a terminal — but the JSON says `committed: false` so nobody can
    claim an audit trail that is not in git history."""
    paths = [p for p in (base_path, log_path) if p.is_file()]
    if not paths:
        return False, "nothing to commit"
    rels = []
    for p in paths:
        try:
            rels.append(str(p.resolve().relative_to(root.resolve())))
        except ValueError:
            return False, f"{p} is outside the project root — not committing"
    try:
        add = subprocess.run(["git", "-C", str(root), "add", "--"] + rels,
                             capture_output=True, text=True, check=False)
        if add.returncode != 0:
            return False, f"git add failed: {add.stderr.strip()[:200]}"
        msg = (f"chore(ratchet): rebaseline {metric_key} {old_value} -> {new_value} "
               f"({change})")
        com = subprocess.run(["git", "-C", str(root), "commit", "-m", msg, "--"] + rels,
                             capture_output=True, text=True, check=False)
        if com.returncode != 0:
            return False, f"git commit failed: {(com.stderr or com.stdout).strip()[:200]}"
    except OSError as exc:
        return False, f"git unavailable: {exc}"
    return True, "baseline + rebaseline-log committed"


if __name__ == "__main__":
    raise SystemExit(main())
