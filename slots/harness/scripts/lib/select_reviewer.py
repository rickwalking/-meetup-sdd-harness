#!/usr/bin/env python3
"""select_reviewer.py — write the user-level reviewer selection.

Writes ``$XDG_CONFIG_HOME/slots-harness/reviewers.yaml`` (default
``~/.config/slots-harness/reviewers.yaml``) — deliberately OUTSIDE the module
rsync mirror (``~/.bmad-global/slots-harness/``), which is synced with
``rsync -a --delete``: any file there that is not in the git source tree is
deleted on every install/sync before a "skip if present" check could run. The
user config therefore lives in XDG user-config, never touched by module sync
(BLOCKER fix, R3 in the plan).

Keys written (the ONLY keys — R6 ownership lock):
  reviewers            ordered list of catalog ids (primary first, then fallback)
  opencode_model       funded route pin (default opencode-go/glm-5.2)
  seeded_noninteractive present+true only when seeded non-interactively

NEVER writes an ``enabled`` key. ``external_review.enabled`` lives ONLY in the
project ``_bmad/harness.yaml`` and is the SOLE opt-in switch; selecting CLIs
never auto-enables external review.

Modes:
  (interactive, default)  prompt for primary + fallback order + opencode model.
  --non-interactive       seed from catalog defaults; primary = first detected
                          CLI in priority order; zero detections => reviewers: []
                          + seeded_noninteractive: true. Never blocks on stdin.
                          (Also triggered by env SLOTS_NONINTERACTIVE=1.)
  --reconfigure           force a re-run even if reviewers.yaml exists.

Idempotence (R8-1): without --reconfigure, if reviewers.yaml already exists this
exits 0 and leaves the file byte-for-byte untouched (install never overwrites).

The catalog default opencode model carries the funded-route pin; do NOT
use opencode/glm-5.2 (the Zen route — "Insufficient balance").
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

# CLIs that expose a deterministic model-listing subcommand (--menu-json live
# probe). Only these are probed; any other id degrades to the static
# `known_models` list. Probe FAILURE always degrades silently to static.
_MODEL_PROBE_CMD = {
    "opencode": ["models"],
}

# pyyaml is NOT guaranteed (install.sh contract is bash+git+python3+rsync only).
# Prefer it when present; otherwise fall back to the stdlib-only yamlite loader
# shipped alongside this script. Only READING needs yaml — reviewers.yaml is
# WRITTEN by a manual, deterministic formatter (byte-stable regardless of which
# loader is available), see write_config.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover - exercised on clean (no-pyyaml) machines
    import yamlite as yaml  # provides safe_load

DEFAULT_OPENCODE_MODEL = "opencode-go/glm-5.2"


def lib_dir() -> Path:
    return Path(__file__).resolve().parent


def bmad_global_home() -> Path:
    return Path(os.environ.get("BMAD_GLOBAL_HOME", str(Path.home() / ".bmad-global")))


def config_path() -> Path:
    """User-level reviewers.yaml path (XDG honored, outside the rsync mirror)."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "slots-harness" / "reviewers.yaml"


def catalog_path() -> Path | None:
    override = os.environ.get("EXT_CATALOG")
    if override and Path(override).is_file():
        return Path(override)
    rel = lib_dir() / ".." / ".." / "assets" / "reviewer-catalog.yaml"
    if rel.is_file():
        return rel.resolve()
    fallback = bmad_global_home() / "slots-harness" / "assets" / "reviewer-catalog.yaml"
    if fallback.is_file():
        return fallback
    return None


def load_catalog() -> list[dict]:
    cat = catalog_path()
    if not cat:
        return []
    try:
        data = yaml.safe_load(cat.read_text()) or {}
    except Exception:
        return []
    return list(data.get("reviewers") or [])


def catalog_opencode_default(catalog: list[dict]) -> str:
    for e in catalog:
        if e.get("id") == "opencode":
            return e.get("default_model") or DEFAULT_OPENCODE_MODEL
    return DEFAULT_OPENCODE_MODEL


