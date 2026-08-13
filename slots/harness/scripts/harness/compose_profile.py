#!/usr/bin/env python3
"""compose_profile.py — deterministic profile composer for the snapshot resolver.

`profiles/node-nest.yaml` is now THIN: `extends: _base` + stack-specific facts.
The engine blocks (tiers, ratchet, loop, dimensions, integrity_patterns,
external_review, orchestration) live in `profiles/_base.yaml`. When
`harness init`/`upgrade-profile` materialize `_bmad/harness.yaml`, they MUST
deep-merge `_base` + the stack profile so the snapshot is STANDALONE-COMPLETE —
if init merely copied the thin stack file and treated `extends:` as provenance,
every engine block would be silently dropped and the loop skills would read a
snapshot with no `loop`/`ratchet`/`orchestration`.

This helper does that merge deterministically (stack wins on conflicts) so the
workflow never has to hand-merge YAML in its head. It emits the composed profile
body on stdout; the harness workflow wraps it with the snapshot header
(`extends:`/`profile_snapshot_version:`/`overrides: {}`).

Merge rules:
  * base is the floor; the stack profile is layered on top.
  * dict + dict            -> deep-merge (recurse).
  * anything else          -> STACK WINS (scalars and lists are replaced whole,
                              never element-merged — a stack `gates:` or
                              `high_risk_areas:` fully replaces the base one).
  * key order              -> base order first, then stack-only keys appended.
  * the top-level `extends:` compose directive is dropped from the OUTPUT (it is
    provenance, re-added by the workflow's snapshot header — not profile data).

Missing-base is a LOUD error, not a silent standalone. `extends:` is composed
ONLY against the SHIPPED profiles dir, where every legitimate base exists — so a
`extends: _bsae` typo must fail (non-zero, naming the missing base) rather than
quietly drop loop/ratchet/orchestration and vanish the up-or-hold-only ratchet.
Behaviors: (a) no `extends:` KEY ⇒ standalone (a legitimately self-contained
profile IS the composition); (b) `extends:` names a present base ⇒ composed;
(c) `extends:` names an ABSENT base ⇒ ERROR (rc=3); (d) `extends:` present but
EMPTY/null ⇒ ERROR (rc=3) — a blank base is not "self-contained"; a key present
signals intent to compose, so `extends: ""`/`extends: null` must fail loud, not
silently drop the engine blocks. The module's own
`_bmad/harness.yaml` (`extends: shell-module`, provenance-only) is a MATERIALIZED
project snapshot — it is NEVER re-composed; `harness doctor` validates it
in place and flags missing engine blocks separately (see the harness workflow).

Usage:
    compose_profile.py --stack node-nest [--profiles-dir DIR] [--base PATH]
    compose_profile.py --stack path/to/profile.yaml
    compose_profile.py --stack node-nest --json      # JSON instead of YAML

pyyaml is preferred; absent it falls back to the stdlib-only yamlite loader (this
file carries its own minimal block-YAML emitter so it needs no external dumper).
Set FORCE_YAMLITE=1 to force the fallback path (the test fixtures use it to
exercise BOTH backends where pyyaml is installed).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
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


# Sentinel to distinguish an ABSENT `extends:` key (legitimately self-contained)
# from one that is PRESENT but empty/null (an author who meant to compose but
# named no base — an error, not a silent standalone).
_MISSING = object()


# ─── deep merge (pure) ──────────────────────────────────────────────────────
def deep_merge(base, override):
    """Return base deep-merged with override. dict+dict recurse; everything else
    (scalars, lists) is replaced by override (STACK WINS). Key order = base order
    first, then override-only keys appended."""
    if isinstance(base, dict) and isinstance(override, dict):
        out: dict = {}
        for k, v in base.items():
            if k in override:
                out[k] = deep_merge(v, override[k])
            else:
                out[k] = v
        for k, v in override.items():
            if k not in base:
                out[k] = v
        return out
    return override


# ─── minimal block-YAML emitter (no external dumper needed) ─────────────────
_UNSAFE = set(":#{}[],&*!|>%@`\"'\\")
_RESERVED = {"true", "false", "null", "~", "yes", "no", "on", "off"}


def _needs_quote(s: str) -> bool:
    if s == "":
        return True
    if s.lower() in _RESERVED:
        return True
    if s[0] in "-?:,[]{}#&*!|>'\"%@` " or s[-1] == " ":
        return True
    if any(c in _UNSAFE for c in s):
        return True
    # looks numeric?
    try:
        float(s)
        return True
    except ValueError:
        pass
    return False


def _emit_scalar(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "null"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if _needs_quote(s):
        esc = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
        return f'"{esc}"'
    return s


def _emit(value, indent: int, lines: list[str]) -> None:
    pad = "  " * indent
    if isinstance(value, dict):
        if not value:
            lines[-1] += " {}"
            return
        for k, v in value.items():
            key = _emit_scalar(k)
            if isinstance(v, dict) and v:
                lines.append(f"{pad}{key}:")
                _emit(v, indent + 1, lines)
            elif isinstance(v, list) and v:
                lines.append(f"{pad}{key}:")
                _emit(v, indent + 1, lines)
            elif isinstance(v, dict):  # empty dict
                lines.append(f"{pad}{key}: {{}}")
            elif isinstance(v, list):  # empty list
                lines.append(f"{pad}{key}: []")
            else:
                lines.append(f"{pad}{key}: {_emit_scalar(v)}")
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item:
                # `- key: val` block: first pair on the dash line, rest indented.
                items = list(item.items())
                first_k, first_v = items[0]
                if isinstance(first_v, (dict, list)) and first_v:
                    lines.append(f"{pad}-")
                    _emit(item, indent + 1, lines)
                else:
                    fv = "{}" if isinstance(first_v, dict) else ("[]" if isinstance(first_v, list) else _emit_scalar(first_v))
                    lines.append(f"{pad}- {_emit_scalar(first_k)}: {fv}")
                    rest = dict(items[1:])
                    if rest:
                        _emit(rest, indent + 1, lines)
            else:
                lines.append(f"{pad}- {_emit_scalar(item)}")


def emit_yaml(data: dict) -> str:
    if not data:
        return "{}\n"
    lines: list[str] = []
    _emit(data, 0, lines)
    return "\n".join(lines) + "\n"


def dump_yaml(data: dict) -> str:
    if _HAVE_PYYAML:
        return yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True)
    return emit_yaml(data)


# ─── I/O ─────────────────────────────────────────────────────────────────────
def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text())
    return data if isinstance(data, dict) else {}


def resolve(stack_arg: str, profiles_dir: Path, base_override: Path | None):
    # Resolve the stack profile path.
    if "/" in stack_arg or stack_arg.endswith(".yaml"):
        stack_path = Path(stack_arg).resolve()
    else:
        stack_path = (profiles_dir / f"{stack_arg}.yaml").resolve()
    if not stack_path.exists():
        sys.stderr.write(f"compose_profile.py: ERROR — stack profile not found: {stack_path}\n")
        raise SystemExit(2)
    stack = _load(stack_path)
    stack_body = {k: v for k, v in stack.items() if k != "extends"}

    # Three DISTINCT behaviors — a missing base is a LOUD error, never a silent
    # standalone (a `extends: _bsae` typo must NOT quietly drop the engine blocks
    # and vanish the up-or-hold-only ratchet):
    #   (a) explicit --base given but absent      -> ERROR
    #   (b) --base given and present              -> composed
    #   (c) `extends:` key ABSENT + no --base      -> standalone (legitimately baseless)
    #   (d) `extends:` present but EMPTY/null      -> ERROR (a blank base is not
    #                                                "self-contained" — key-present
    #                                                signals intent to compose)
    #   (e) `extends:` names an ABSENT file        -> ERROR (names the missing base)
    #   (f) `extends:` names a present file        -> composed
    if base_override is not None:
        base_path = base_override.resolve()
        if not base_path.exists():
            sys.stderr.write(
                f"compose_profile.py: ERROR — explicit --base not found: {base_path}\n"
           )
            raise SystemExit(3)
    else:
        extends = stack.get("extends", _MISSING)
        if extends is _MISSING:
            # (c) genuinely self-contained profile — no `extends:` key at all —
            # the stack IS the composition.
            return stack_body, "standalone"
        # (d) key PRESENT but empty/null/blank is NOT self-contained: the author
        # meant to compose but named nothing. Fail loud (same class as a typo) —
        # `extends: ""` / `extends: null` must not silently drop the engine blocks.
        extends_str = "" if extends is None else str(extends).strip()
        if not extends_str:
            sys.stderr.write(
                "compose_profile.py: ERROR — `extends:` is present but empty/null; "
                "it names no base profile. If the profile is intentionally "
                "self-contained, REMOVE the `extends:` key entirely.\n"
           )
            raise SystemExit(3)
        base_path = (profiles_dir / f"{extends_str}.yaml").resolve()
        if not base_path.exists():
            # (e) `extends:` names a base that is not among the shipped profiles —
            # almost always a typo. Fail loud rather than silently produce a
            # snapshot missing loop/ratchet/orchestration.
            sys.stderr.write(
                f"compose_profile.py: ERROR — `extends: {extends_str}` names a base "
                f"profile that does not exist in {profiles_dir} "
                f"(looked for {base_path.name}). If the profile is intentionally "
                f"self-contained, remove its `extends:` key.\n"
           )
            raise SystemExit(3)

    base = _load(base_path)
    base_body = {k: v for k, v in base.items() if k != "extends"}
    return deep_merge(base_body, stack_body), "composed"


def main(argv: list[str] | None = None) -> int:
    default_profiles = Path(__file__).resolve().parents[2] / "profiles"
    ap = argparse.ArgumentParser(description="Compose a shipped profile (deep-merge _base + stack).")
    ap.add_argument("--stack", required=True, help="stack profile name (e.g. node-nest) or path")
    ap.add_argument("--profiles-dir", default=str(default_profiles), help="dir holding shipped profiles")
    ap.add_argument("--base", default=None, help="explicit base profile path (overrides `extends:`)")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of YAML")
    args = ap.parse_args(argv)

    base_override = Path(args.base) if args.base else None
    composed, mode = resolve(args.stack, Path(args.profiles_dir), base_override)

    if args.json:
        print(json.dumps({"mode": mode, "profile": composed}, indent=2))
    else:
        sys.stdout.write(dump_yaml(composed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
