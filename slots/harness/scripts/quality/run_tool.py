#!/usr/bin/env python3
"""run_tool.py — exec-style gate runner + catalog schema validator.

Design decision (DAR): the execution-trust boundary lives in its OWN script,
SEPARATE from the read-only comparator (ratchet_check.py). Rationale — the
comparator must be a pure, side-effect-free verdict producer (no subprocess, no
lock, trivially auditable "no LLM, no shell in the verdict path"); the runner is
where the dangerous bit lives (spawning project-resident tools). Keeping them
apart means the schema/argv/allowlist hardening and the metric comparison never
share a mutation surface.

Two modes:
  1. RUN (default): resolve a catalog/extension tool's argv template, validate it
     (no shell metacharacters, allowlisted binary, placeholder paths inside the
     project root), execute it exec-style with a MINIMAL env, capture its output
     via the entry's DECLARED OUTPUT CHANNEL, and write a scope sidecar
     (`<out>.scope.json`) recording the MEASURED file set for the comparator's
     denominator ratchet.
  2. VALIDATE (`--validate <catalog-or-extension.yaml>`): schema-validate EVERY
     entry (argv arrays only, allowlisted binaries, a producible output channel,
     a declared measured-file scope, >=1 gaming_vector with a countermeasure) and
     exit non-zero if any entry is refused. This is the suggestibility/trust gate
     — an entry that fails here is never suggestible.

TRUST IS PROVENANCE, NEVER SELF-DECLARED (QA Iter4 H1). An entry's trust level is
decided by WHICH FILE it came from: this module's own shipped catalog ⇒ `module`
(absolute binaries allowed — reviewed code); anything else, including the
loop-writable `_bmad/quality-tools.yaml` extension ⇒ `project` (project-relative
allowlisted binaries only). A `trust:` key inside an entry is itself a refusal —
otherwise an LLM-authored extension could grant itself module privileges.

OUTPUT CHANNELS (QA Iter4 B1). Every entry declares `output: file|stdout|directory`:
`file` ⇒ the tool writes `{out}` itself; `stdout` ⇒ this runner captures the tool's
stdout into `{out}` (the four shipped entries that emit JSON on stdout used to have
no `{out}` at all and therefore exited 32 on every run); `directory` ⇒ `{out}` names
a report DIRECTORY and the tool drops `output_file:` inside it (jscpd), which the
runner then moves to the real output path. Schema validation refuses any entry whose
channel and argv disagree, so a never-measurable gate cannot ship again.

Exit-code classes (distinct, documented):
  0   OK — tool ran and produced output (the comparator judges PASS/FAIL).
  2   usage / IO.
  27  INCONCLUSIVE — dual-lane runtime BUDGET exceeded (loud, never a silent
      pass; the lane verdict is inconclusive, defer to the full lane).
  28  SCHEMA REFUSAL — an argv item has shell metacharacters, a non-allowlisted
      binary, or an entry has no gaming-vector countermeasure.
  29  PATH ESCAPE — a substituted {src}/{out}/{config} resolved outside the
      project root (refused).
  32  tool produced NO output (crash / wrong invocation / empty stdout on an
      `output: stdout` entry).

Threat model: trusted-repository local dev (see the catalog header). These rules
are defense-in-depth against LLM-authored config/command DRIFT, NOT a sandbox for
untrusted repos.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ratchet_common as rc  # noqa: E402

RC_OK = 0
RC_USAGE = 2
RC_INCONCLUSIVE = 27
RC_SCHEMA_REFUSAL = 28
RC_PATH_ESCAPE = 29
RC_NO_OUTPUT = 32

# The module catalog + the provenance rule live in ratchet_common so that ALL FOUR
# scripts share one definition (QA Iter5: they were defined here, where only the
# runner could use them, which is why the comparator and the rebaseline hatch
# validated catalog entries at no trust level at all). Re-exported for callers.
MODULE_CATALOG = rc.MODULE_CATALOG
provenance_trust = rc.provenance_trust


def _err(msg: str) -> None:
    sys.stderr.write(f"run_tool.py: {msg}\n")


def _minimal_env() -> dict:
    """Tool-required vars only, no credentials (skeptical S8)."""
    env = {
        # PATCHED (slots): pass the caller's PATH through. The frozen default
        # (/usr/local/bin:...) cannot find node under nvm/fnm/volta. Credential
        # minimality (the actual S8 intent) is preserved: no secret vars pass.
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }
    # Node/Python tools sometimes need these; pass through only if present.
    for k in ("NODE_PATH", "VIRTUAL_ENV"):
        if k in os.environ:
            env[k] = os.environ[k]
    return env


def _inside(project_root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve().relative_to(project_root.resolve())
        return True
    except ValueError:
        return False


def _substitute(argv, project_root, src, out, config):
    """Return (resolved_argv, error). Interpolate ONLY {src}{out}{config}; each
    substituted VALUE must resolve to a path INSIDE the project root.

    The check is on the substituted VALUE, not on the finished argv item (QA Iter4
    LOW): validating `--src=../evil` as a whole path let the escape through,
    because `--src=..` is a literal directory name that normalises to nothing."""
    subs = {"{src}": src, "{out}": out, "{config}": config}
    resolved = []
    for item in argv:
        new = item
        for ph, val in subs.items():
            if ph not in item:
                continue
            if val is None:
                return None, f"argv uses {ph} but no value was provided"
            target = Path(val) if os.path.isabs(val) else project_root / val
            if not _inside(project_root, target):
                return None, f"substituted {ph} value {val!r} escapes the project root"
            new = new.replace(ph, val)
        resolved.append(new)
    return resolved, None


def _resolve_binary(project_root: Path, argv0: str):
    """Resolve + SECURITY-CHECK the binary (QA F4). Returns (path, error).
    A relative allowlisted binary must, AFTER realpath resolution (following
    symlinks), still land INSIDE its allowlisted directory under the project
    root — so `node_modules/.bin/../../../usr/bin/env` and an escaping symlink
    `node_modules/.bin/x -> /usr/bin/env` are both refused. Absolute paths are
    module-catalog-declared (reviewed) and allowed as-is."""
    parts = argv0.replace("\\", "/").split("/")
    if ".." in parts:
        return None, f"binary {argv0!r} contains a `..` segment — refused (traversal)"
    if os.path.isabs(argv0):
        return argv0, None
    for d in rc.ALLOWLIST_REL_DIRS:
        if argv0.startswith(d + "/"):
            # PATCHED (slots): npm/pip .bin entries are symlinks INTO the package
            # tree, so containment against the .bin dir refuses every stock
            # install. The containment that matters is the dependency root
            # (node_modules/, .venv/): in-tree symlinks pass, escapes refused.
            allowed_dir = (project_root / d).resolve().parent
            full = (project_root / argv0)
            real = full.resolve()
            try:
                real.relative_to(allowed_dir)
            except ValueError:
                return None, (
                    f"binary {argv0!r} resolves to {real} which is OUTSIDE its "
                    f"allowlisted dir {allowed_dir} — refused (traversal/escaping symlink)"
               )
            return str(full), None
    return None, f"binary {argv0!r} is not allowlisted"


# Directories never counted in the measured denominator, whatever the extension.
_SCOPE_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".mypy_cache", ".pytest_cache"}


def _write_scope(project_root: Path, out_path: Path, src: str, entry: dict, argv: list) -> None:
    """Record the MEASURED scope for the comparator's denominator ratchet.

    QA Iter4 B2: this used to record EVERY file under {src} via `rglob("*")` with
    no filter, so the denominator could be padded with files the tool never looks
    at — delete 10 real modules, drop in 10 empty `.txt` pads, the count holds and
    the metric collapses. The scope now counts ONLY files matching the entry's
    declared `measures_extensions` (schema-required), skipping vendor/VCS dirs.

    QA Iter4 M4 / Iter5: the sidecar carries a PROVENANCE stamp (who produced it,
    when, from which command, and the sha256 of the output it describes).
    rebaseline.py AND ratchet_check.py both refuse an output that is not bound to
    its sidecar (exit 45) — Iter4 checked it on the write path only, which is why
    the comparator accepted an overwritten output beside an untouched sidecar.
    Scope of the claim, stated honestly: the stamp BINDS an output to the scope
    recorded next to it, so an output edited or swapped after the measurement is
    refused. It is NOT a signature: a hand-authored output plus a hand-authored
    sidecar carrying a matching sha256 is accepted, and nothing inside a
    trusted-repository model can change that."""
    exts = entry.get("measures_extensions") or []
    files = []
    lines = 0
    src_path = (project_root / src) if src and not os.path.isabs(src) else Path(src) if src else project_root
    candidates = []
    if src_path.is_dir():
        for p in sorted(src_path.rglob("*")):
            if not p.is_file():
                continue
            if _SCOPE_SKIP_DIRS & set(p.relative_to(src_path).parts[:-1]):
                continue
            candidates.append(p)
    elif src_path.is_file():
        candidates.append(src_path)
    for p in candidates:
        rel = str(p.relative_to(project_root)) if _inside(project_root, p) else str(p)
        if not rc.measured_files([rel], exts):
            continue
        files.append(rel)
        try:
            lines += len(p.read_text(errors="ignore").splitlines())
        except OSError:
            pass
    commit = None
    try:
        proc = subprocess.run(
            ["git", "-C", str(project_root), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=False,
       )
        if proc.returncode == 0:
            commit = proc.stdout.strip()
    except OSError:
        pass
    scope = {
        "files": files,
        "lines": lines,
        "git_commit": commit,
        # Self-check: the comparator recomputes this and refuses a sidecar whose
        # hash does not match its own file list (a hand-trimmed sidecar).
        "file_list_hash": rc.file_list_hash(files),
        "measures_extensions": sorted(str(x) for x in exts),
        "provenance": {
            "produced_by": "scripts/quality/run_tool.py",
            "tool": str(entry.get("id")),
            "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z"),
            "command_sha256": hashlib.sha256("\x00".join(str(a) for a in argv).encode()).hexdigest(),
            "output_sha256": rc.sha256_file(out_path),
        },
    }
    sidecar = out_path.with_suffix(out_path.suffix + ".scope.json")
    sidecar.write_text(json.dumps(scope, indent=2, sort_keys=True) + "\n")


def do_validate(path: Path, trust_override: str | None) -> int:
    """Validate every entry at PROVENANCE trust (QA Iter4 H1). `--trust project`
    may TIGHTEN (validate a candidate as if it were an extension); `--trust module`
    may NOT be claimed for a file that is not this module's own catalog — that is
    exactly the privilege escalation the provenance rule exists to stop."""
    trust = provenance_trust(path)
    if trust_override == "project":
        trust = "project"
    elif trust_override == "module" and trust != "module":
        _err(
            f"--trust module refused for {path}: module trust is PROVENANCE-derived "
            f"and belongs only to {MODULE_CATALOG}. Trust is never self-claimed."
       )
        return RC_SCHEMA_REFUSAL
    try:
        catalog = rc.load_catalog(path)
    except Exception as exc:  # noqa: BLE001
        _err(f"cannot load {path}: {exc}")
        return RC_USAGE
    all_errors = []
    for entry in catalog.get("tools", []):
        all_errors += rc.validate_entry(entry, trust)
    result = {"valid": not all_errors, "errors": all_errors, "trust": trust,
              "backend": rc.backend_name()}
    print(json.dumps(result, indent=2, sort_keys=True))
    return RC_OK if not all_errors else RC_SCHEMA_REFUSAL


def do_run(args) -> int:
    project_root = Path(args.project_root).resolve()
    # ONE shared lookup (rc.find_entry) for the runner, the comparator and the
    # rebaseline hatch — trust comes from the FILE the entry came from, never from
    # the entry.
    try:
        entry, trust, _source = rc.find_entry(
            Path(args.catalog), Path(args.extension) if args.extension else None, args.tool
       )
    except Exception as exc:  # noqa: BLE001
        _err(f"catalog unreadable: {exc}")
        return RC_USAGE
    if entry is None:
        _err(f"tool {args.tool!r} not found in catalog/extension")
        return RC_USAGE

    # Schema/argv/allowlist validation BEFORE any exec (skeptical S1).
    errors = rc.validate_entry(entry, trust)
    if errors:
        print(json.dumps({"valid": False, "refused": True, "errors": errors}, indent=2, sort_keys=True))
        return RC_SCHEMA_REFUSAL

    out_path = Path(args.out)
    # Containment for `--out` is enforced HERE, unconditionally — not as a
    # side effect of `_substitute` seeing a literal `{out}` in the entry's argv.
    # The four `output: stdout` entries (knip/shellcheck/ruff/radon) never name
    # `{out}` in their command_template, so they skipped the check entirely while
    # `out_path.write_text(...)`/`unlink()` below still act on the given path.
    if not _inside(project_root, out_path if out_path.is_absolute() else project_root / out_path):
        _err(f"--out {args.out!r} resolves outside the project root {project_root} — refused")
        return RC_PATH_ESCAPE
    channel = str(entry.get("output", "file"))
    # `{config}` is WIRED (QA Iter4 M7): it defaults to the entry's own
    # `config_owner` — the file the baseline hash-locks — so the runner actually
    # points the tool at the config whose integrity it ratchets. `--config`
    # overrides for ad-hoc/extension use.
    config_value = args.config or (str(entry["config_owner"]) if entry.get("config_owner") else None)
    # For `output: directory` the tool is handed a REPORT DIR; the real output file
    # is moved out of it afterwards.
    report_dir = out_path.with_suffix(out_path.suffix + ".d") if channel == "directory" else None
    out_substitution = str(report_dir) if report_dir is not None else args.out
    resolved, err = _substitute(entry["command"], project_root, args.src, out_substitution, config_value)
    if err:
        _err(err)
        return RC_PATH_ESCAPE
    bin_path, bin_err = _resolve_binary(project_root, entry["command"][0])
    if bin_err:
        _err(bin_err)
        return RC_PATH_ESCAPE
    resolved[0] = bin_path

    # Dual-lane runtime budget (skeptical R1(d) / AC-D).
    budget = None
    if args.budget_seconds is not None:
        budget = args.budget_seconds
    elif args.lane == "fast":
        budget = entry.get("budget_fast_seconds")
    elif args.lane == "full":
        budget = entry.get("budget_full_seconds")
    # Behaviour on budget exceed is READ from the catalog (QA F6 — single source of
    # truth; the field is not decorative). Legal values are rc.ON_BUDGET_VALUES
    # (`inconclusive` | `defer-full`); `pass` is refused at schema time, so every
    # legal value maps to exit 27 and a non-PASS verdict.
    on_budget = str(entry.get("on_budget_exceeded", "inconclusive"))
    if budget is None:
        # An entry that declares no lane budget must still not be able to hang the
        # runner indefinitely — the timeout below is the only thing that bounds an
        # external tool, and `timeout=None` removes it.
        budget = rc.DEFAULT_BUDGET_SECONDS

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sidecar_path = out_path.with_suffix(out_path.suffix + ".scope.json")
    # CLEAR the target BEFORE the tool runs (QA Iter5 MEDIUM — reachable by
    # accident, not only adversarially). The runner used to leave a previous run's
    # `{out}` in place: a tool that exits non-zero and writes nothing then produced
    # verdict RAN / exit 0, and `_write_scope` stamped a FRESH provenance block over
    # the STALE bytes — laundering an old measurement past the exit-45 binding on
    # both the write and (since Iter5) the read path. With the target cleared, the
    # same run is exit 32 NO_OUTPUT, which is what it always was.
    for stale in (out_path, sidecar_path):
        try:
            stale.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            _err(f"cannot clear stale {stale}: {exc}")
            return RC_USAGE
    if report_dir is not None:
        shutil.rmtree(report_dir, ignore_errors=True)
        report_dir.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            resolved,
            cwd=str(project_root),
            env=_minimal_env(),
            capture_output=True,
            text=True,
            timeout=budget,
            check=False,
       )
    except subprocess.TimeoutExpired:
        # `pass` is not a legal on_budget_exceeded value (schema-refused), so this
        # is always a non-PASS verdict on a distinct exit — never a silent pass.
        print(json.dumps({
            "verdict": "INCONCLUSIVE" if on_budget == "inconclusive" else "DEFER_FULL",
            "tool": args.tool,
            "lane": args.lane,
            "budget_seconds": budget,
            "on_budget_exceeded": on_budget,
            "message": (
                f"runtime budget {budget}s exceeded for {args.tool} — lane verdict "
                f"{on_budget} (loud, never a silent pass); defer to the full "
                "lane with a recorded note"
           ),
        }, indent=2, sort_keys=True))
        return RC_INCONCLUSIVE
    except FileNotFoundError:
        _err(f"binary not found: {resolved[0]} (install: {entry.get('install_hint')})")
        return RC_NO_OUTPUT

    # ── the tool's exit STATUS is acted on, not merely recorded (QA Iter5) ──
    # A non-zero rc is NOT itself a failure — most of these tools exit 1 when they
    # FIND something (eslint, ruff, shellcheck, jscpd over threshold), which is
    # exactly the run we want to measure. A run killed by a SIGNAL is different: it
    # died mid-write, so whatever is at {out} is a torn or partial report and must
    # never become a measurement.
    if proc.returncode < 0:
        _err(f"tool {args.tool} was killed by signal {-proc.returncode} — refusing to treat "
             f"a partial report as a measurement\n{proc.stderr[-500:]}")
        return RC_NO_OUTPUT

    # ── collect the output via the DECLARED channel (QA Iter4 B1) ──
    if channel == "stdout":
        if not proc.stdout.strip():
            _err(f"tool {args.tool} declares `output: stdout` but printed nothing "
                 f"(rc={proc.returncode})\n{proc.stderr[-500:]}")
            return RC_NO_OUTPUT
        out_path.write_text(proc.stdout)
    elif channel == "directory":
        produced = report_dir / str(entry.get("output_file"))
        if not produced.is_file():
            _err(f"tool {args.tool} declares `output: directory` but left no "
                 f"{entry.get('output_file')} in {report_dir} (rc={proc.returncode})\n"
                 f"{proc.stderr[-500:]}")
            return RC_NO_OUTPUT
        shutil.move(str(produced), str(out_path))
        shutil.rmtree(report_dir, ignore_errors=True)

    if not out_path.is_file():
        _err(f"tool produced no output at {out_path} (rc={proc.returncode})\n{proc.stderr[-500:]}")
        return RC_NO_OUTPUT

    _write_scope(project_root, out_path, args.src, entry, resolved)
    print(json.dumps({
        "verdict": "RAN",
        "tool": args.tool,
        "trust": trust,
        "output_channel": channel,
        "tool_rc": proc.returncode,
        # Surfaced deliberately: a non-zero rc is normal for "findings exist", but
        # the caller (doctor, Q3B activation) should be able to SEE it rather than
        # having to dig it out of tool_rc.
        "tool_exit_nonzero": proc.returncode != 0,
        "output": str(out_path),
        "scope_sidecar": str(sidecar_path),
        "message": "tool ran — run ratchet_check.py on the output for the PASS/FAIL verdict",
    }, indent=2, sort_keys=True))
    return RC_OK


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Exec-style quality-gate runner + schema validator.")
    ap.add_argument("--validate", metavar="CATALOG", help="validate every entry in a catalog/extension file and exit")
    ap.add_argument("--trust", choices=["module", "project"], default=None,
                    help="TIGHTEN validation to project trust (`module` is provenance-only and refused for other files)")
    ap.add_argument("--tool", help="catalog tool id to run")
    ap.add_argument("--catalog", default=str(MODULE_CATALOG))
    ap.add_argument("--extension", default=None, help="project extension _bmad/quality-tools.yaml")
    ap.add_argument("--project-root", default=os.getcwd())
    ap.add_argument("--src", default=None)
    ap.add_argument("--out", default=None,
                    help="measurement output path (default: <scratch_dir>/<tool>.json, "
                         "i.e. the gitignored _bmad-output/quality/ scratch area)")
    ap.add_argument("--config", default=None)
    ap.add_argument("--lane", choices=["fast", "full"], default="fast")
    ap.add_argument("--budget-seconds", type=float, default=None)
    args = ap.parse_args(argv)

    if args.validate:
        return do_validate(Path(args.validate), args.trust)
    if not args.tool:
        ap.error("RUN mode requires --tool")
    if not args.out:
        # Default into the gitignored scratch area the repo/init .gitignore
        # already reserves for tool outputs + scope sidecars (they are
        # regenerable; the COMMITTED signal is the baseline + rebaseline log).
        qc = rc.load_quality_config(Path(args.project_root) / "_bmad" / "harness.yaml")
        args.out = str(Path(qc["scratch_dir"]) / f"{args.tool}.json")
    return do_run(args)


if __name__ == "__main__":
    raise SystemExit(main())
