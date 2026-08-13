#!/usr/bin/env python3
"""ratchet_common.py — shared stdlib-only helpers for the quality-ratchet
substrate. Imported by ratchet_check.py (the comparator), run_tool.py
(the exec-style gate runner), rebaseline.py (the human-gated hatch) and
self_test.py (the seeded-violation contract).

Design decision (DAR): ONE shared module for catalog loading, JSON metric
extraction, argv/command schema validation, git-conflict-marker detection,
rebaseline-log parsing + decay accounting, and git rename detection — rather than
duplicating any of these across four scripts where a drift between two copies
would be a silent correctness hole. NO LLM is involved anywhere here — every
function is deterministic.

THE RULE THIS MODULE EXISTS TO ENFORCE (QA Iter5, class-level): *a defense that
authenticates or validates evidence on ONE path must do so on EVERY path that
consumes that evidence.* Iteration 4 fixed each reported finding at the exact
point the reviewer demonstrated it and left the twin path open — decay CLEARING
was authenticated against git while decay ACCRUAL was still read from the
working tree; the measurement provenance stamp was verified by the WRITE path
and ignored by the comparator; the contract lock covered the fields a reviewer
happened to name. Every check below is therefore a SHARED function with exactly
one implementation and every consumer calls it:
  * verify_measurement()            — output ⇄ sidecar binding (ratchet_check 45,
                                      rebaseline 45)
  * decay_state_authenticated()     — accrual UNION committed+working, clearing
                                      committed-only (ratchet_check 26,
                                      rebaseline 43)
  * baseline_weakening()            — working-tree baseline vs HEAD
                                      (ratchet_check 34)
  * catalog_contract()              — EVERY field that decides what is measured
                                      or what "better" means (exit 33)
  * find_entry() / provenance_trust()— one catalog lookup + trust rule for all
                                      four scripts

pyyaml is NOT guaranteed (install.sh's contract is bash+git+python3+rsync). We
prefer it and fall back to the stdlib-only yamlite loader in scripts/lib. Set
FORCE_YAMLITE=1 to force the fallback (fixtures exercise BOTH backends).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Reach the shared stdlib-only yamlite fallback (scripts/lib/yamlite.py).
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "lib"))

if os.environ.get("FORCE_YAMLITE"):
    import yamlite as yaml  # type: ignore

    HAVE_PYYAML = False
else:
    try:
        import yaml  # type: ignore

        HAVE_PYYAML = True
    except ImportError:  # pragma: no cover - exercised on clean (no-pyyaml) machines
        import yamlite as yaml  # type: ignore

        HAVE_PYYAML = False


class ExtractError(Exception):
    """The metric_extract path did not resolve against the tool output — the
    output schema changed (comparator routes this to the distinct
    unsupported-schema exit, never a generic metric FAIL)."""


class SchemaError(Exception):
    """A catalog / extension entry failed schema validation."""


class ConfigError(Exception):
    """A quality_gates config knob is out of its sane range. The comparator and
    rebaseline REFUSE loudly (distinct exit) rather than silently clamp — the
    human must SEE a nonsense tolerance/decay, not have it quietly corrected
    (QA Iter3 item 3)."""


# Sane bounds for the two operator-tunable knobs. Out of range ⇒ ConfigError
# (never a silent clamp). Tolerance above 25% is not a ratchet; a decay window
# under 30 days lets a metric be re-waived faster than a sprint.
TOLERANCE_BOUNDS = (0.0, 0.25)
MIN_DECAY_DAYS = 30

# ─── output-channel contract (QA Iter4 B1) ───────────────────────────────────
# A catalog entry MUST declare HOW its tool emits the JSON the comparator reads.
# Four of the seven shipped entries used to declare a command with no `{out}`
# placeholder while the tool actually printed JSON on stdout — run_tool.py then
# exited 32 NO_OUTPUT 100% of the time, so those gates could never produce a
# measurement. `output:` closes that class STRUCTURALLY: schema validation refuses
# any entry whose declared channel does not match its argv.
#   file       the tool writes the exact path passed as `{out}` (argv MUST use it)
#   stdout     the tool prints JSON on stdout; run_tool.py captures it into {out}
#              (argv must NOT use `{out}` — there is nothing to name)
#   directory  the tool writes a REPORT DIRECTORY named by `{out}` and drops a
#              fixed filename inside it (`output_file:`, e.g. jscpd's
#              `jscpd-report.json`); run_tool.py moves it to the real output path
OUTPUT_CHANNELS = ("file", "stdout", "directory")

# Behaviour when a dual-lane runtime budget is exceeded. `pass` is NOT a legal
# value — a budget breach is never a silent pass (AC-6). Both legal values map to
# exit 27 and a non-PASS verdict.
ON_BUDGET_VALUES = ("inconclusive", "defer-full")

# Backstop when neither the catalog entry nor --budget-seconds names a budget.
# `timeout=None` lets a wedged external tool hang the runner — and with it the
# dev loop that shells out to it — with no recovery path. Deliberately generous:
# this is a "never hang forever" floor, not a performance budget.
DEFAULT_BUDGET_SECONDS = 900

# ─── metric-kind ⇒ direction invariant (QA Iter4 H6) ─────────────────────────
# `direction` alone is a single unchecked switch that decides what "better" means;
# flipping it turns a regression into a tighten-proposal. `metric_kind` is the
# INDEPENDENT declaration of what the number IS, and the direction must follow
# from it. A one-line `sed` on `direction:` now contradicts `metric_kind:` and is
# refused at schema time (exit 28) and by self_test.py.
METRIC_KIND_DIRECTION = {
    "score": "higher-is-better",        # mutation score, coverage — more is better
    "count": "lower-is-better",         # findings, dead files — fewer is better
    "percentage": "lower-is-better",    # duplication % — less is better
    "average": "lower-is-better",       # avg complexity — lower is better
}


# ─── yaml ────────────────────────────────────────────────────────────────────
def load_yaml(path: Path):
    return yaml.safe_load(Path(path).read_text())


def backend_name() -> str:
    return "pyyaml" if HAVE_PYYAML else "yamlite"


# ─── project quality config (snapshot `quality_gates` block) ─────────────────
DEFAULT_TOLERANCE = 0.10       # denominator-shrink tolerance
DEFAULT_DECAY_DAYS = 90        # rolling down-waiver decay window
DEFAULT_SCRATCH_DIR = "_bmad-output/quality"   # gitignored measurement outputs


def load_quality_config(snapshot_path) -> dict:
    """Read `quality_gates.{denominator_tolerance,down_waiver_decay_days,scratch_dir}`
    from the project snapshot (`_bmad/harness.yaml`), applying its
    `overrides.quality_gates` on top. Returns {tolerance, decay_days, scratch_dir}
    with the shipped defaults when the file or keys are absent. CLI flags override
    the result in each script (QA F11)."""
    tol, decay, scratch = DEFAULT_TOLERANCE, DEFAULT_DECAY_DAYS, DEFAULT_SCRATCH_DIR
    p = Path(snapshot_path)
    if not p.is_file():
        return {"tolerance": tol, "decay_days": decay, "scratch_dir": scratch}
    try:
        snap = load_yaml(p)
    except Exception:  # noqa: BLE001 - a broken snapshot falls back to defaults
        return {"tolerance": tol, "decay_days": decay, "scratch_dir": scratch}
    if not isinstance(snap, dict):
        return {"tolerance": tol, "decay_days": decay, "scratch_dir": scratch}
    merged: dict = {}
    base_qg = snap.get("quality_gates")
    if isinstance(base_qg, dict):
        merged.update(base_qg)
    over = snap.get("overrides")
    if isinstance(over, dict) and isinstance(over.get("quality_gates"), dict):
        merged.update(over["quality_gates"])
    if isinstance(merged.get("denominator_tolerance"), (int, float)):
        tol = float(merged["denominator_tolerance"])
    if isinstance(merged.get("down_waiver_decay_days"), (int, float)):
        decay = int(merged["down_waiver_decay_days"])
    if isinstance(merged.get("scratch_dir"), str) and merged["scratch_dir"].strip():
        scratch = merged["scratch_dir"].strip()
    return {"tolerance": tol, "decay_days": decay, "scratch_dir": scratch}


def check_thresholds(tolerance: float, decay_days: int) -> None:
    """Refuse loudly (ConfigError) if a resolved knob is out of its sane range.
    Called by the comparator AND rebaseline on the FINAL values (after CLI
    override), so a `--tolerance 1.0` or a snapshot `down_waiver_decay_days: 0`
    is REFUSED, never silently clamped (QA Iter3 item 3)."""
    lo, hi = TOLERANCE_BOUNDS
    if not (lo <= tolerance <= hi):
        raise ConfigError(
            f"denominator_tolerance {tolerance} is outside the sane range "
            f"[{lo}, {hi}] — refusing (a >25% tolerance is not a ratchet). Fix the "
            "snapshot `quality_gates.denominator_tolerance` or the --tolerance flag."
       )
    if decay_days < MIN_DECAY_DAYS:
        raise ConfigError(
            f"down_waiver_decay_days {decay_days} is below the minimum "
            f"{MIN_DECAY_DAYS} — refusing (a shorter window lets a metric be "
            "re-waived faster than a sprint). Fix the snapshot or --decay-days."
       )


# ─── scope-shrink decision (shared by comparator AND rebaseline — QA Iter3 #12) ─
def scope_shrink_beyond_tolerance(watermark_count: int, current_count: int, tolerance: float):
    """The ONE shrink-vs-tolerance decision, used by BOTH ratchet_check.py (exit
    21) and rebaseline.py (down-scope waiver) so the two can never drift.

    CUMULATIVE and count-based against the WATERMARK (largest-ever file count),
    not the previous baseline (QA Iter3 item 2 — stepwise 9%+9% erosion crosses
    the cumulative line even though each step is under tolerance). Count-based ⇒ a
    rename preserves the count and is never shrinkage. Returns
    (beyond: bool, deleted_from_watermark: int, allowed: int)."""
    wm = max(int(watermark_count), 0)
    allowed = math.floor(wm * tolerance)
    deleted = wm - int(current_count)
    return (deleted > allowed, deleted, allowed)


def scope_identity_loss(base_file_list, current_files, renames: dict, tolerance: float):
    """SCOPE IDENTITY — the half of AC-3 the count-only ratchet never had (QA Iter4
    B2). Returns (beyond, missing: list[str], allowed: int).

    A count-only denominator is defeated by PADDING: delete 10 real modules, add 10
    trivial files, the count holds and the metric collapses. This compares MEMBERSHIP
    — which baseline files are no longer in scope — instead of arithmetic. Renames
    (git similarity) are resolved to their new path first, so a rename is never a
    loss. `allowed` is the same tolerance applied to the baseline's own file list.

    Used TOGETHER with scope_shrink_beyond_tolerance: the count test catches
    cumulative erosion vs the watermark, the identity test catches substitution."""
    cur = set(str(x) for x in current_files)
    base = set(str(x) for x in (base_file_list or []))
    if not base:
        return (False, [], 0)
    resolved_gone = set()
    for old in base - cur:
        new = renames.get(old) if isinstance(renames, dict) else None
        if new is not None and str(new) in cur:
            continue  # renamed into the current scope — not a loss
        resolved_gone.add(old)
    allowed = math.floor(len(base) * tolerance)
    missing = sorted(resolved_gone)
    return (len(missing) > allowed, missing, allowed)


def measured_files(files, extensions):
    """Keep only the files a tool ACTUALLY measures (QA Iter4 B2). `extensions` is
    the catalog entry's declared `measures_extensions` (e.g. ['.py']); an empty /
    missing declaration keeps everything (schema validation refuses such an entry,
    so this is only reachable for ad-hoc/legacy callers). Extension match is
    case-insensitive and anchored at the final suffix."""
    exts = tuple(str(e).lower() for e in (extensions or []) if str(e).strip())
    if not exts:
        return [str(f) for f in files]
    out = []
    for f in files:
        s = str(f)
        low = s.lower()
        if any(low.endswith(e) for e in exts):
            out.append(s)
    return out


# ─── measurement evidence: output ⇄ sidecar binding ──────────────────────────
def verify_measurement(output_path, scope_path):
    """THE one check that a scope sidecar is real evidence FOR THIS OUTPUT.
    Returns (ok, why_or_None, kind_or_None, scope_data_or_None), where kind is:
      "evidence"    the sidecar is absent / unreadable / not internally consistent
                    — there is no denominator evidence at all
      "provenance"  the sidecar exists and is self-consistent but is not bound to
                    THIS output (no stamp, or output_sha256 != the output's bytes)
    Each caller maps the two kinds onto its own documented taxonomy —
    ratchet_check.py 31/45, rebaseline.py 45/45 — while the DECISION lives here
    exactly once.

    Called by BOTH the write path (rebaseline.py, exit 45) and the READ path
    (ratchet_check.py, exit 45). QA Iter5 HIGH: Iter4 added the provenance stamp in
    run_tool.py and the verification in rebaseline.py only, so the comparator — the
    gate the dev loop actually faces every iteration — contained zero `provenance`
    references. Reviewer-verified: run the tool honestly (o.json = 40% duplication)
    ⇒ exit 20 FAIL; overwrite o.json with `1.0` leaving the sidecar untouched ⇒
    exit 0 PASS plus a tighten-proposal. Both files are gitignored scratch, so that
    left NOTHING in git for the integrity dimension or kaizen to read.

    The self-hash is MANDATORY, not opt-in (QA Iter5 MEDIUM): Iter4 ran the
    `file_list_hash` comparison only `if stated_hash is not None`, so a sidecar
    that simply OMITTED the key skipped the check — a sidecar claiming 5 real files
    plus 1000 fabricated pads passed."""
    p = Path(scope_path)
    if not p.is_file():
        return False, (
            f"no measurement sidecar at {p} — a measurement is produced ONLY by "
            "scripts/quality/run_tool.py (which writes it), never hand-authored"
       ), "evidence", None
    try:
        sd = json.loads(p.read_text())
    except (OSError, ValueError) as exc:
        return False, f"measurement sidecar {p} is unreadable/not JSON: {exc}", "evidence", None
    if not isinstance(sd, dict):
        return False, f"measurement sidecar {p} is not a JSON object", "evidence", None
    raw = sd.get("files")
    if not isinstance(raw, list):
        return False, f"measurement sidecar {p} has no `files` list", "evidence", None
    files = [str(x) for x in raw]
    stated = sd.get("file_list_hash")
    if not isinstance(stated, str) or not stated.strip():
        return False, (
            f"measurement sidecar {p} carries no `file_list_hash` — the self-hash is "
            "MANDATORY; omitting the key used to skip the self-consistency check "
            "entirely, so a fabricated file list was accepted as evidence"
       ), "evidence", None
    if stated != file_list_hash(files):
        return False, (
            f"measurement sidecar {p} `file_list_hash` does not match its own `files` list"
       ), "evidence", None
    prov = sd.get("provenance")
    if not isinstance(prov, dict) or not prov.get("output_sha256"):
        return False, (
            f"measurement sidecar {p} carries no provenance stamp — it was not "
            "produced by scripts/quality/run_tool.py"
       ), "provenance", None
    try:
        actual = sha256_file(Path(output_path))
    except OSError as exc:
        return False, f"cannot hash the measurement output {output_path}: {exc}", "evidence", None
    if str(prov.get("output_sha256")) != actual:
        return False, (
            f"measurement sidecar {p} does not describe {output_path} (output_sha256 "
            "mismatch — the output was edited or swapped after the measurement)"
       ), "provenance", None
    return True, None, None, sd


def missing_scope_files(project_root, files, limit: int = 10):
    """Files a sidecar CLAIMS were measured that do not exist on disk (QA Iter5
    MEDIUM: "the comparator never checks that the listed files exist", so 1000
    fabricated pad entries inflated the denominator past every ratchet). Returns
    at most `limit` names; an empty list means every claimed file is real."""
    root = Path(project_root)
    out = []
    for f in files:
        s = str(f)
        p = Path(s) if os.path.isabs(s) else root / s
        if not p.is_file():
            out.append(s)
            if len(out) >= limit:
                break
    return out


# ─── catalog ─────────────────────────────────────────────────────────────────
def load_catalog(path: Path) -> dict:
    data = load_yaml(path)
    if not isinstance(data, dict) or not isinstance(data.get("tools"), list):
        raise SchemaError(f"catalog {path} has no `tools:` list")
    return data


def index_tools(catalog: dict) -> dict:
    out = {}
    for e in catalog.get("tools", []):
        if isinstance(e, dict) and e.get("id"):
            out[str(e["id"])] = e
    return out


# This module's own shipped catalog — the ONE file whose entries carry `module`
# trust. Everything else (project extension, ad-hoc fixture) is `project`.
MODULE_CATALOG = _HERE.parents[1] / "assets" / "quality-tool-catalog.yaml"


def provenance_trust(path) -> str:
    """Trust from PROVENANCE, never from the entry (QA Iter4 H1). Lives HERE, not
    in run_tool.py, because all four scripts load catalog entries and must agree
    on which file is privileged (QA Iter5: run_tool validated entries at the right
    trust while the comparator and the rebaseline hatch validated them not at
    all)."""
    try:
        return "module" if Path(path).resolve() == MODULE_CATALOG.resolve() else "project"
    except OSError:
        return "project"


def find_entry(catalog_path, extension_path, tool_id: str):
    """Resolve `tool_id` across the base catalog and the project EXTENSION
    (`_bmad/quality-tools.yaml`), returning (entry, trust, source_path).

    ONE lookup for every consumer (QA Iter5 LOW): run_tool.py accepted
    `--extension` while ratchet_check.py did not, so an extension-declared tool
    could be RUN but never COMPARED — the comparator exited 2 as a usage error, so
    a gate materialised from an extension in Q3B would be a gate that cannot fail.
    Raises SchemaError/OSError from load_catalog for the caller to map to usage."""
    for cp in [catalog_path] + ([extension_path] if extension_path else []):
        if cp is None:
            continue
        p = Path(cp)
        if not p.is_file():
            continue
        entry = index_tools(load_catalog(p)).get(tool_id)
        if entry is not None:
            return entry, provenance_trust(p), p
    return None, "project", None


# ─── JSON metric extraction (tiny, documented JSONPath subset) ───────────────
# Grammar (NO LLM parsing — deterministic):
#   $                     the whole document
#   .key                  mapping member
#   [n]                   list index (n integer)
#   [*]                   wildcard: apply the REST of the path to each element,
#                         yielding a list
#   |length               len() of the resolved value   (pipe suffix)
#   |sum                  sum() of the resolved list     (pipe suffix)
# Examples:
#   $.statistics.total.percentage
#   $.metrics.mutationScore
#   $[*].errorCount|sum
#   $.files|length
def _flatten(v):
    """Fully flatten nested lists — `{*}[*]` over a per-file map of block lists
    produces list-of-lists, and the aggregate pipes want the leaves."""
    if not isinstance(v, list):
        return [v]
    out = []
    for item in v:
        out.extend(_flatten(item))
    return out


def _avg(v):
    leaves = _flatten(v)
    if not leaves:
        raise ExtractError("|avg over an empty selection")
    return sum(leaves) / len(leaves)


_PIPE_FUNCS = {
    "length": lambda v: len(v),
    "sum": lambda v: sum(_flatten(v)),
    # Tools that report per-file block lists (radon `cc --json`) expose no
    # precomputed aggregate, so the aggregate has to be derived here.
    "avg": _avg,
    "count": lambda v: len(_flatten(v)),
    "max": lambda v: max(_flatten(v)),
}


def parse_extract(path: str):
    """PUBLIC: parse a `metric_extract` into (steps, pipe_name_or_None).

    steps is a list of ('key', name) | ('index', int) | ('wild',) | ('values',).
    Exposed because `self_test.py` INVERTS this grammar to synthesize a
    seeded-violation document — it needs the parse, and reaching into a private
    `_parse_steps` made an internal rename silently break the self-test with no
    contract signal.
    """
    return _parse_steps(path)


def _parse_steps(path: str):
    """Return (steps, pipe_func_name_or_None). steps is a list of
    ('key', name) | ('index', int) | ('wild',) | ('values',)."""
    pipe = None
    if "|" in path:
        path, pipe = path.split("|", 1)
        pipe = pipe.strip()
        if pipe not in _PIPE_FUNCS:
            raise ExtractError(f"unknown pipe function |{pipe}")
    path = path.strip()
    if not path.startswith("$"):
        raise ExtractError(f"metric_extract must start with '$': {path!r}")
    body = path[1:]
    steps = []
    i = 0
    n = len(body)
    while i < n:
        c = body[i]
        if c == ".":
            j = i + 1
            while j < n and body[j] not in ".[{":
                j += 1
            key = body[i + 1 : j]
            if not key:
                # A dot immediately before `[`/`{` is just a separator
                # (`$.{*}` reads the same as `${*}`); a dangling dot is not.
                if j < n and body[j] in "[{":
                    i = j
                    continue
                raise ExtractError(f"empty key in metric_extract: {path!r}")
            steps.append(("key", key))
            i = j
        elif c == "{":
            # `{*}` = every VALUE of a mapping. Tools keyed by filename (radon
            # `cc --json` ⇒ {"a.py": [blocks…]}) have no fixed key to name, so
            # without this the whole output is unreachable from a static path.
            j = body.find("}", i)
            if j < 0:
                raise ExtractError(f"unterminated {{ in metric_extract: {path!r}")
            inner = body[i + 1 : j].strip()
            if inner != "*":
                raise ExtractError(f"only {{*}} is supported, got {{{inner}}} in {path!r}")
            steps.append(("values",))
            i = j + 1
        elif c == "[":
            j = body.find("]", i)
            if j < 0:
                raise ExtractError(f"unterminated [ in metric_extract: {path!r}")
            inner = body[i + 1 : j].strip()
            if inner == "*":
                steps.append(("wild",))
            else:
                try:
                    steps.append(("index", int(inner)))
                except ValueError as exc:
                    raise ExtractError(f"bad index [{inner}] in {path!r}") from exc
            i = j + 1
        else:
            raise ExtractError(f"unexpected char {c!r} in metric_extract: {path!r}")
    return steps, pipe


def _walk(value, steps):
    if not steps:
        return value
    step = steps[0]
    rest = steps[1:]
    kind = step[0]
    if kind == "wild":
        if not isinstance(value, list):
            raise ExtractError(f"[*] applied to a non-list ({type(value).__name__})")
        return [_walk(v, rest) for v in value]
    if kind == "values":
        if not isinstance(value, dict):
            raise ExtractError(f"{{*}} applied to a non-mapping ({type(value).__name__})")
        # Sorted so the extraction is deterministic across runs/platforms.
        return [_walk(value[k], rest) for k in sorted(value)]
    if kind == "key":
        if not isinstance(value, dict) or step[1] not in value:
            raise ExtractError(f"key '{step[1]}' not found in output")
        return _walk(value[step[1]], rest)
    if kind == "index":
        if not isinstance(value, list) or not (-len(value) <= step[1] < len(value)):
            raise ExtractError(f"index [{step[1]}] out of range")
        return _walk(value[step[1]], rest)
    raise ExtractError(f"bad step {step!r}")


def extract_metric(data, path: str):
    steps, pipe = _parse_steps(path)
    val = _walk(data, steps)
    if pipe is not None:
        try:
            val = _PIPE_FUNCS[pipe](val)
        except TypeError as exc:
            raise ExtractError(f"|{pipe} not applicable to resolved value") from exc
    if not isinstance(val, (int, float)):
        raise ExtractError(
            f"metric_extract {path!r} resolved to a non-numeric value "
            f"({type(val).__name__}) — extractor/output-schema mismatch"
       )
    return float(val)


# ─── command / argv schema validation (skeptical S1/S8) ──────────────────────
# The ONLY interpolation placeholders. Their braces are stripped BEFORE the
# metacharacter scan so a legitimate `{src}` does not read as a shell metachar.
PLACEHOLDERS = ("{src}", "{out}", "{config}")
# Shell metacharacters refused in any argv item (defense-in-depth against
# LLM-authored drift). `=` `-` `.` `/` `,` `:` and alnum are allowed so real
# flags (`--format=json`) and paths survive.
_METACHARS = set(";|&$`<>(){}[]*?!~\\\"'\n\r\t ")


def _strip_placeholders(item: str) -> str:
    for ph in PLACEHOLDERS:
        item = item.replace(ph, "")
    return item


def validate_command(command, trust: str) -> list[str]:
    """Return a list of schema errors for a `command` argv array. Empty = valid.
    trust ∈ {module, project}: project (extension) entries may NOT declare
    absolute binaries — only project-relative allowlisted paths."""
    errors: list[str] = []
    if not isinstance(command, list) or not command:
        return ["`command` must be a non-empty argv ARRAY (never a shell string)"]
    for item in command:
        if not isinstance(item, str):
            errors.append(f"argv item {item!r} is not a string")
            continue
        stripped = _strip_placeholders(item)
        bad = sorted({c for c in stripped if c in _METACHARS})
        if bad:
            errors.append(
                f"argv item {item!r} contains shell metacharacter(s) {bad} — "
                "argv arrays are executed exec-style (no shell); such an item is refused"
           )
    # binary allowlist (argv[0])
    argv0 = command[0] if isinstance(command[0], str) else ""
    errors += _validate_binary(argv0, trust)
    return errors


ALLOWLIST_REL_DIRS = ("node_modules/.bin", "venv/bin", ".venv/bin", "harness/scripts/bin")


def _validate_output_channel(entry: dict) -> list[str]:
    """The output-channel contract (QA Iter4 B1). An entry that can never produce a
    measurement must be REFUSED at schema time, not discovered at exit 32."""
    errors: list[str] = []
    channel = entry.get("output", "file")
    command = entry.get("command")
    argv = command if isinstance(command, list) else []
    has_out = any(isinstance(i, str) and "{out}" in i for i in argv)
    if channel not in OUTPUT_CHANNELS:
        return [
            f"`output` must be one of {list(OUTPUT_CHANNELS)} (got {channel!r}) — the "
            "entry must declare HOW the tool emits its JSON"
        ]
    if channel == "file" and not has_out:
        errors.append(
            "command contains no `{out}` placeholder and does not declare "
            "`output: stdout`, `output: directory`, or `output_fixed` — this gate "
            "could NEVER produce a measurement (the runner would exit 32 NO_OUTPUT every run)"
       )
    if channel == "stdout" and has_out:
        errors.append(
            "`output: stdout` means the runner captures the tool's stdout, so the "
            "command must NOT also contain `{out}`"
       )
    if channel == "directory":
        if not has_out:
            errors.append("`output: directory` requires `{out}` in the command (the report dir)")
        of = entry.get("output_file")
        if not (isinstance(of, str) and of.strip() and "/" not in of and ".." not in of):
            errors.append(
                "`output: directory` requires `output_file: <name.json>` — the fixed "
                "filename the tool drops inside the report directory (bare name only)"
           )
    return errors


def catalog_contract(entry: dict) -> dict:
    """The MEASUREMENT SEMANTICS the baseline locks (QA Iter4 H2, completed Iter5).
    The catalog defines what "better" MEANS and WHAT GETS MEASURED; in a consumer
    project it lives outside the project's git history (`~/.bmad-global/…`), so
    "review the committed diff" never sees a `direction:` flip. Locking these into
    the committed baseline makes such a change a loud refusal (ratchet_check exit
    33), symmetrically with the `config_owner` hash lock (exit 22).

    THE FIELD SET IS THE WHOLE POINT (QA Iter5 HIGH). Iter4 locked the five fields
    the reviewer's repro happened to touch and left out the two that actually
    decide what is measured, both verified exploitable and both producing a
    byte-identical contract so exit 33 never fired:
      * `config_owner` → null   disarmed the exit-22 config hash lock (the
                                countermeasure text under four gaming_vectors
                                claims that lock). Worked for 6 of 7 entries.
      * `command` + ["--min-tokens","999999"]   passes --validate (no shell
                                metacharacters, allowlisted binary) and makes the
                                tool measure ~nothing while the sidecar denominator
                                is computed independently ⇒ PASS + tighten-proposal.
    So the rule is now the CLASS, not the enumerated fields a reviewer named:
    lock every field that decides WHAT is measured or WHAT COUNTS AS BETTER —
    the metric identity/polarity (measures, direction, metric_kind), the
    extractor (metric_extract), the waiver class (never_regress), the
    denominator (measures_extensions), the invocation (command), the hash-locked
    config (config_owner) and the output channel the invocation implies (output,
    output_file). Fields that cannot loosen a verdict are deliberately NOT locked
    and are listed here so the omission is a decision and not an oversight:
    `lane`/`stacks` (placement), `budget_*`/`on_budget_exceeded` (a breach is exit
    27, never a pass, and the enum already refuses `pass`), `install_hint`,
    `optional`, `gaming_vectors` (documentation)."""
    cfg = entry.get("config_owner")
    outfile = entry.get("output_file")
    return {
        "measures": str(entry.get("measures")),
        "direction": str(entry.get("direction")),
        "metric_kind": str(entry.get("metric_kind")),
        "metric_extract": str(entry.get("metric_extract")),
        "never_regress": bool(entry.get("never_regress")),
        "measures_extensions": sorted(str(x) for x in (entry.get("measures_extensions") or [])),
        # WHAT is measured, not just how the number is judged (Iter5):
        "command": [str(x) for x in (entry.get("command") or [])],
        "config_owner": None if cfg is None else str(cfg),
        "output": str(entry.get("output", "file")),
        "output_file": None if outfile is None else str(outfile),
    }


def contract_diff(locked: dict, current: dict) -> list[str]:
    """Return human-readable 'field: locked -> current' lines for every mismatch."""
    out = []
    for k in sorted(set(locked) | set(current)):
        lv, cv = locked.get(k), current.get(k)
        if lv != cv:
            out.append(f"{k}: {lv!r} -> {cv!r}")
    return out


def _validate_binary(argv0: str, trust: str) -> list[str]:
    # Reject `..` path traversal outright (QA F4): a prefix check alone lets
    # `node_modules/.bin/../../../usr/bin/env` slip through. The exec-time
    # realpath-under-project assertion in run_tool.py catches escaping symlinks;
    # this lexical `..` ban is the schema-time layer (extensions never reach
    # run_tool with a project root).
    if ".." in argv0.replace("\\", "/").split("/"):
        return [f"binary {argv0!r} contains a `..` path segment — refused (traversal)"]
    if any(argv0.startswith(d + "/") for d in ALLOWLIST_REL_DIRS):
        return []
    if os.path.isabs(argv0):
        if trust == "project":
            return [
                f"binary {argv0!r} is an ABSOLUTE path but this is a project "
                "extension entry (trust: project) — extensions may only declare "
                "project-relative allowlisted binaries (node_modules/.bin, venv/bin)"
            ]
        return []  # module catalog absolute = reviewed code, allowlisted
    return [
        f"binary {argv0!r} is not allowlisted — it must be under node_modules/.bin/, "
        "the project venv (venv/bin, .venv/bin), or (module catalog only) a declared "
        "absolute path. A bare name on PATH (e.g. npx, sh) is refused: no fetch-and-run, "
        "no shell."
    ]


def validate_entry(entry: dict, trust: str) -> list[str]:
    """Full schema validation of one catalog/extension tool entry. Empty = valid.

    `trust` is PROVENANCE — which FILE the entry came from — and is supplied by the
    caller. It is NEVER read from the entry (QA Iter4 H1: an entry in the
    loop-writable `_bmad/quality-tools.yaml` that self-declared `trust: module`
    used to get module privileges, including arbitrary absolute binaries). A
    self-declared `trust:` key is now itself a refusal.

    Refusals (any one makes the entry NOT suggestible and NOT runnable):
      * self-declared `trust:`                              (H1)
      * argv that is not an array / has shell metacharacters / non-allowlisted bin
      * output-channel contract violated — no `{out}` and no stdout/directory
        declaration ⇒ the gate could never produce a measurement            (B1)
      * `metric_kind` missing, or `direction` contradicting it              (H6)
      * `measures_extensions` missing — the denominator would count every file
        under {src}, so padding with unmeasured files defeats the ratchet   (B2)
      * `on_budget_exceeded` outside the enum (notably `pass`)              (M2)
      * no gaming_vectors[] with a non-empty countermeasure
    """
    errors: list[str] = []
    if not isinstance(entry, dict):
        return ["tool entry is not a mapping"]
    eid = entry.get("id", "<no-id>")
    if "trust" in entry:
        errors.append(
            f"entry {eid}: `trust` is NOT self-declarable — trust is determined by "
            "PROVENANCE (module catalog vs project extension file). Remove the key."
       )
    for field in ("id", "measures", "direction", "lane", "metric_extract", "metric_kind"):
        if not entry.get(field):
            errors.append(f"entry {eid}: missing required field `{field}`")
    if entry.get("direction") not in (None, "lower-is-better", "higher-is-better"):
        errors.append(f"entry {eid}: direction must be lower-is-better|higher-is-better")
    if entry.get("lane") not in (None, "fast", "full", "dual"):
        errors.append(f"entry {eid}: lane must be fast|full|dual")
    # metric_kind ⇒ direction invariant (H6): `direction` may not be flipped alone.
    kind = entry.get("metric_kind")
    if kind is not None:
        if kind not in METRIC_KIND_DIRECTION:
            errors.append(
                f"entry {eid}: metric_kind must be one of {sorted(METRIC_KIND_DIRECTION)}"
           )
        elif entry.get("direction") and entry["direction"] != METRIC_KIND_DIRECTION[kind]:
            errors.append(
                f"entry {eid}: direction {entry['direction']!r} contradicts metric_kind "
                f"{kind!r} (which is {METRIC_KIND_DIRECTION[kind]}) — refusing: flipping "
                "`direction` alone inverts what 'better' means"
           )
    errors += [f"entry {eid}: {e}" for e in validate_command(entry.get("command"), trust)]
    errors += [f"entry {eid}: {e}" for e in _validate_output_channel(entry)]
    # denominator scope declaration (B2)
    exts = entry.get("measures_extensions")
    if not isinstance(exts, list) or not exts or not all(
        isinstance(e, str) and e.startswith(".") and len(e) > 1 for e in exts
   ):
        errors.append(
            f"entry {eid}: `measures_extensions` must be a non-empty list of file "
            "suffixes (e.g. ['.py']) — without it the denominator counts EVERY file "
            "under {src} and can be padded with files the tool never measures"
       )
    ob = entry.get("on_budget_exceeded")
    if ob is not None and str(ob) not in ON_BUDGET_VALUES:
        errors.append(
            f"entry {eid}: on_budget_exceeded {ob!r} is not one of {list(ON_BUDGET_VALUES)} "
            "— a budget breach is never a silent pass"
       )
    # suggestibility rule: >=1 gaming_vector, each WITH a non-empty countermeasure.
    gvs = entry.get("gaming_vectors")
    if not isinstance(gvs, list) or not gvs:
        errors.append(
            f"entry {eid}: no gaming_vectors[] — an entry without documented "
            "countermeasures is NOT suggestible (refused)"
       )
    else:
        for i, gv in enumerate(gvs):
            cm = gv.get("countermeasure") if isinstance(gv, dict) else None
            if not (isinstance(cm, str) and cm.strip()):
                errors.append(
                    f"entry {eid}: gaming_vectors[{i}] has no countermeasure — "
                    "a vector without a countermeasure is not suggestible (refused)"
               )
    return errors


# ─── git-conflict-marker detection (skeptical S6/R3 WARN) ────────────────────
_CONFLICT_RE = re.compile(r"^(<<<<<<<|>>>>>>>|=======$)", re.MULTILINE)


def has_conflict_markers(text: str) -> bool:
    return bool(_CONFLICT_RE.search(text))


# ─── file hashing ────────────────────────────────────────────────────────────
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(Path(path).read_bytes())
    return h.hexdigest()


def file_list_hash(files) -> str:
    h = hashlib.sha256()
    for f in sorted(str(x) for x in files):
        h.update(f.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


# ─── git rename detection (skeptical S3 — renames are NOT shrinkage) ─────────
def git_renames(root: Path, base_ref: str | None) -> tuple[dict, bool]:
    """Return ({old_path: new_path, ...}, git_ok) for renames between base_ref
    (a commit recorded in the baseline scope, or HEAD if None) and the working
    tree, using git's similarity detection. git_ok=False when the dir is not a
    git repo or git is unavailable — callers then treat every removed file as a
    genuine deletion (conservative: never HIDES a shrink behind a phantom
    rename)."""
    ref = base_ref or "HEAD"
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "diff", "--find-renames", "--name-status", ref],
            capture_output=True,
            text=True,
            check=False,
       )
    except (OSError, ValueError):
        return {}, False
    if proc.returncode != 0:
        return {}, False
    renames: dict = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if parts and parts[0].startswith("R") and len(parts) >= 3:
            renames[parts[1]] = parts[2]
    return renames, True


# ─── rebaseline-log parsing + decay accounting (skeptical S4/S9) ─────────────
# The committed _bmad/rebaseline-log.md is append-only markdown, one entry per
# `## <iso-ts> — <tool>:<metric> — direction: <dir>` heading followed by
# `- key: value` lines. A `- event: kaizen-review` entry clears a metric's decay
# ONLY when it is present in the log AS COMMITTED at git HEAD (QA Iter4 H3) — an
# uncommitted append is two lines of markdown the loop can write for itself.
_HEADING_RE = re.compile(r"^##\s+(\S+)\s+—\s+(\S+)\s+—\s+direction:\s+(.+?)\s*$")


def parse_rebaseline_log(text: str) -> list[dict]:
    entries: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        m = _HEADING_RE.match(line)
        if m:
            cur = {
                "timestamp": m.group(1),
                "tool_metric": m.group(2),
                "direction": m.group(3).strip(),
            }
            entries.append(cur)
            continue
        if cur is not None:
            fm = re.match(r"^-\s+([A-Za-z0-9_]+):\s*(.*)$", line)
            if fm:
                cur[fm.group(1)] = fm.group(2).strip()
    return entries


def _parse_ts(ts: str):
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(ts, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    return None


def is_down_waiver(direction: str) -> bool:
    return direction.startswith("down")


def project_path(project_root, raw) -> Path:
    """Resolve a CLI artifact path against the PROJECT, never the CWD.

    Every git-authenticated check (`committed_file_text` and everything built on
    it — baseline weakening/34, decay accrual/26) needs the path to live under
    `project_root`. A relative path left CWD-relative resolves elsewhere the
    moment `--project-root` names another directory, `committed_file_text` hits
    its `ValueError` branch, and the committed side of the evidence silently
    disappears — the verdict then rests on the working tree alone, which is
    exactly the fail-open this ratchet exists to prevent.
    """
    p = Path(raw)
    return p if p.is_absolute() else Path(project_root) / p


def committed_file_text(project_root, path) -> tuple[str, bool]:
    """Return (contents of `path` AS COMMITTED at git HEAD, git_ok).

    git unavailable / file untracked / outside the root ⇒ ("", False). Every caller
    must treat False CONSERVATIVELY (see committed_log_text and baseline_weakening
    for what that means on each path)."""
    root = Path(project_root)
    p = Path(path)
    try:
        rel = str(p.resolve().relative_to(root.resolve()))
    except ValueError:
        return "", False
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "show", f"HEAD:{rel}"],
            capture_output=True, text=True, check=False,
       )
    except (OSError, ValueError):
        return "", False
    if proc.returncode != 0:
        return "", False
    return proc.stdout, True


def committed_log_text(project_root, log_path) -> tuple[str, bool]:
    """Return (text_of_the_log_AS_COMMITTED_at_HEAD, git_ok). Used to authenticate
    decay-CLEARING events (QA Iter4 H3).

    The rebaseline log is plain markdown in a loop-writable file, so an appended
    `- event: kaizen-review` line costs the loop two lines and clears the ratchet's
    own control record — the reviewer laundered 70% denominator erosion that way.
    The design's stated durable safeguard is the COMMITTED audit trail, so the
    clearing event must exist in git HEAD to count. An uncommitted append clears
    nothing. git unavailable / file untracked ⇒ ("", False) and NOTHING clears
    (conservative: decay stands until a review is committed)."""
    return committed_file_text(project_root, log_path)


def baseline_weakening(project_root, base_path, working_baseline: dict, tool: str):
    """Compare the WORKING-TREE baseline entry for `tool` against the one COMMITTED
    at HEAD and return (reasons, checked). Non-empty reasons ⇒ the line the
    comparator is about to judge against was moved DOWN without landing in git.

    QA Iter5 — an ADDITIONAL instance of the blocker's class that no reviewer
    demonstrated. The repeat blocker was "decay evidence is authenticated against
    HEAD on one path and read from the working tree on the other". The baseline is
    the OTHER committed artifact the comparator reads from the working tree, and it
    is the more valuable one: editing `metric_value`, lowering `watermark_files`,
    trimming `file_list`, nulling `config_hash` or dropping `tool_version` all
    loosen the gate, and `rebaseline.py` COMMITS by default precisely so the diff
    is reviewable. A weakening that never reaches git is the same laundering move
    the decay fix closes, so it gets the same treatment: refuse and name it.

    Only WEAKENING is reported — a tighten, a brand-new tool entry, or an
    unrelated edit is not flagged, so honest work is never blocked. The
    direction used to judge `metric_value` is read from the COMMITTED contract,
    never from the working-tree copy (otherwise a flipped `direction` in the same
    uncommitted edit would decide whether the edit counts as a loosening).

    checked=False ⇒ git unavailable, the baseline untracked, or HEAD's copy
    unparseable; there is then nothing to compare against and the caller proceeds
    (documented gap: a project whose baseline was never committed gets no
    protection from this check — the other ratchets still apply)."""
    text, git_ok = committed_file_text(project_root, base_path)
    if not git_ok or not text.strip():
        return [], False
    try:
        head = json.loads(text)
    except ValueError:
        return [], False
    if not isinstance(head, dict):
        return [], False
    head_tb = (head.get("tools") or {}).get(tool)
    if not isinstance(head_tb, dict):
        return [], False          # nothing committed for this tool yet
    work_tb = (working_baseline.get("tools") or {}).get(tool)
    if not isinstance(work_tb, dict):
        return [f"the committed baseline has an entry for {tool!r}; the working tree does not"], True

    reasons: list[str] = []
    head_contract = head_tb.get("contract") if isinstance(head_tb.get("contract"), dict) else {}
    direction = str(head_contract.get("direction") or "lower-is-better")
    try:
        hv, wv = float(head_tb.get("metric_value")), float(work_tb.get("metric_value"))
    except (TypeError, ValueError):
        hv = wv = None
    if hv is not None:
        looser = (wv > hv) if direction == "lower-is-better" else (wv < hv)
        if looser:
            reasons.append(
                f"metric_value moved to the LOOSE side uncommitted: {hv} -> {wv} ({direction})"
           )
    head_scope = head_tb.get("scope") or {}
    work_scope = work_tb.get("scope") or {}
    h_wm, w_wm = head_scope.get("watermark_files"), work_scope.get("watermark_files")
    if isinstance(h_wm, int) and isinstance(w_wm, int) and w_wm < h_wm:
        reasons.append(f"scope watermark lowered uncommitted: {h_wm} -> {w_wm}")
    h_list = set(str(x) for x in (head_scope.get("file_list") or []))
    w_list = set(str(x) for x in (work_scope.get("file_list") or []))
    dropped = sorted(h_list - w_list)
    if dropped:
        reasons.append(
            f"{len(dropped)} file(s) removed from the committed baseline file_list "
            f"uncommitted (e.g. {dropped[:5]})"
       )
    if head_scope.get("config_hash") is not None and work_scope.get("config_hash") is None:
        reasons.append("config_hash cleared uncommitted — that disarms the exit-22 config lock")
    if head_scope.get("tool_version") is not None and work_scope.get("tool_version") is None:
        reasons.append("tool_version cleared uncommitted — that disarms the exit-23 version contract")
    work_contract = work_tb.get("contract") if isinstance(work_tb.get("contract"), dict) else {}
    contract_delta = contract_diff(head_contract, work_contract)
    if contract_delta:
        reasons.append("catalog contract lock re-recorded uncommitted: " + "; ".join(contract_delta))
    return reasons, True


def committed_review_times(project_root, log_path, metric_key: str) -> list:
    """Timestamps of `event: kaizen-review` entries for `metric_key` that are
    present in the COMMITTED log at HEAD (see committed_log_text)."""
    text, ok = committed_log_text(project_root, log_path)
    if not ok or not text:
        return []
    out = []
    for e in parse_rebaseline_log(text):
        if e.get("tool_metric") != metric_key or e.get("event") != "kaizen-review":
            continue
        dt = _parse_ts(e.get("timestamp", ""))
        if dt is not None:
            out.append(dt)
    return out


def _log_entry_key(e: dict) -> tuple:
    """Identity of one log entry for de-duplication across the committed and the
    working-tree copies of the same append-only file.

    Keyed on the FULL parsed entry, not just (timestamp, tool_metric, direction,
    event): `rebaseline.py` stamps timestamps at second resolution, so two
    genuinely distinct down-waivers on the same metric within the same second
    collapsed into one. That under-counts accrual and can keep the `>= 2` decay
    trip from firing — i.e. it silently resets the one control that stops a metric
    being waived indefinitely. De-duplication of true committed/working-tree
    copies still works, because those copies are identical in every field.
    """
    return tuple(sorted((str(k), str(v)) for k, v in e.items()))


def decay_evidence(project_root, log_path, working_text: str, metric_key: str):
    """Return (accrual_entries, committed_reviews, git_ok) — the AUTHENTICATED
    decay evidence for `metric_key`. This is THE repeat blocker's fix (QA Iter5).

    Iteration 4 authenticated decay CLEARING against git HEAD and left decay
    ACCRUAL being parsed from the working-tree file, so the ratchet could still be
    reset — from the other side. Reviewer reproduction: a COMMITTED log with 2
    in-window down-waivers ⇒ exit 26 DECAYED; then `: > _bmad/rebaseline-log.md`
    (uncommitted, ` M` in git status) ⇒ exit 0 PASS. Blocking the forged APPEND
    while leaving the DELETION free is not a fix.

    The rule is symmetric and monotone, and it is the same rule on both sides:
      * ACCRUAL  = the UNION of the entries committed at HEAD and the entries in
        the working tree, de-duplicated. The working tree may only ADD waivers
        (adding one is strictly stricter, so a forged append hurts only the
        forger); it can never REMOVE one, because truncating or rewriting the file
        cannot delete what git already has.
      * CLEARING = committed at HEAD only (Iter4 H3), unchanged.
    git unavailable ⇒ committed evidence is empty, so accrual degrades to the
    working tree (status quo, never weaker than before) and NOTHING clears."""
    committed_text, git_ok = committed_file_text(project_root, log_path)
    merged: list[dict] = []
    seen: set = set()
    for e in parse_rebaseline_log(committed_text or "") + parse_rebaseline_log(working_text or ""):
        k = _log_entry_key(e)
        if k in seen:
            continue
        seen.add(k)
        merged.append(e)
    reviews = []
    for e in parse_rebaseline_log(committed_text or ""):
        if e.get("tool_metric") != metric_key or e.get("event") != "kaizen-review":
            continue
        dt = _parse_ts(e.get("timestamp", ""))
        if dt is not None:
            reviews.append(dt)
    return merged, reviews, git_ok


def decay_state_authenticated(
    project_root, log_path, working_text: str, metric_key: str, window_days: int
):
    """decay_evidence + decay_state in ONE call, so no consumer can accidentally
    authenticate half of it. Returns (count, decayed, committed_reviews, git_ok)."""
    entries, reviews, git_ok = decay_evidence(project_root, log_path, working_text, metric_key)
    count, decayed = decay_state(
        entries, metric_key, window_days=window_days, committed_reviews=reviews
   )
    return count, decayed, reviews, git_ok


def decay_state(
    entries: list[dict],
    metric_key: str,
    *,
    now: datetime | None = None,
    window_days: int = 90,
    committed_reviews: list,
) -> tuple[int, bool]:
    """Return (down_waiver_count_in_window, decayed). A metric is DECAYED when it
    accrues >=2 down-waivers within the rolling window with no later kaizen-review
    clearing it. `metric_key` is the `<tool>:<metric>` heading token.

    CLEARING AUTHENTICATION (QA Iter4 H3): `committed_reviews` is the list of
    datetimes from the log AS COMMITTED at HEAD (see committed_review_times); ONLY
    those clear decay, and `event: kaizen-review` lines found in the working-tree
    log are IGNORED. The parameter is REQUIRED (QA Iter5 LOW removed the
    `committed_reviews=None` legacy branch, which had no caller and quietly
    restored the forgeable in-text behaviour for anyone who forgot the argument);
    pass `[]` to mean "nothing clears".

    Prefer decay_state_authenticated(), which also authenticates ACCRUAL — this
    function trusts whatever `entries` it is handed."""
    if committed_reviews is None:
        raise TypeError("decay_state: committed_reviews is required (pass [] for 'nothing clears')")
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    relevant = []
    for e in entries:
        if e.get("tool_metric") != metric_key:
            continue
        dt = _parse_ts(e.get("timestamp", ""))
        if dt is None or dt < cutoff:
            continue
        relevant.append((dt, e))
    # Authenticated clearing: drop in-text review claims, inject committed ones.
    relevant = [(dt, e) for dt, e in relevant if e.get("event") != "kaizen-review"]
    for dt in committed_reviews:
        if dt >= cutoff:
            relevant.append((dt, {"event": "kaizen-review", "tool_metric": metric_key}))
    relevant.sort(key=lambda x: x[0])
    count = 0
    for dt, e in relevant:
        if e.get("event") == "kaizen-review":
            count = 0
            continue
        if is_down_waiver(e.get("direction", "")):
            count += 1
    decayed = count >= 2
    return count, decayed
