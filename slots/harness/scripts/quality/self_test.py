#!/usr/bin/env python3
"""self_test.py — activation contract for quality gates (kaizen precedent).

"A gate that cannot fail is never activated." (AC-9)

THREE independent checks per catalog entry. All three must pass or the entry is
reported NOT ACTIVATABLE:

  1. SCHEMA / SEMANTIC SANITY — the entry passes full schema validation at module
     provenance, its `direction` agrees with its independently-declared
     `metric_kind` (QA Iter4 H6: `direction` alone is a single unchecked switch
     that decides what "better" means — flipping it turned a regression into a
     tighten-proposal and every test still passed), and each pinned per-major
     sample's `metric_extract` resolves to a number.
  2. PRODUCIBILITY — the entry's OWN argv is executed end-to-end through
     `run_tool.py` against a mock binary that honours the entry's DECLARED OUTPUT
     CHANNEL (`file` / `stdout` / `directory`). The mock asserts the interpolated
     `{src}` / `{out}` / `{config}` values really reached its argv, then emits the
     pinned sample through that channel. This is the check that would have caught
     QA Iter4 B1: four shipped entries declared a command with no `{out}` while
     their tool printed JSON on stdout, so the runner exited 32 NO_OUTPUT on every
     run and those gates could never produce a measurement at all — while this
     self-test happily certified them "fail-then-pass proven".
  3. FAIL-THEN-PASS — a planted VIOLATION (a metric worse than baseline: a
     duplicated block ⇒ higher duplication_pct, an unused export ⇒ higher
     dead_code_files, a surviving mutant ⇒ lower mutation_score) must FAIL the
     comparator (exit 20), and a clean measurement must PASS (exit 0).

WHAT THIS DOES *NOT* COVER (honest scope — do not read more into a green run):
  * It does not install or execute the REAL jscpd/stryker/eslint/knip/shellcheck/
    ruff/radon. Check 2 substitutes a mock for argv[0], so it proves the entry's
    ARGV SHAPE, placeholder wiring and output channel — not that the real tool
    accepts those flags or that the pinned sample matches the installed version's
    output. Q3B ACTIVATION re-runs this contract against the installed tools
    before any gate goes live; that is where "these flags are real" is proven.
  * Because argv[0] is mocked, a catalog-declared ABSOLUTE binary path (shellcheck)
    is not resolved here.
  * It does not prove the metric MEANS what the entry claims (that duplication_pct
    really is duplication) — only that the number's polarity is internally
    consistent (check 1) and that it flows end-to-end (checks 2 and 3).

Exit: 0 ⇒ every tested entry passed all three checks; non-zero ⇒ at least one
did not (the report names the entry and the failing check).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ratchet_common as rc  # noqa: E402

_HERE = Path(__file__).resolve().parent
_CHECK = str(_HERE / "ratchet_check.py")
_RUN_TOOL = str(_HERE / "run_tool.py")
_SAMPLES = _HERE.parents[1] / "assets" / "quality-samples"


def _build(steps, leaf):
    if not steps:
        return leaf
    kind = steps[0][0]
    rest = steps[1:]
    if kind == "key":
        return {steps[0][1]: _build(rest, leaf)}
    if kind == "index":
        return [None] * steps[0][1] + [_build(rest, leaf)]
    if kind == "wild":
        return [_build(rest, leaf)]
    if kind == "values":
        return {"synthetic.src": _build(rest, leaf)}
    raise ValueError(f"bad step {steps[0]!r}")


def synthesize_output(metric_extract: str, value):
    """Invert the extractor grammar: return a JSON doc whose metric_extract
    resolves to `value`."""
    steps, pipe = rc.parse_extract(metric_extract)
    if pipe in ("length", "count"):
        leaf = [0] * int(value)
    elif pipe in ("avg", "max"):
        # A single selected leaf: mean and max of a one-element selection are
        # both that element, so the synthesized doc extracts back to `value`.
        leaf = value
    else:  # sum or no pipe
        leaf = value
    return _build(steps, leaf)


# ─── check 1: schema / semantic sanity ───────────────────────────────────────
def check_semantics(entry: dict, samples_dir: Path) -> list[str]:
    errors = list(rc.validate_entry(entry, "module"))
    kind = entry.get("metric_kind")
    expected = rc.METRIC_KIND_DIRECTION.get(str(kind))
    if expected and entry.get("direction") != expected:
        errors.append(
            f"direction {entry.get('direction')!r} contradicts metric_kind {kind!r} "
            f"(expected {expected})"
       )
    tid = str(entry.get("id"))
    found = sorted(glob.glob(str(samples_dir / tid / "*.json")))
    if not found:
        errors.append(f"no pinned output sample at {samples_dir}/{tid}/<major>.json")
    for s in found:
        major = os.path.splitext(os.path.basename(s))[0]
        if not major.isdigit():
            errors.append(f"pinned sample {s} is not named <major>.json")
            continue
        try:
            value = rc.extract_metric(json.loads(Path(s).read_text()), str(entry.get("metric_extract")))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"metric_extract does not resolve against pinned sample {s}: {exc}")
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(f"pinned sample {s} yields {value!r}, not a number")
    return errors


# ─── check 2: producibility (the entry's own argv, end-to-end) ───────────────
_MOCK = """#!/bin/sh
# Mock quality tool generated by self_test.py. It asserts that the interpolated
# placeholder values REALLY reached its argv, then emits the pinned sample through
# the entry's DECLARED output channel.
set -e
for expect in %(EXPECT)s; do
  found=0
  for a in "$@"; do
    case "$a" in *"$expect"*) found=1 ;; esac
  done
  [ "$found" = 1 ] || { echo "MOCK: expected value '$expect' never reached argv: $*" >&2; exit 66; }