def detect_reviewers() -> list[dict]:
    """Run detect_reviewers.sh and parse its TSV into ordered dicts.

    Falls back to an in-process probe if the shell script is unavailable.
    """
    script = lib_dir() / "detect_reviewers.sh"
    rows: list[dict] = []
    if script.is_file():
        try:
            out = subprocess.run(
                ["bash", str(script)],
                capture_output=True,
                text=True,
                env=os.environ.copy(),
           )
            # A non-zero rc means detection itself FAILED (e.g. the catalog could
            # not be resolved), NOT "zero CLIs installed" (rc 0 + empty stdout).
            # Distinguish them: on failure, fall through to the in-process catalog
            # probe rather than mistaking a broken detect for a bare machine and
            # writing `reviewers: []`.
            if out.returncode != 0:
                sys.stderr.write(
                    "select_reviewer.py: detect_reviewers.sh failed "
                    f"(rc={out.returncode}: {out.stderr.strip()}) — falling back to "
                    "in-process catalog probe\n"
               )
                raise RuntimeError("detect_reviewers.sh failed")
            for line in out.stdout.splitlines():
                if not line.strip():
                    continue
                parts = line.split("\t")
                if len(parts) < 5:
                    continue
                rows.append(
                    {
                        "id": parts[0],
                        "binary": parts[1],
                        "supports_model_pin": parts[2] == "true",
                        "supports_readonly_sandbox": parts[3] == "true",
                        "print_mode": parts[4],
                    }
               )
            return rows
        except Exception:
            pass
    # Fallback: probe binaries directly from the catalog.
    from shutil import which

    for e in load_catalog():
        if e.get("runnable", True) is False:
            continue
        binary = e.get("binary") or e.get("id")
        if which(binary):
            rows.append({"id": e.get("id"), "binary": binary})
    return rows


def detect_all() -> list[dict]:
    """Run detect_reviewers.sh --all and parse its 7-col diagnostic TSV:
      id  binary  installed  runnable  model_pin  readonly  print_mode
    Unlike detect_reviewers(), this returns EVERY catalog entry (installed or
    not, runnable or not) — the full table the wizard's step-3 picker renders.
    """
    script = lib_dir() / "detect_reviewers.sh"
    rows: list[dict] = []
    if not script.is_file():
        return rows
    out = subprocess.run(
        ["bash", str(script), "--all"],
        capture_output=True,
        text=True,
        env=os.environ.copy(),
   )
    if out.returncode != 0:
        sys.stderr.write(
            "select_reviewer.py: detect_reviewers.sh --all failed "
            f"(rc={out.returncode}: {out.stderr.strip()})\n"
       )
        return rows
    for line in out.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        rows.append(
            {
                "id": parts[0],
                "binary": parts[1],
                "installed": parts[2] == "true",
                "runnable": parts[3] == "true",
                "supports_model_pin": parts[4] == "true",
                "supports_readonly_sandbox": parts[5] == "true",
                "print_mode": parts[6],
            }
       )
    return rows


def _probe_models(cli_id: str, binary: str) -> list[str]:
    """Live-probe a CLI's model list where it supports listing. ANY failure
    (unknown subcommand, non-zero exit, timeout, unparseable output) degrades
    SILENTLY to an empty list — the caller falls back to static known_models."""
    sub = _MODEL_PROBE_CMD.get(cli_id)
    if not sub:
        return []
    try:
        out = subprocess.run(
            [binary, *sub],
            capture_output=True,
            text=True,
            env=os.environ.copy(),
            timeout=10,
       )
    except Exception:
        return []
    if out.returncode != 0:
        return []
    models: list[str] = []
    for line in out.stdout.splitlines():
        tok = line.strip()
        # Conservative: one bare model id per line, no whitespace/banner noise.
        if tok and " " not in tok and "\t" not in tok:
            models.append(tok)
    return models


