#!/usr/bin/env bash
# =============================================================================
# run_external_qa.sh — drive a bias-free external QA review of a BMAD story's
# diff through an external LLM CLI, inside the P0 guarded worktree.
#
# Ported from the upstream project qa-agent. Adapted to slots-harness:
#   - drives the CLI via scripts/lib/external_agent.sh ext_run_guarded
#     (NOT "a human runs the external CLI by hand"),
#   - resolves the effective reviewer via the ONE shared resolver
#     scripts/lib/resolve_reviewers.py (R8-3), so this runner and
#     `harness doctor` agree on the effective list,
#   - writes reviewer OUTPUT to a /tmp scratch path (NOT the tracked repo — the
#     Landmine: an output/.wt.log sidecar under the repo trips the
#     working-tree guard) and COPIES IT BACK to <output-file> +
#     <output-file>.findings.json after the guarded run returns.
#
# This script carries no literal install-time placeholder token — it resolves
# BMAD_GLOBAL_HOME at runtime via the env-default idiom (like external_agent.sh).
#
# QA output contract: the reviewer's report MUST end with a line
#   QA_VERDICT: PASS|WARN|FAIL
# and MAY carry a fenced ```json block with a "findings" key. The verdict maps
# to the process exit code so the caller can branch without parsing markdown:
#
#   exit 0  = PASS
#   exit 10 = WARN
#   exit 20 = FAIL
#   exit 30 = INCONCLUSIVE — the reviewer produced output but no parseable
#             QA_VERDICT line. This is its OWN loud failure: a missing/unparseable
#             verdict is NEVER rounded up to PASS (a silent theater a lenient
#             reviewer or a truncated run would otherwise cause). The caller must
#             re-run or fall back; it must not treat 30 as a pass.
#   exit 3  = no runnable reviewer CLI available (launch failure)
#   exit 4  = worktree guard tripped (external run mutated the primary repo)
#   exit 5  = reviewer produced EMPTY output (engagement failure)
#
# Usage:
#   run_external_qa.sh <prompt-file> <output-file> [--repo <project-root>] [--reviewer <id>]
# =============================================================================
set -euo pipefail

BMAD_GLOBAL_HOME="${BMAD_GLOBAL_HOME:-$HOME/.bmad-global}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

log() { printf '[external-qa] %s\n' "$*" >&2; }
die() { printf '[external-qa] ERROR: %s\n' "$*" >&2; exit 1; }

# ─── Distinct exit codes (PASS/WARN/FAIL/INCONCLUSIVE) ───────────────────────
QA_EXIT_PASS=0
QA_EXIT_WARN=10
QA_EXIT_FAIL=20
QA_EXIT_INCONCLUSIVE=30   # NEVER rounded up to PASS

# ─── Args ────────────────────────────────────────────────────────────────────
PROMPT_FILE=""
OUTPUT_FILE=""
REPO_ARG=""
REQUESTED_REVIEWER=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --repo)     REPO_ARG="${2:-}"; shift 2 ;;
    --reviewer) REQUESTED_REVIEWER="${2:-}"; shift 2 ;;
    -h|--help)  echo "Usage: $0 <prompt-file> <output-file> [--repo <project-root>] [--reviewer <id>]"; exit 0 ;;
    -*)         die "unknown flag: $1" ;;
    *)
      if [ -z "$PROMPT_FILE" ]; then PROMPT_FILE="$1"
      elif [ -z "$OUTPUT_FILE" ]; then OUTPUT_FILE="$1"
      else die "unexpected arg: $1"; fi
      shift ;;
  esac
done
[ -n "$PROMPT_FILE" ] || die "missing <prompt-file>. Usage: $0 <prompt-file> <output-file> [--repo <project-root>] [--reviewer <id>]"
[ -n "$OUTPUT_FILE" ] || die "missing <output-file>. Usage: $0 <prompt-file> <output-file> [--repo <project-root>] [--reviewer <id>]"
[ -f "$PROMPT_FILE" ] || die "prompt file not found: $PROMPT_FILE"