done
case "%(CHANNEL)s" in
  stdout) cat '%(PAYLOAD)s' ;;
  file)   cp '%(PAYLOAD)s' '%(OUT)s' ;;
  directory) mkdir -p '%(DIR)s'; cp '%(PAYLOAD)s' '%(DIR)s/%(OUTFILE)s' ;;
esac
"""


def _scalar(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(str(v))


def _emit_catalog(entry: dict) -> str:
    """Serialise ONE tool entry as block YAML in the shipped catalog's shape.
    Deliberately hand-rolled: pyyaml is optional here, and the output must parse
    under the stdlib-only yamlite fallback too."""
    lines = ["schema_version: 1", "tools:"]
    first = True
    for key, value in entry.items():
        prefix = "  - " if first else "    "
        first = False
        if isinstance(value, list) and value and all(isinstance(x, dict) for x in value):
            lines.append(f"{prefix}{key}:")
            for item in value:
                sub = True
                for k2, v2 in item.items():
                    lines.append(("      - " if sub else "        ") + f"{k2}: {_scalar(v2)}")
                    sub = False
        elif isinstance(value, list):
            lines.append(f"{prefix}{key}: [" + ", ".join(_scalar(x) for x in value) + "]")
        else:
            lines.append(f"{prefix}{key}: {_scalar(value)}")
    return "\n".join(lines) + "\n"


def check_producibility(tmp: Path, entry: dict, samples_dir: Path) -> list[str]:
    tid = str(entry.get("id"))
    channel = str(entry.get("output", "file"))
    samples = sorted(glob.glob(str(samples_dir / tid / "*.json")))
    if not samples:
        return [f"{tid}: cannot test producibility — no pinned sample"]
    root = tmp / f"prod-{tid}"
    (root / "node_modules" / ".bin").mkdir(parents=True, exist_ok=True)
    # DISTINCTIVE src dir name: the mock asserts the INTERPOLATED value reached
    # argv, and a literal "src" would also match the un-substituted "{src}".
    src_rel = "probe-src-dir"
    (root / src_rel).mkdir(parents=True, exist_ok=True)
    # a source file with a suffix the entry claims to measure
    ext = (entry.get("measures_extensions") or [".txt"])[0]
    (root / src_rel / f"probe{ext}").write_text("probe\n")
    payload = root / "payload.json"
    payload.write_text(Path(samples[-1]).read_text())

    out_rel = "out/measure.json"
    out_abs = root / out_rel
    dir_abs = out_abs.with_suffix(out_abs.suffix + ".d")
    config_rel = str(entry.get("config_owner")) if entry.get("config_owner") else None
    if config_rel:
        cfg = root / config_rel
        cfg.parent.mkdir(parents=True, exist_ok=True)
        if not cfg.exists():
            cfg.write_text("{}\n")

    argv = list(entry.get("command") or [])
    expect = []
    if any("{src}" in a for a in argv):
        expect.append(src_rel)
    if channel == "file" and any("{out}" in a for a in argv):
        expect.append(str(out_abs) if os.path.isabs(out_rel) else out_rel)
    if channel == "directory" and any("{out}" in a for a in argv):
        expect.append(str(dir_abs.relative_to(root)) if not os.path.isabs(out_rel) else str(dir_abs))
    if config_rel and any("{config}" in a for a in argv):
        expect.append(config_rel)

    mock_rel = f"node_modules/.bin/mock-{tid}"
    mock = root / mock_rel
    mock.write_text(_MOCK % {
        "EXPECT": " ".join(f"'{e}'" for e in expect) if expect else "",
        "CHANNEL": channel,
        "PAYLOAD": str(payload),
        "OUT": out_rel,
        "DIR": str(dir_abs.relative_to(root)),
        "OUTFILE": str(entry.get("output_file") or "report.json"),
    })
    mock.chmod(0o755)

    # A single-entry catalog that is the REAL entry with argv[0] mocked. Emitted
    # as BLOCK YAML in the shipped catalog's own shape — NOT as JSON: pyyaml
    # accepts JSON as YAML but the stdlib-only yamlite fallback does not, and this
    # self-test must behave identically on both backends.
    probe = dict(entry)
    probe["command"] = [mock_rel] + argv[1:]
    cat_path = root / "probe-catalog.yaml"
    cat_path.write_text(_emit_catalog(probe))

    proc = subprocess.run(
        [sys.executable, _RUN_TOOL, "--tool", tid, "--catalog", str(cat_path),
         "--project-root", str(root), "--src", src_rel, "--out", out_rel],
        capture_output=True, text=True, cwd=str(root), env=os.environ.copy(),
   )
    if proc.returncode != 0:
        return [f"{tid}: declared output channel {channel!r} produced NO measurement "
                f"(run_tool exit {proc.returncode}): {(proc.stderr or proc.stdout).strip()[:300]}"]
    if not out_abs.is_file():
        return [f"{tid}: run_tool reported success but wrote no output at {out_abs}"]
    try:
        rc.extract_metric(json.loads(out_abs.read_text()), str(entry.get("metric_extract")))
    except Exception as exc:  # noqa: BLE001
        return [f"{tid}: produced output does not satisfy metric_extract: {exc}"]
    sidecar = out_abs.with_suffix(out_abs.suffix + ".scope.json")
    if not sidecar.is_file():
        return [f"{tid}: no scope sidecar written next to the measurement"]
    return []


# ─── check 3: fail-then-pass through the comparator ──────────────────────────
def _run_check(tmp: Path, tool: str, catalog: str, output: Path, baseline: Path, version: str) -> int:
    proc = subprocess.run(
        [sys.executable, _CHECK, "--tool", tool, "--catalog", catalog,
         "--output", str(output), "--baseline", str(baseline),
         "--project-root", str(tmp), "--tool-version", version,
         "--rebaseline-log", str(tmp / "no-log.md")],
        capture_output=True, text=True, env=os.environ.copy(),
   )
    return proc.returncode


def check_fail_then_pass(tmp: Path, catalog_path: str, entry: dict) -> list[str]:
    tool = entry["id"]
    direction = entry["direction"]
    extract = entry["metric_extract"]
    version = "1.0.0"
    is_count = extract.endswith("|length") or extract.endswith("|sum")
    base_val = 10 if is_count else 5.0
    delta = 5 if is_count else 2.0
    worse = (base_val + delta) if direction == "lower-is-better" else (base_val - delta)
    clean = base_val

    ext = (entry.get("measures_extensions") or [".py"])[0]
    files = [f"src/a{ext}", f"src/b{ext}"]
    # The measured files must EXIST: the comparator refuses a sidecar that lists
    # files which are not on disk (QA Iter5 — a fabricated file list is not a
    # denominator), so this fixture materialises the scope it claims.
    for f in files:
        p = tmp / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("probe\n")
    baseline = {
        "schema_version": 1,
        "tools": {tool: {
            "metric_value": base_val,
            "contract": rc.catalog_contract(entry),
            "scope": {
                "files": len(files), "lines": 100, "file_list": files,
                "file_list_hash": rc.file_list_hash(files),
                "watermark_files": len(files),
                "config_hash": None,  # skip config check — isolate the metric gate
                "tool_version": version, "git_commit": None,
            },
            "measured_at": "2026-07-24T00:00:00+0000",
        }},
    }
    base_path = tmp / f"{tool}.baseline.json"
    base_path.write_text(json.dumps(baseline))

    def _scope(out: Path):
        """A sidecar in the shape run_tool.py writes — including the PROVENANCE
        stamp binding it to this exact output. The comparator verifies that binding
        now (QA Iter5, exit 45), so a sidecar without it is no longer evidence."""
        out.with_suffix(out.suffix + ".scope.json").write_text(json.dumps({
            "files": files, "lines": 100, "git_commit": None,
            "file_list_hash": rc.file_list_hash(files),
            "measures_extensions": sorted(str(x) for x in (entry.get("measures_extensions") or [])),
            "provenance": {
                "produced_by": "scripts/quality/run_tool.py",
                "tool": tool,
                "measured_at": "2026-07-24T00:00:00+0000",
                "command_sha256": "self_test",
                "output_sha256": rc.sha256_file(out),
            },
        }))

    viol = tmp / f"{tool}.violation.json"
    viol.write_text(json.dumps(synthesize_output(extract, worse)))
    _scope(viol)
    rc_viol = _run_check(tmp, tool, catalog_path, viol, base_path, version)

    clean_out = tmp / f"{tool}.clean.json"
    clean_out.write_text(json.dumps(synthesize_output(extract, clean)))
    _scope(clean_out)
    rc_clean = _run_check(tmp, tool, catalog_path, clean_out, base_path, version)

    errors = []
    if rc_viol != 20:
        errors.append(f"planted violation did NOT fail the gate (exit {rc_viol}, expected 20)")
    if rc_clean != 0:
        errors.append(f"clean measurement did NOT pass (exit {rc_clean}, expected 0)")
    return errors


def test_tool(tmp: Path, catalog_path: str, entry: dict, samples_dir: Path) -> tuple[bool, str]:
    tool = str(entry.get("id"))
    problems = []
    for label, errs in (
        ("semantics", check_semantics(entry, samples_dir)),
        ("producibility", check_producibility(tmp, entry, samples_dir)),
        ("fail-then-pass", check_fail_then_pass(tmp, catalog_path, entry)),
   ):
        problems += [f"[{label}] {e}" for e in errs]
    if problems:
        return False, f"{tool}: NOT ACTIVATABLE — " + " | ".join(problems)
    return True, (f"{tool}: activatable — semantics OK (direction agrees with "
                  f"metric_kind, pinned samples extract), output channel "
                  f"{entry.get('output', 'file')!r} produces a measurement, "
                  "violation⇒20 / clean⇒0")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Activation self-test for quality gates.")
    default_catalog = str(Path(__file__).resolve().parents[2] / "assets" / "quality-tool-catalog.yaml")
    ap.add_argument("--catalog", default=default_catalog)
    ap.add_argument("--samples", default=str(_SAMPLES), help="pinned tool-output samples dir")
    ap.add_argument("--stack", default=None, help="only test tools for this stack")
    ap.add_argument("--tool", default=None, help="only test this tool id")
    args = ap.parse_args(argv)

    catalog = rc.load_catalog(Path(args.catalog))
    tools = catalog.get("tools", [])
    samples_dir = Path(args.samples)
    results, ok_all, tested = [], True, 0
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for entry in tools:
            if args.tool and entry.get("id") != args.tool:
                continue
            if args.stack and args.stack not in (entry.get("stacks") or []):
                continue
            ok, msg = test_tool(tmp, args.catalog, entry, samples_dir)
            results.append(msg)
            tested += 1
            ok_all = ok_all and ok
    if tested == 0:
        print(json.dumps({"ok": False, "results": ["no catalog entries matched — nothing was proven"],
                          "backend": rc.backend_name()}, indent=2))
        return 1
    print(json.dumps({"ok": ok_all, "tested": tested, "results": results,
                      "backend": rc.backend_name()}, indent=2))
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
