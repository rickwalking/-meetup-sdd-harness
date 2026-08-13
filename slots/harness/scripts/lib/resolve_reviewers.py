#!/usr/bin/env python3
"""resolve_reviewers.py — the ONE shared `inherit` resolver (R8-3).

Every consumer that needs the effective reviewer list uses THIS module so
`harness doctor` and every runner (run_external_qa.sh, run_external_kaizen.sh,
run_cold_critic.sh) agree on the same answer.

Resolution contract (locked in the plan, §7 D6 + P0):
  effective reviewers =
     project _bmad/harness.yaml  external_review.reviewers  IF it is an explicit
       list  -> that list REPLACES (not merges) the user-level list;
     otherwise (key absent, or the literal string "inherit") -> the user-level
       ~/.config/slots-harness/reviewers.yaml  ordered list.

  opencode_model always comes from the user-level reviewers.yaml
  (opencode_model), defaulting to opencode-go/glm-5.2 (the funded route — do NOT
  use opencode/glm-5.2, the Zen route, "Insufficient balance").

This resolver reads state only; it never enables external review. Whether review
runs at all is governed by the project's external_review.enabled (not resolved
here — that is the sole opt-in switch, owned by _bmad/harness.yaml).

Output (default): YAML on stdout with keys `reviewers` (ordered list),
`opencode_model`, `source` (user | project-override | none). `--json` for JSON.

Usage:
  resolve_reviewers.py [--project-root DIR] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# pyyaml is NOT guaranteed (install.sh contract). Prefer it; otherwise fall back
# to the stdlib-only yamlite loader shipped alongside this script. `_HAVE_PYYAML`
# selects the dumper for the (non-json) YAML output; loading works either way.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import yaml  # type: ignore

    _HAVE_PYYAML = True
except ImportError:  # pragma: no cover - exercised on clean (no-pyyaml) machines
    import yamlite as yaml  # provides safe_load

    _HAVE_PYYAML = False

DEFAULT_OPENCODE_MODEL = "opencode-go/glm-5.2"


def _dump_yaml(d: dict) -> str:
    """Minimal deterministic YAML emitter for the resolver's flat result dict
    (used only when pyyaml is absent; the --json path is preferred by callers)."""

    def scalar(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if v is None:
            return "null"
        if isinstance(v, (int, float)):
            return str(v)
        s = str(v)
        # `parse_errors` entries embed "<path>: YAML parse error: <exc>", so the
        # raw scalar would emit an ambiguous/invalid mapping in exactly the
        # diagnostic case this output exists for (broken harness.yaml, no pyyaml).
        if s == "" or s.strip() != s or any(ch in s for ch in ':#\n"\\') or s[0] in "-?&*!|>%@`[]{,}":
            escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            return f'"{escaped}"'
        return s

    lines: list[str] = []
    for k, v in d.items():
        if isinstance(v, list):
            if v:
                lines.append(f"{k}:")
                for it in v:
                    lines.append(f"- {scalar(it)}")
            else:
                lines.append(f"{k}: []")
        else:
            lines.append(f"{k}: {scalar(v)}")
    return "\n".join(lines) + "\n"


def user_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "slots-harness" / "reviewers.yaml"


# Parse errors are recorded here (not silently swallowed): a broken project
# harness.yaml must NOT silently bypass a project reviewer pin. The list is
# surfaced in the resolver output as `parse_errors` and warned to stderr.
_PARSE_ERRORS: list[str] = []


def _load_yaml(path: Path) -> dict:
    try:
        return yaml.safe_load(path.read_text()) or {}
    except Exception as exc:  # noqa: BLE001 - want the message, degrade gracefully
        msg = f"{path}: YAML parse error: {exc}"
        _PARSE_ERRORS.append(msg)
        sys.stderr.write(f"resolve_reviewers.py: WARNING — {msg}\n")
        return {}


def load_user_config() -> dict:
    path = user_config_path()
    if not path.exists():
        return {}
    return _load_yaml(path)


def load_project_external_review(project_root: Path) -> dict:
    harness = project_root / "_bmad" / "harness.yaml"
    if not harness.exists():
        return {}
    data = _load_yaml(harness)
    er = data.get("external_review")
    return er if isinstance(er, dict) else {}


def resolve(project_root: Path) -> dict:
    _PARSE_ERRORS.clear()
    user = load_user_config()
    user_reviewers = user.get("reviewers")
    if not isinstance(user_reviewers, list):
        user_reviewers = []
    opencode_model = user.get("opencode_model") or DEFAULT_OPENCODE_MODEL

    er = load_project_external_review(project_root)
    proj_reviewers = er.get("reviewers")

    # Explicit project list REPLACES; "inherit"/absent => user-level list.
    if isinstance(proj_reviewers, list):
        reviewers = list(proj_reviewers)
        source = "project-override"
    elif isinstance(proj_reviewers, str) and proj_reviewers.strip().lower() == "inherit":
        reviewers = list(user_reviewers)
        source = "user"
    elif proj_reviewers is None:
        reviewers = list(user_reviewers)
        source = "user"
    else:
        # Unexpected scalar (e.g. a single id) — treat as a one-element override.
        reviewers = [proj_reviewers]
        source = "project-override"

    if not reviewers:
        source = "none" if source == "user" else source

    return {
        "reviewers": reviewers,
        "opencode_model": opencode_model,
        "source": source,
        "user_config_present": bool(user),
        "parse_errors": list(_PARSE_ERRORS),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Resolve the effective reviewer list (inherit).")
    ap.add_argument(
        "--project-root",
        default=os.getcwd(),
        help="project root containing _bmad/harness.yaml (default: cwd)",
   )
    ap.add_argument("--json", action="store_true", help="emit JSON instead of YAML")
    args = ap.parse_args(argv)

    result = resolve(Path(args.project_root).resolve())
    if args.json:
        print(json.dumps(result, indent=2))
    elif _HAVE_PYYAML:
        print(yaml.safe_dump(result, sort_keys=False, default_flow_style=False), end="")
    else:
        print(_dump_yaml(result), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