# ─── Locate the shared P0 library (script-relative; works in the repo AND under
#     the bmad-global install tree, since both keep scripts/{qa,lib}/) ─────────
LIBDIR=""
for cand in "$SCRIPT_DIR/../lib" "$BMAD_GLOBAL_HOME/slots-harness/scripts/lib"; do
  if [ -f "$cand/external_agent.sh" ]; then LIBDIR="$(cd "$cand" && pwd)"; break; fi
done
[ -n "$LIBDIR" ] || die "could not locate scripts/lib/external_agent.sh (looked script-relative and under \$BMAD_GLOBAL_HOME)"

# shellcheck source=/dev/null
. "$LIBDIR/external_agent.sh"

# ─── Resolve the consuming project's git root ────────
if [ -n "$REPO_ARG" ]; then
  ext_resolve_repo_root --repo "$REPO_ARG" || die "could not resolve --repo '$REPO_ARG' to a git root"
else
  ext_resolve_repo_root || die "not inside a git repo and no --repo given — run from the project or pass --repo <project-root>"
fi
PROJECT_ROOT="$EXT_REPO_ROOT"
log "project root: $PROJECT_ROOT"

# ─── Resolve the effective reviewer via the shared resolver (R8-3) ───────────
RESOLVER="$LIBDIR/resolve_reviewers.py"
PRIMARY="$REQUESTED_REVIEWER"
if [ -f "$RESOLVER" ]; then
  RESOLVED_JSON="$(python3 "$RESOLVER" --project-root "$PROJECT_ROOT" --json 2>/dev/null || echo '{}')"
  if [ -z "$PRIMARY" ]; then
    PRIMARY="$(printf '%s' "$RESOLVED_JSON" | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: d={}
r=d.get("reviewers") or []
print(r[0] if r else "")' 2>/dev/null || echo "")"
  fi
  OC_MODEL="$(printf '%s' "$RESOLVED_JSON" | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: d={}
print(d.get("opencode_model") or "")' 2>/dev/null || echo "")"
  [ -n "$OC_MODEL" ] && export EXT_OPENCODE_MODEL="$OC_MODEL"
else
  log "WARN: resolve_reviewers.py not found at $RESOLVER — falling back to the ext_pick_tool default chain"
fi

TOOL="$(ext_pick_tool "$PRIMARY")"
if [ "$TOOL" = "none" ] || [ -z "$TOOL" ]; then
  # No reviewer CLI = "external toolchain all unavailable". This is the graceful
  # fallback trigger, NOT a hard error: exit 3 so the caller declares
  # `mode: self-fallback (<reason>)` per .opencode/skills/qa/SKILL.md §6 (a tool outage
  # must not be a hard block). exit 3 also covers a mid-run launch/worktree-setup
  # failure below — both mean "external didn't work, fall back".
  printf '[external-qa] ERROR: no runnable external reviewer CLI available (resolved primary=%s). Install one (e.g. codex) or run '\''/harness init --reconfigure-reviewers'\''. Caller: fall back to in-session review (mode: self-fallback).\n' \
    "${PRIMARY:-<none>}" >&2
  exit 3
fi
log "reviewer CLI: $TOOL (resolved primary='${PRIMARY:-<none>}')"

# ─── Reviewer OUTPUT goes to a /tmp SCRATCH path, never the tracked repo (the
#     Landmine — an output sidecar under the repo trips the guard). Copy
#     back AFTER the guarded run returns. ──────────────────────────────────────
SCRATCH_OUT="$(mktemp -u "${TMPDIR:-/tmp}/external-qa-out.XXXXXX.md")"
cleanup() { rm -f "$SCRATCH_OUT" "$SCRATCH_OUT.log" "$SCRATCH_OUT.wt.log" "$SCRATCH_OUT.findings.json" 2>/dev/null || true; }
trap cleanup EXIT

log "running external QA ($TOOL) through the guarded worktree..."
rc=0
ext_run_guarded "$TOOL" "$PROMPT_FILE" "$SCRATCH_OUT" || rc=$?

case "$rc" in
  0) : ;;
  4) printf '[external-qa] ERROR: worktree guard tripped — the external run mutated the primary repo (HEAD/branch/working-tree). Review manually; NOT copying results back.\n' >&2; exit 4 ;;
  5) printf '[external-qa] ERROR: reviewer produced empty output (engagement failure). Try another reviewer via --reviewer <id>.\n' >&2; exit 5 ;;
  *) printf '[external-qa] ERROR: external run failed (rc %s). See stderr above.\n' "$rc" >&2; exit 3 ;;
