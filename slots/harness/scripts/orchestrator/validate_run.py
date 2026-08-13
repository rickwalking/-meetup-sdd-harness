#!/usr/bin/env python3
"""validate_run.py — deterministic validator for the orchestrator run record (Q1).

The interactive pre-flight wizard (.opencode/skills/orchestrator/SKILL.md) does NOT
execute from conversation state. Its ONLY output is a typed run record at
`_bmad-output/harness/orchestrator-run-<ts>.yaml`; THIS validator is the gate the
record must pass before the loop executes FROM it (and from nothing else). It is
also the gate `--replay <run-record>` re-enters (skeptical S7: the record is the
authority, not the prose).

Refusal rules (each a DISTINCT non-zero exit + a machine-readable JSON verdict):
  - malformed / missing required fields         → RC_SCHEMA          (3)
  - a skipped gate id not present in the snapshot→ RC_UNKNOWN_GATE    (4)
  - a `required: true` gate skipped w/o waiver   → RC_REQUIRED_SKIP   (5)
  - dependency-violating scope (order/omission)  → RC_DEP_VIOLATION   (6)
  - a selected story's deps cannot be read       → RC_UNREADABLE_DEPS (7)
    (missing from sprint-status, no story file, or unparseable frontmatter)
Usage / IO problems (record or snapshot unreadable) → RC_USAGE (2).
A valid record exits 0. The JSON verdict is ALWAYS written to stdout so callers
never parse prose.

Run-record schema (validated here; documented in the orchestrator workflow):
  schema_version: 1                 # int, required
  run_id:        <str>              # required, non-empty
  created_at:    <str>              # required, non-empty (ISO-8601 timestamp)
  epic:          <str>              # required, non-empty
  scope:
    mode:      all | first_n | cherry_pick
    story_ids: [<id>, ...]          # ordered; the exact stories this run drives
  strictness:  lite | normal | strict
  gates_skipped:                    # optional; [] when nothing skipped
    - id:     <gate-id>             # must exist in snapshot gates.fast/full
      lane:   fast | full
      waiver: <str>                 # REQUIRED text iff the gate is required:true
  lanes_selected:                   # optional; {tool: [lane, ...]}
    <tool>: [fast, full]
  reviewer:
    cli:   <catalog-id> | none      # `none` ⇒ zero CLIs / declined (run proceeds)
    model: <model-id> | null

pyyaml is NOT guaranteed (install.sh contract is bash+git+python3+rsync). We
prefer it and fall back to the stdlib-only yamlite loader in scripts/lib. Set
FORCE_YAMLITE=1 to force the fallback (the fixtures exercise BOTH backends).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Reach the shared stdlib-only yamlite fallback (scripts/lib/yamlite.py) AND the
# sibling topo_sort helper (same dir) whose frontmatter parser we reuse.
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent / "lib"))

if os.environ.get("FORCE_YAMLITE"):
    import yamlite as yaml  # type: ignore

    _HAVE_PYYAML = False
else:
    try:
        import yaml  # type: ignore

        _HAVE_PYYAML = True
    except ImportError:  # pragma: no cover - exercised on clean (no-pyyaml) machines
        import yamlite as yaml  # type: ignore

        _HAVE_PYYAML = False

# Distinct exit codes — one per refusal CLASS (skeptical S7: every refusal path is
# machine-distinguishable, never a generic non-zero).
RC_OK = 0
RC_USAGE = 2            # record/snapshot missing or unparseable (environment fault)
RC_SCHEMA = 3          # malformed / missing / wrong-typed required fields
RC_UNKNOWN_GATE = 4    # gates_skipped names a gate absent from the snapshot
RC_REQUIRED_SKIP = 5   # a required:true gate skipped without waiver text
RC_DEP_VIOLATION = 6   # scope violates a depends-on edge (order or omission)
RC_UNREADABLE_DEPS = 7  # a selected story's deps cannot be read (fail loud, not permissive)

# Class → exit-code map, in REFUSAL PRIORITY order (a record with several problems
# reports the highest-priority class; the JSON verdict lists every refusal found).
# unreadable_deps ranks just under schema: if a selected story's deps cannot be
# read we CANNOT trust the dependency check, so we refuse loudly rather than let a
# permissive empty-deps default slip an unordered scope through (QA-Iter2 M2).
_CLASS_RC = [
    ("schema", RC_SCHEMA),
    ("unreadable_deps", RC_UNREADABLE_DEPS),
    ("unknown_gate", RC_UNKNOWN_GATE),
    ("required_skip_no_waiver", RC_REQUIRED_SKIP),
    ("dep_violation", RC_DEP_VIOLATION),
]

VALID_MODES = ("all", "first_n", "cherry_pick")
VALID_STRICTNESS = ("lite", "normal", "strict")
VALID_LANES = ("fast", "full")
# Statuses that count a DEPENDENCY as satisfied (mirrors topo_sort.DONE_STATES).
DONE_STATES = ("done", "review")


# ─── snapshot gate index ────────────────────────────────────────────────────
def index_gates(snapshot: dict) -> tuple[set[str], set[str], list[str]]:
    """Return (all_gate_ids, required_gate_ids, config_errors) from the composed
    snapshot.

    A gate entry is EITHER a string (command; not required) OR a mapping
    `{cmd: "...", required: true}` (the extended form documented in _base). Both
    shapes are accepted so marking a gate required never breaks the simple form.
    A mapping gate value MUST carry a non-empty string `cmd` — a `{required: true}`
    with no command is a gate that runs nothing and passes vacuously, so it is
    REJECTED (QA-Iter3 L3). A `required:` value that is NOT a real boolean (e.g.
    the quoted string `"true"`, which YAML loads as a str) is REJECTED too — fail
    loud beats silently coercing `"true"` to not-required (QA-Iter2 L3).
    """
    all_ids: set[str] = set()
    required: set[str] = set()
    errors: list[str] = []
    gates = snapshot.get("gates") or {}
    if not isinstance(gates, dict):
        return all_ids, required, errors
    for lane in VALID_LANES:
        lane_map = gates.get(lane) or {}
        if not isinstance(lane_map, dict):
            continue
        for gid, val in lane_map.items():
            all_ids.add(str(gid))
            if isinstance(val, dict):
                cmd = val.get("cmd")
                if not (isinstance(cmd, str) and cmd.strip()):
                    errors.append(
                        f"gate '{gid}' is a mapping but has no non-empty string "
                        "`cmd` — a required gate that runs nothing passes vacuously "
                        "(rejected)"
                   )
                if "required" in val:
                    rv = val.get("required")
                    if rv is True:
                        required.add(str(gid))
                    elif rv is False:
                        pass
                    else:
                        errors.append(
                            f"gate '{gid}' has a non-boolean `required:` value "
                            f"({rv!r}); it must be the boolean true or false, not a "
                            "quoted/other value (a quoted \"true\" is silently "
                            "not-required — rejected)"
                       )
    return all_ids, required, errors


# ─── dependency data (loud on unreadable scope — never silently permissive) ──
# NOTE: we deliberately DO NOT reuse topo_sort's `_parse_frontmatter`, which
# SWALLOWS a parse error and returns {} (deps default to []). For the run-record
# authority that permissive default is a footgun: a hand-edited --replay record
# naming a story whose frontmatter is corrupt would validate 0 with the dep check
# quietly skipped. Here a present-but-unparseable frontmatter block is LOUD
# (readable=False ⇒ RC_UNREADABLE_DEPS), and both yaml backends behave identically
# (a genuinely malformed block raises under pyyaml AND yamlite) (QA-Iter2 M2).
def _deps_from_frontmatter_local(fm: dict) -> list[str]:
    out: list[str] = []
    for key in ("depends-on", "blocked-by"):
        val = fm.get(key)
        if isinstance(val, list):
            out.extend(str(v) for v in val)
        elif isinstance(val, str) and val.strip():
            out.append(val.strip())
    return out


def _read_story_deps(story_file: Path) -> tuple[list[str], bool]:
    """Return (deps, readable). readable=False when a frontmatter block is present
    but cannot be parsed (unterminated fence, YAML error, or a non-mapping body).
    No frontmatter at all is a READABLE 'independent' story (deps []). Uses the
    ACTIVE yaml backend, so a malformed block fails loud on whichever backend is
    running — pyyaml and yamlite agree on genuinely-unparseable input."""
    text = story_file.read_text()
    if not text.startswith("---"):
        return [], True
    lines = text.splitlines()
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return [], False  # opened frontmatter fence never closed
    block = "\n".join(lines[1:end])
    try:
        data = yaml.safe_load(block)
    except Exception:
        return [], False  # unparseable YAML — refuse, do not default to []
    if data is None:
        return [], True
    if not isinstance(data, dict):
        return [], False  # frontmatter parsed to a non-mapping — malformed
    return _deps_from_frontmatter_local(data), True


def load_scope_context(
    project_root: Path, scope_ids: list[str]
) -> tuple[dict[str, list[str]], dict[str, str], list[str]]:
    """Read sprint-status + each SELECTED story's frontmatter. Returns
    (deps_by_id, status_by_id, unreadable_ids). A selected story that is missing
    from sprint-status, missing its story file, or carries unparseable
    frontmatter is UNREADABLE — a loud refusal, never a permissive empty-deps
    default."""
    status_by_id: dict[str, str] = {}
    sprint = project_root / "prd-docs" / "sprint-status.yaml"
    if sprint.exists():
        try:
            data = yaml.safe_load(sprint.read_text())
        except Exception:
            data = None
        stories = data.get("stories") if isinstance(data, dict) else None
        if isinstance(stories, dict):
            for sid, meta in stories.items():
                status = ""
                if isinstance(meta, dict):
                    status = str(meta.get("status", "")).strip()
                status_by_id[str(sid)] = status

    deps_by_id: dict[str, list[str]] = {}
    unreadable: list[str] = []
    stories_dir = project_root / "docs" / "stories"
    for sid in scope_ids:
        deps_by_id[sid] = []
        if sid not in status_by_id:
            unreadable.append(sid)  # selected but absent from sprint-status
            continue
        story_file = stories_dir / f"{sid}.md"
        if not story_file.exists():
            unreadable.append(sid)  # selected but has no story file
            continue
        deps, readable = _read_story_deps(story_file)
        deps_by_id[sid] = deps
        if not readable:
            unreadable.append(sid)  # frontmatter present but unparseable
    return deps_by_id, status_by_id, sorted(set(unreadable))


# ─── pure validation core (no I/O — unit-testable) ──────────────────────────
def validate(
    record: dict,
    all_gate_ids: set[str],
    required_gate_ids: set[str],
    deps_by_id: dict[str, list[str]],
    status_by_id: dict[str, str],
    unreadable_ids: list[str] | None = None,
    snapshot_errors: list[str] | None = None,
) -> list[dict]:
    """Pure validator. Returns a list of refusal dicts ({class, message}); an
    empty list means the record is valid."""
    refusals: list[dict] = []
    unreadable_ids = unreadable_ids or []

    def refuse(cls: str, msg: str) -> None:
        refusals.append({"class": cls, "message": msg})

    # Snapshot-level config faults (e.g. a non-boolean `required:` gate flag) are
    # schema refusals — fail loud rather than mis-judge which gates are required.
    for msg in snapshot_errors or []:
        refuse("schema", msg)

    if not isinstance(record, dict):
        refuse("schema", "run record is not a mapping")
        return refusals

    # ── required top-level fields ──
    for field in ("schema_version", "run_id", "created_at", "epic", "scope", "strictness"):
        if field not in record or record.get(field) in (None, ""):
            refuse("schema", f"missing required field: {field}")
    if not isinstance(record.get("schema_version"), int):
        refuse("schema", "schema_version must be an integer")
    # The documented schema types these as <str>; only schema_version and
    # strictness were type-checked, so `epic: 12345` or `run_id: [1,2]` validated
    # and then got str()-ed downstream into an id nothing matches.
    for field in ("run_id", "created_at", "epic"):
        value = record.get(field)
        if field in record and not isinstance(value, str):
            refuse("schema", f"{field} must be a string, got {type(value).__name__}")
    strictness = record.get("strictness")
    if strictness is not None and strictness not in VALID_STRICTNESS:
        refuse("schema", f"strictness must be one of {VALID_STRICTNESS}, got {strictness!r}")

    # ── scope block ──
    scope = record.get("scope")
    story_ids: list[str] = []
    if not isinstance(scope, dict):
        refuse("schema", "scope must be a mapping with `mode` and `story_ids`")
    else:
        mode = scope.get("mode")
        if mode not in VALID_MODES:
            refuse("schema", f"scope.mode must be one of {VALID_MODES}, got {mode!r}")
        raw_ids = scope.get("story_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            refuse("schema", "scope.story_ids must be a non-empty list")
        elif len({str(s) for s in raw_ids}) != len(raw_ids):
            # The dependency check builds `pos = {sid: i ...}`, which keeps only
            # the LAST index of a repeated id — so ["A","B","A"] hides a real
            # ordering violation against A's first occurrence.
            refuse("schema", "scope.story_ids must not contain duplicate ids")
        else:
            story_ids = [str(s) for s in raw_ids]

    # ── gates_skipped block ──
    gates_skipped = record.get("gates_skipped")
    if gates_skipped is not None:
        if not isinstance(gates_skipped, list):
            refuse("schema", "gates_skipped must be a list")
        else:
            for i, entry in enumerate(gates_skipped):
                if not isinstance(entry, dict) or "id" not in entry:
                    refuse("schema", f"gates_skipped[{i}] must be a mapping with an `id`")
                    continue
                gid = str(entry.get("id"))
                lane = entry.get("lane")
                if lane is not None and lane not in VALID_LANES:
                    refuse("schema", f"gates_skipped[{i}].lane must be one of {VALID_LANES}")
                if gid not in all_gate_ids:
                    refuse(
                        "unknown_gate",
                        f"gates_skipped[{i}] names gate '{gid}' which is not in the "
                        "snapshot gates.fast/gates.full",
                   )
                    continue
                if gid in required_gate_ids:
                    waiver = entry.get("waiver")
                    if not (isinstance(waiver, str) and waiver.strip()):
                        refuse(
                            "required_skip_no_waiver",
                            f"gate '{gid}' is required: true and cannot be skipped without "
                            "an explicit waiver (its text must land in the committed "
                            "story Dev Agent Record)",
                       )

    # ── lanes_selected block ──
    lanes_selected = record.get("lanes_selected")
    if lanes_selected is not None:
        if not isinstance(lanes_selected, dict):
            refuse("schema", "lanes_selected must be a mapping {tool: [lane, ...]}")
        else:
            for tool, lanes in lanes_selected.items():
                if not isinstance(lanes, list) or any(l not in VALID_LANES for l in lanes):
                    refuse(
                        "schema",
                        f"lanes_selected['{tool}'] must be a list of {VALID_LANES}",
                   )

    # ── reviewer block ──
    reviewer = record.get("reviewer")
    if reviewer is not None:
        if not isinstance(reviewer, dict) or "cli" not in reviewer:
            refuse("schema", "reviewer must be a mapping with a `cli` field (or `none`)")
        else:
            model = reviewer.get("model")
            if model is not None and not isinstance(model, str):
                refuse(
                    "schema",
                    f"reviewer.model must be a string or null, got {type(model).__name__}",
               )

    # ── dependency-violating scope (only if scope parsed cleanly) ──
    # For each selected story S and each of its declared deps D:
    #   * D also selected  ⇒ D must appear BEFORE S (no silent reorder), else the
    #     violated edge S→D is named.
    #   * D not selected    ⇒ D must already be satisfied (done/review), else S is
    #     scheduled ahead of an unmet dependency — the violated edge S→D is named.
    if story_ids:
        selected = set(story_ids)
        # A selected story whose deps could not be read ⇒ refuse loudly (we cannot
        # trust the edge check below with a permissive empty-deps default).
        selected_unreadable = [s for s in unreadable_ids if s in selected]
        if selected_unreadable:
            refuse(
                "unreadable_deps",
                "selected stories have unreadable dependencies (missing from "
                "sprint-status, missing story file, or unparseable frontmatter): "
                f"{selected_unreadable} — refusing rather than validating a scope "
                "whose depends-on edges cannot be verified",
           )
        pos = {sid: i for i, sid in enumerate(story_ids)}
        for s in story_ids:
            for d in deps_by_id.get(s, []):
                if d in selected:
                    if pos[d] > pos[s]:
                        refuse(
                            "dep_violation",
                            f"scope orders '{s}' before its dependency '{d}' "
                            f"(violated edge: {s} depends-on {d})",
                       )
                elif status_by_id.get(d) not in DONE_STATES:
                    refuse(
                        "dep_violation",
                        f"scope selects '{s}' but its dependency '{d}' is neither "
                        f"selected nor done/review (violated edge: {s} depends-on {d})",
                   )

    return refusals


def exit_code_for(refusals: list[dict]) -> int:
    if not refusals:
        return RC_OK
    classes = {r["class"] for r in refusals}
    for cls, rc in _CLASS_RC:
        if cls in classes:
            return rc
    return RC_SCHEMA  # defensive: unknown class ⇒ treat as schema


# ─── I/O + CLI ──────────────────────────────────────────────────────────────
def _emit(verdict: dict) -> None:
    print(json.dumps(verdict, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Validate an orchestrator run record (the wizard's typed output)."
   )
    ap.add_argument("run_record", help="path to orchestrator-run-<ts>.yaml")
    ap.add_argument(
        "--project-root",
        default=os.getcwd(),
        help="project root with prd-docs/ and docs/stories/ (default: cwd)",
   )
    ap.add_argument(
        "--snapshot",
        default=None,
        help="composed snapshot for gate ids/required flags "
        "(default: <project-root>/_bmad/harness.yaml)",
   )
    args = ap.parse_args(argv)

    project_root = Path(args.project_root).resolve()
    rec_path = Path(args.run_record)
    if not rec_path.is_file():
        _emit({"valid": False, "exit_code": RC_USAGE,
               "error": f"run record not found: {rec_path}"})
        return RC_USAGE
    try:
        record = yaml.safe_load(rec_path.read_text())
    except Exception as exc:  # noqa: BLE001 - fail loud, never mis-read the authority
        _emit({"valid": False, "exit_code": RC_USAGE,
               "error": f"run record unparseable: {exc}"})
        return RC_USAGE

    snap_path = Path(args.snapshot) if args.snapshot else project_root / "_bmad" / "harness.yaml"
    if not snap_path.is_file():
        _emit({"valid": False, "exit_code": RC_USAGE,
               "error": f"snapshot not found: {snap_path} "
                        "(needed for gate-id / required-flag checks)"})
        return RC_USAGE
    try:
        snapshot = yaml.safe_load(snap_path.read_text()) or {}
    except Exception as exc:  # noqa: BLE001
        _emit({"valid": False, "exit_code": RC_USAGE,
               "error": f"snapshot unparseable: {exc}"})
        return RC_USAGE

    all_gate_ids, required_gate_ids, snapshot_errors = index_gates(
        snapshot if isinstance(snapshot, dict) else {}
   )

    # Best-effort scope-id extraction (defensive: a malformed scope is caught as a
    # schema refusal by validate(); we only need the ids to read their deps).
    scope_ids: list[str] = []
    if isinstance(record, dict):
        scope = record.get("scope")
        if isinstance(scope, dict) and isinstance(scope.get("story_ids"), list):
            scope_ids = [str(s) for s in scope["story_ids"]]
    deps_by_id, status_by_id, unreadable_ids = load_scope_context(project_root, scope_ids)

    refusals = validate(
        record if isinstance(record, dict) else {},
        all_gate_ids,
        required_gate_ids,
        deps_by_id,
        status_by_id,
        unreadable_ids,
        snapshot_errors,
   )
    rc = exit_code_for(refusals)
    _emit({
        "valid": rc == RC_OK,
        "exit_code": rc,
        "refusals": refusals,
        "unreadable_deps": unreadable_ids,
        "run_id": (record.get("run_id") if isinstance(record, dict) else None),
        "backend": "pyyaml" if _HAVE_PYYAML else "yamlite",
    })
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