def emit_menu_json(catalog: list[dict], probe: bool) -> int:
    """--menu-json: the wizard step-3 data source. Emits the detect --all table
    merged with each entry's static `known_models` (+ a live probe when `probe`
    and the CLI supports listing; probe failure degrades silently). No file is
    written and no existing mode changes.

    `any_installed` is the AVAILABILITY signal the wizard keys on for its
    'none available' empty state, and it means **at least one installed AND
    runnable reviewer** — NOT merely a binary on PATH. A non-runnable catalog
    entry (e.g. `claude`, whose recursion footgun makes it `runnable: false`, or
    `aider`) is never selectable, so a machine where the only reviewer binary
    present is a non-runnable one is still "none available". Per-entry `installed`
    markers stay literal for the table render (claude can show installed +
    non-runnable); only the aggregate availability flag is runnable-gated."""
    by_id = {e.get("id"): e for e in catalog}
    rows = detect_all()
    reviewers: list[dict] = []
    any_installed = False
    for r in rows:
        cid = r["id"]
        cat = by_id.get(cid, {})
        known = list(cat.get("known_models") or [])
        probed = _probe_models(cid, r["binary"]) if (probe and r["installed"]) else []
        # Static first, then any live-probed ids not already present (dedup, stable).
        merged = list(known)
        for m in probed:
            if m not in merged:
                merged.append(m)
        # AVAILABILITY = installed AND runnable (a selectable reviewer). A present
        # but non-runnable binary (claude/aider) does NOT make a reviewer available.
        if r["installed"] and r["runnable"]:
            any_installed = True
        reviewers.append(
            {
                "id": cid,
                "label": cat.get("label") or cid,
                "binary": r["binary"],
                "installed": r["installed"],
                "runnable": r["runnable"],
                "supports_model_pin": r["supports_model_pin"],
                "supports_readonly_sandbox": r["supports_readonly_sandbox"],
                "print_mode": r["print_mode"],
                "known_models": known,
                "probed_models": probed,
                "models": merged,
            }
       )
    print(json.dumps({"reviewers": reviewers, "any_installed": any_installed}, indent=2))
    return 0