esac

[ -s "$SCRATCH_OUT" ] || { printf '[external-qa] ERROR: reviewer output is empty — refusing to write an empty QA report.\n' >&2; exit 5; }

# ─── Extract findings JSON (best-effort) into the scratch sidecar ────────────
# The python helper prints one status token: OK (findings written), MALFORMED (a
# findings-looking block was present but did NOT parse — the findings are dropped,
# but silently dropping them hides a broken reviewer, so we WARN), or NONE.
if command -v python3 >/dev/null 2>&1; then
  findings_status="$(python3 - "$SCRATCH_OUT" "$SCRATCH_OUT.findings.json" <<'PY' 2>/dev/null || true
import json, re, sys
src, dst = sys.argv[1], sys.argv[2]
text = open(src, encoding="utf-8", errors="replace").read()
blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
chosen = None
saw_malformed = False
for b in blocks:
    try:
        obj = json.loads(b)
    except Exception:
        if '"findings"' in b or "'findings'" in b:
            saw_malformed = True
        continue
    if isinstance(obj, dict) and "findings" in obj:
        chosen = obj
if chosen is not None:
    json.dump(chosen, open(dst, "w", encoding="utf-8"), indent=2)
    print("OK")
elif saw_malformed:
    print("MALFORMED")
else:
    print("NONE")
PY
)"
  if [ "$findings_status" = "MALFORMED" ]; then
    printf '[external-qa] WARN: findings block present but unparseable — findings dropped (verdict still governs).\n' >&2
  fi
fi

# ─── Extract the QA_VERDICT — anchored to the FINAL non-blank line only ──────
# The report contract (references/external-qa.md) requires the LAST line to be
# `QA_VERDICT: PASS|WARN|FAIL`. Anchoring to the final non-blank line — and
# requiring a full-line match — defeats a silent round-UP: a report whose true
# verdict is WARN but ends with a prose sentence mentioning "QA_VERDICT: PASS"
# must NOT extract PASS. Anything but a clean full-line verdict ⇒ INCONCLUSIVE.
LAST_LINE="$(sed -e 's/\r$//' "$SCRATCH_OUT" | grep -v '^[[:space:]]*$' | tail -1)"
VERDICT=""
if printf '%s' "$LAST_LINE" | grep -qE '^QA_VERDICT:[[:space:]]*(PASS|WARN|FAIL)[[:space:]]*$'; then
  VERDICT="$(printf '%s' "$LAST_LINE" | grep -oE '(PASS|WARN|FAIL)' | head -1)"
fi

# ─── Copy results back from scratch into the tracked artifacts ───────────────
mkdir -p "$(dirname "$OUTPUT_FILE")"
cp "$SCRATCH_OUT" "$OUTPUT_FILE"
[ -f "$SCRATCH_OUT.findings.json" ] && cp "$SCRATCH_OUT.findings.json" "$OUTPUT_FILE.findings.json"
log "external QA report written → $OUTPUT_FILE"
[ -f "$OUTPUT_FILE.findings.json" ] && log "findings JSON written → $OUTPUT_FILE.findings.json"

case "$VERDICT" in
  PASS) echo "QA_VERDICT: PASS"; exit "$QA_EXIT_PASS" ;;
  WARN) echo "QA_VERDICT: WARN"; exit "$QA_EXIT_WARN" ;;
  FAIL) echo "QA_VERDICT: FAIL"; exit "$QA_EXIT_FAIL" ;;
  *)
    # No parseable verdict. This is INCONCLUSIVE — a distinct, loud failure. It is
    # NEVER rounded up to PASS. The report is still copied back for inspection.
    printf '[external-qa] ERROR: no QA_VERDICT line in output (run died mid-stream / truncated?) — INCONCLUSIVE, not PASS. See %s and %s.log\n' \
      "$OUTPUT_FILE" "$SCRATCH_OUT" >&2
    echo "QA_VERDICT: INCONCLUSIVE"
    exit "$QA_EXIT_INCONCLUSIVE"
    ;;
esac
