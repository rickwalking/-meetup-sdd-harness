#!/usr/bin/env bash
# =============================================================================
# detect_reviewers.sh — scan the reviewer catalog in priority order and emit a
# ranked, machine-readable list of the external-review CLIs actually installed
# on this machine, with their capability flags.
#
# Binary contract (locked, ported from the the upstream project substrate design):
#   detection ALWAYS resolves a CLI through the catalog `binary` field, NEVER
#   `command -v` on the bare id when binary != id. E.g. id `cursor` probes
#   binary `cursor-agent`; the `cursor` IDE shim alone is NOT agent-capable and
#   is therefore reported as absent.
#
# Catalog path (module data — the allowed script-location exception):
#   resolved relative to THIS script:  ../../assets/reviewer-catalog.yaml
#   fallback:  $BMAD_GLOBAL_HOME/slots-harness/assets/reviewer-catalog.yaml
#   override:  EXT_CATALOG=/path/to/reviewer-catalog.yaml
# BMAD_GLOBAL_HOME is resolved at runtime (no literal placeholder token).
#
# Output: one TSV line per DETECTED CLI, in catalog priority order:
#   id<TAB>binary<TAB>supports_model_pin<TAB>supports_readonly_sandbox<TAB>print_mode
# Non-detected CLIs are omitted. Runnable-false entries (claude, aider) are
# omitted too — they are not selectable reviewers. select_reviewer.py consumes
# this stream.
#
# Flags:
#   --all       DIAGNOSTIC mode: list EVERY catalog entry (installed or not,
#               runnable or not), one row per entry, with explicit installed/
#               runnable markers. Format (7 cols):
#                 id  binary  installed  runnable  model_pin  readonly  print_mode
#               For humans/doctor, NOT select_reviewer.py (which uses the default).
#   --tsv       explicit TSV (default 5-col detected-only format).
# =============================================================================

set -uo pipefail

INCLUDE_NONRUNNABLE=0
for arg in "$@"; do
  case "$arg" in
    --all) INCLUDE_NONRUNNABLE=1 ;;
    --tsv) : ;;  # default format; accepted for explicitness
    *) printf 'detect_reviewers.sh: unknown arg: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

_dr_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BMAD_GLOBAL_HOME="${BMAD_GLOBAL_HOME:-$HOME/.bmad-global}"

resolve_catalog() {
  if [ -n "${EXT_CATALOG:-}" ] && [ -f "${EXT_CATALOG}" ]; then
    echo "$EXT_CATALOG"; return 0
  fi
  local rel="$_dr_dir/../../assets/reviewer-catalog.yaml"
  if [ -f "$rel" ]; then
    echo "$(cd "$(dirname "$rel")" && pwd)/reviewer-catalog.yaml"; return 0
  fi
  local fallback="$BMAD_GLOBAL_HOME/slots-harness/assets/reviewer-catalog.yaml"
  if [ -f "$fallback" ]; then echo "$fallback"; return 0; fi
  return 1
}

CATALOG="$(resolve_catalog)" || {
  echo "detect_reviewers.sh: reviewer catalog not found (set EXT_CATALOG)" >&2
  exit 1
}

# Emit the catalog rows in priority order as a stable TSV the shell can iterate:
#   id  binary  runnable  supports_model_pin  supports_readonly_sandbox  print_mode
# Uses pyyaml when present; otherwise the stdlib-only yamlite loader in this dir
# (install.sh's contract is bash+git+python3+rsync only — no pyyaml guaranteed).
catalog_rows() {
  python3 - "$CATALOG" "$_dr_dir" <<'PY'
import sys
sys.path.insert(0, sys.argv[2])   # dir holding yamlite.py (this script's dir)
try:
    import yaml
except ImportError:
    import yamlite as yaml
try:
    data = yaml.safe_load(open(sys.argv[1]).read()) or {}
except Exception as e:
    sys.stderr.write(f"detect_reviewers.sh: catalog parse error ({sys.argv[1]}): {e}\n")
    sys.exit(1)
def b(v): return "true" if v else "false"
for e in (data.get("reviewers") or []):
    pm = e.get("print_mode")
    pm = "" if pm is None else str(pm)
    print("\t".join([
        str(e.get("id","")),
        str(e.get("binary","") or e.get("id","")),
        b(e.get("runnable", True)),
        b(e.get("supports_model_pin", False)),
        b(e.get("supports_readonly_sandbox", False)),
        pm,
    ]))
PY
}

# Walk rows in priority order.
#  - default (5 cols): only INSTALLED, runnable reviewers — the stream
#    select_reviewer.py consumes.
#  - --all (7 cols): EVERY catalog entry with installed/runnable markers — a
#    self-contained diagnostic (absent entries ARE shown, marked installed=false).
# Materialize the rows first so a catalog PARSE FAILURE (python exit 1) makes THIS
# script exit non-zero — a process-substitution `< <(catalog_rows)` would swallow
# it and emit an empty (success) stream, which callers (select_reviewer.py) can't
# tell apart from a genuine zero-CLI machine.
CATALOG_ROWS="$(catalog_rows)" || {
  echo "detect_reviewers.sh: could not read/parse catalog $CATALOG" >&2
  exit 1
}

while IFS=$'\t' read -r id binary runnable model_pin readonly_sbx print_mode; do
  [ -n "$id" ] || continue
  if command -v "$binary" >/dev/null 2>&1; then installed=true; else installed=false; fi
  if [ "$INCLUDE_NONRUNNABLE" -eq 1 ]; then
    # Diagnostic: emit ALL entries regardless of installed/runnable.
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
      "$id" "$binary" "$installed" "$runnable" "$model_pin" "$readonly_sbx" "$print_mode"
  else
    # Selectable stream: installed AND runnable only.
    [ "$runnable" = "false" ] && continue
    [ "$installed" = "true" ] || continue
    printf '%s\t%s\t%s\t%s\t%s\n' \
      "$id" "$binary" "$model_pin" "$readonly_sbx" "$print_mode"
  fi
done <<< "$CATALOG_ROWS"
