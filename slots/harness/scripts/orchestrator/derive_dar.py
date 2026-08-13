#!/usr/bin/env python3
"""derive_dar.py — one-way DAR-summary derivation from a validated run record (Q1).

Authority model (grill #5, skeptical S2/S7): the validated orchestrator run record
is the SOLE execution input; the committed Dev Agent Record summary is the durable
AUDIT trail and is **DERIVED one-way from the run record by the loop, never
hand-authored**. This script IS that derivation (and its inverse check), so the
authority split is enforced by code, not prose alone.

Modes:
  derive (default)   Validate the record, then print the canonical one-line DAR
                     summary to stdout (skipped gate ids, lane selections,
                     strictness, reviewer CLI + model). Deterministic + stable
                     (sorted parts) so two derivations of the same record are
                     byte-identical.
  --verify           Compare a COMMITTED DAR line (via --dar / --dar-file) against
                     the line derived from the record. On DISAGREEMENT (tampering
                     or drift) exit non-zero and print BOTH lines named — the loop
                     then REFUSES to resume and escalates.

The record is validated FIRST (via validate_run): a DAR is only ever derived from a
VALID record. An invalid record refuses here too (exit 3), so a tampered record can
never launder a hand-edited DAR through this path.

Exit codes: 0 ok (derived / verify matched); 2 usage/IO; 3 record invalid;
8 verify DISAGREEMENT. JSON is NOT emitted (the derived line is the product); with
--json the full verdict object is printed instead.

Stdlib + yamlite only (FORCE_YAMLITE knob honored via validate_run).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent / "lib"))

# Reuse the validator's loaders + schema (single source of truth for the record
# shape + the yaml backend selection / FORCE_YAMLITE knob).
import validate_run as vr  # type: ignore

RC_OK = 0
RC_USAGE = 2
RC_INVALID = 3
RC_DISAGREE = 8


def _waiver_digest(entry: dict) -> str:
    """`#<sha256[:12]>` of a skipped gate's waiver text, or "" when there is none.

    `validate_run.py` requires a waiver for a `required: true` gate and says its
    text "must land in the committed Dev Agent Record" — but the record itself is
    gitignored scratch, and the DAR summary carried only ids/lanes/strictness/
    reviewer. A run could therefore validate and reach DONE with the waiver text
    living nowhere durable. The digest makes the committed line bind the exact
    waiver: edit the scratch text afterwards and `--verify` disagrees (exit 8).
    """
    waiver = entry.get("waiver")
    if not (isinstance(waiver, str) and waiver.strip()):
        return ""
    return "#" + hashlib.sha256(waiver.strip().encode("utf-8")).hexdigest()[:12]


def derive_summary(record: dict) -> str:
    """Canonical, deterministic one-line DAR summary derived from the record.
    Sorted parts ⇒ byte-stable across derivations of the same record."""
    run_id = str(record.get("run_id", ""))
    strictness = str(record.get("strictness", ""))

    gs = record.get("gates_skipped") or []
    gate_parts = sorted(
        f"{e.get('id')}@{e.get('lane', '?')}{_waiver_digest(e)}"
        for e in gs
        if isinstance(e, dict) and e.get("id") is not None
   )

    lanes = record.get("lanes_selected") or {}
    lane_parts = []
    if isinstance(lanes, dict):
        for tool in sorted(lanes):
            vals = lanes[tool] or []
            lane_parts.append(f"{tool}:{'|'.join(str(v) for v in vals)}")

    rev = record.get("reviewer") or {}
    cli = str(rev.get("cli", "none")) if isinstance(rev, dict) else "none"
    model = rev.get("model") if isinstance(rev, dict) else None
    model_s = "null" if model is None else str(model)

    return (
        f"orchestrator-run {run_id}: strictness={strictness}; "
        f"gates_skipped=[{','.join(gate_parts)}]; "
        f"lanes_selected=[{','.join(lane_parts)}]; "
        f"reviewer={cli}/{model_s}"
   )


def _validate_record(rec_path: Path, project_root: Path, snap_path: Path):
    """Return (record, refusals). Mirrors validate_run.main's loading so the DAR
    is only ever derived from a VALID record."""
    record = vr.yaml.safe_load(rec_path.read_text())
    snapshot = vr.yaml.safe_load(snap_path.read_text()) or {}
    all_ids, required, snap_errors = vr.index_gates(snapshot if isinstance(snapshot, dict) else {})
    scope_ids = []
    if isinstance(record, dict):
        scope = record.get("scope")
        if isinstance(scope, dict) and isinstance(scope.get("story_ids"), list):
            scope_ids = [str(s) for s in scope["story_ids"]]
    deps_by_id, status_by_id, unreadable = vr.load_scope_context(project_root, scope_ids)
    refusals = vr.validate(
        record if isinstance(record, dict) else {},
        all_ids, required, deps_by_id, status_by_id, unreadable, snap_errors,
   )
    return (record if isinstance(record, dict) else {}), refusals


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Derive (or verify) the DAR summary line from a validated run record."
   )
    ap.add_argument("run_record", help="path to orchestrator-run-<ts>.yaml")
    ap.add_argument("--project-root", default=os.getcwd())
    ap.add_argument("--snapshot", default=None,
                    help="composed snapshot (default: <project-root>/_bmad/harness.yaml)")
    ap.add_argument("--verify", action="store_true",
                    help="compare a committed DAR line against the derived one")
    ap.add_argument("--dar", default=None, help="committed DAR summary line (with --verify)")
    ap.add_argument("--dar-file", default=None,
                    help="file whose (first non-empty) line is the committed DAR summary")
    ap.add_argument("--json", action="store_true", help="emit the full verdict object")
    args = ap.parse_args(argv)

    project_root = Path(args.project_root).resolve()
    rec_path = Path(args.run_record)
    if not rec_path.is_file():
        print(f"derive_dar.py: run record not found: {rec_path}", file=sys.stderr)
        return RC_USAGE
    snap_path = Path(args.snapshot) if args.snapshot else project_root / "_bmad" / "harness.yaml"
    if not snap_path.is_file():
        print(f"derive_dar.py: snapshot not found: {snap_path}", file=sys.stderr)
        return RC_USAGE

    try:
        record, refusals = _validate_record(rec_path, project_root, snap_path)
    except Exception as exc:  # noqa: BLE001
        print(f"derive_dar.py: could not read/validate record: {exc}", file=sys.stderr)
        return RC_USAGE

    if refusals:
        # A DAR is only ever derived from a VALID record (S7). Refuse loudly.
        print(
            "derive_dar.py: run record is INVALID — refusing to derive a DAR "
            f"summary from it ({[r['class'] for r in refusals]})",
            file=sys.stderr,
       )
        if args.json:
            print(json.dumps({"ok": False, "exit_code": RC_INVALID, "refusals": refusals}, indent=2))
        return RC_INVALID

    derived = derive_summary(record)

    if not args.verify:
        if args.json:
            print(json.dumps({"ok": True, "exit_code": RC_OK, "dar_summary": derived}, indent=2))
        else:
            print(derived)
        return RC_OK

    # --verify: read the committed DAR line.
    committed = None
    if args.dar is not None:
        committed = args.dar
    elif args.dar_file is not None:
        p = Path(args.dar_file)
        if not p.is_file():
            print(f"derive_dar.py: --dar-file not found: {p}", file=sys.stderr)
            return RC_USAGE
        for line in p.read_text().splitlines():
            if line.strip():
                committed = line
                break
    if committed is None:
        print("derive_dar.py: --verify needs --dar or --dar-file", file=sys.stderr)
        return RC_USAGE

    if committed.strip() == derived.strip():
        if args.json:
            print(json.dumps({"ok": True, "exit_code": RC_OK, "dar_summary": derived}, indent=2))
        return RC_OK

    # DISAGREEMENT — name BOTH artifacts; the loop refuses to resume + escalates.
    msg = (
        "derive_dar.py: DISAGREEMENT between the run record and the committed DAR "
        "summary (tampering or drift) — the loop must REFUSE to resume and escalate.\n"
        f"  derived-from-record: {derived}\n"
        f"  committed-DAR:       {committed.strip()}"
   )
    print(msg, file=sys.stderr)
    if args.json:
        print(json.dumps(
            {"ok": False, "exit_code": RC_DISAGREE,
             "derived": derived, "committed": committed.strip()}, indent=2))
    return RC_DISAGREE


if __name__ == "__main__":
    raise SystemExit(main())