def write_config(
    path: Path,
    reviewers: list[str],
    opencode_model: str,
    seeded_noninteractive: bool,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict = {
        "reviewers": reviewers,
        "opencode_model": opencode_model,
    }
    if seeded_noninteractive:
        doc["seeded_noninteractive"] = True
    # NOTE: never write an `enabled` key (R6 ownership lock).
    header = (
        "# reviewers.yaml — user-level external-review selection (slots-harness).\n"
        "# Lives OUTSIDE the module rsync mirror; install/sync never overwrite it.\n"
        "# Keys: reviewers (ordered), opencode_model, seeded_noninteractive.\n"
        "# There is deliberately NO `enabled` key here — external_review.enabled\n"
        "# lives ONLY in the project _bmad/harness.yaml (the sole opt-in switch).\n"
        "# Re-run selection with: /harness init --reconfigure-reviewers\n"
   )
    path.write_text(header + _dump_reviewers_yaml(doc))


def _dump_reviewers_yaml(doc: dict) -> str:
    """Deterministic, dependency-free YAML writer for reviewers.yaml.

    Emits the exact block style pyyaml.safe_dump(sort_keys=False,
    default_flow_style=False) produces for this fixed schema, so the seeded file
    is BYTE-IDENTICAL whether or not pyyaml is installed (the "survives re-install
    byte-identical" contract must hold across a mixed fleet). Keys are emitted in
    insertion order: reviewers, opencode_model, [seeded_noninteractive].
    """
    lines: list[str] = []
    reviewers = doc.get("reviewers") or []
    if reviewers:
        lines.append("reviewers:")
        for r in reviewers:
            lines.append(f"- {r}")
    else:
        lines.append("reviewers: []")
    lines.append(f"opencode_model: {doc['opencode_model']}")
    if doc.get("seeded_noninteractive"):
        lines.append("seeded_noninteractive: true")
    return "\n".join(lines) + "\n"


def seed_non_interactive(path: Path, catalog: list[dict]) -> int:
    detected = detect_reviewers()
    opencode_model = catalog_opencode_default(catalog)
    reviewers = [r["id"] for r in detected]
    if not reviewers:
        # Zero detections: empty list + seeded_noninteractive marker, NO enabled.
        write_config(path, [], opencode_model, seeded_noninteractive=True)
        sys.stderr.write(
            "select_reviewer.py: no reviewer CLI detected — seeded empty "
            f"reviewers list at {path}\n"
       )
        return 0
    write_config(path, reviewers, opencode_model, seeded_noninteractive=True)
    sys.stderr.write(
        f"select_reviewer.py: seeded (non-interactive) primary={reviewers[0]} "
        f"fallback={reviewers[1:]} at {path}\n"
   )
    return 0


def _prompt(msg: str, default: str = "") -> str:
    try:
        resp = input(msg).strip()
    except EOFError:
        return default
    return resp or default


def configure_interactive(path: Path, catalog: list[dict]) -> int:
    detected = detect_reviewers()
    opencode_default = catalog_opencode_default(catalog)
    if not detected:
        print(
            "No external-review CLI detected on PATH. Seeding an empty selection.\n"
            "Install one (e.g. codex, opencode, gemini, cursor-agent) and re-run\n"
            "  /harness init --reconfigure-reviewers"
       )
        write_config(path, [], opencode_default, seeded_noninteractive=True)
        return 0

    # Map id -> human label from the catalog (surfaces the catalog `label` field,
    # otherwise unconsumed).
    labels = {e.get("id"): e.get("label") for e in catalog}
    print("Detected external-review CLIs (priority order):")
    for i, r in enumerate(detected, 1):
        caps = []
        if r.get("supports_model_pin"):
            caps.append("model-pin")
        if r.get("supports_readonly_sandbox"):
            caps.append("read-only")
        if r.get("print_mode"):
            caps.append(f"print:{r['print_mode']}")
        label = labels.get(r["id"]) or r["id"]
        print(f"  {i}. {r['id']:<10} {label:<24} ({r.get('binary')})  [{', '.join(caps) or 'basic'}]")

    ids = [r["id"] for r in detected]
    # Primary
    default_primary = ids[0]
    choice = _prompt(
        f"\nPrimary reviewer [{default_primary}]: ", default_primary
   )
    if choice not in ids:
        print(f"  '{choice}' not detected; using {default_primary}")
        choice = default_primary
    primary = choice

    # Fallback order: remaining detected ids, user may reorder or trim.
    remaining = [i for i in ids if i != primary]
    default_fallback = ",".join(remaining)
    fb = _prompt(
        f"Fallback order (comma-separated) [{default_fallback}]: ",
        default_fallback,
   )
    fallback = [x.strip() for x in fb.split(",") if x.strip() in ids and x.strip() != primary]

    reviewers = [primary] + fallback

    opencode_model = opencode_default
    if "opencode" in reviewers:
        opencode_model = _prompt(
            f"opencode model (funded route) [{opencode_default}]: ",
            opencode_default,
       )

    write_config(path, reviewers, opencode_model, seeded_noninteractive=False)
    print(f"\nWrote {path}")
    print(f"  reviewers: {reviewers}")
    print(f"  opencode_model: {opencode_model}")
    print(
        "\nNote: this only SELECTS reviewers. External review stays OFF until you\n"
        "set external_review.enabled: true in the project _bmad/harness.yaml."
   )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Select external-review CLIs (user-level).")
    ap.add_argument(
        "--non-interactive",
        action="store_true",
        help="seed from catalog defaults; never prompt (also via SLOTS_NONINTERACTIVE=1)",
   )
    ap.add_argument(
        "--reconfigure",
        action="store_true",
        help="force a re-run even if reviewers.yaml already exists",
   )
    ap.add_argument(
        "--menu-json",
        action="store_true",
        help="emit the detect --all table + known_models as JSON for the "
        "orchestrator wizard to render (reads only; writes nothing)",
   )
    ap.add_argument(
        "--no-probe",
        action="store_true",
        help="with --menu-json, skip the live model probe (static known_models only)",
   )
    args = ap.parse_args(argv)

    path = config_path()
    catalog = load_catalog()

    # --menu-json is a READ-ONLY data source for the wizard: it never touches
    # reviewers.yaml and never runs the idempotence / seeding paths below.
    if args.menu_json:
        return emit_menu_json(catalog, probe=not args.no_probe)

    non_interactive = args.non_interactive or os.environ.get("SLOTS_NONINTERACTIVE") == "1"

    # Idempotence (R8-1): existing file is left untouched unless --reconfigure.
    if path.exists() and not args.reconfigure:
        sys.stderr.write(
            f"select_reviewer.py: {path} already exists — leaving untouched "
            "(use --reconfigure to overwrite)\n"
       )
        return 0

    if non_interactive:
        return seed_non_interactive(path, catalog)

    # Interactive (also reachable via --reconfigure on a TTY).
    if not sys.stdin.isatty():
        # No TTY and not explicitly non-interactive: fall back to seeding rather
        # than blocking on stdin (defensive; install always passes --non-interactive).
        return seed_non_interactive(path, catalog)
    return configure_interactive(path, catalog)


if __name__ == "__main__":
    raise SystemExit(main())
