#!/usr/bin/env bash
# =============================================================================
# run_external_kaizen.sh — offload the token-heavy kaizen ANALYSIS phases
# (Phase 0 signal gather, Phase 1 research pack, Phase 2 root-cause + rule
# mapping) to a cheaper external LLM CLI, inside the P0 guarded worktree.
#
# Ported from the upstream project kaizen-skill. Adapted to slots-harness:
#   - drives the CLI via scripts/lib/external_agent.sh ext_run_guarded
#     (NOT "a human runs the external CLI by hand"),
#   - resolves the effective reviewer via the ONE shared resolver
#     scripts/lib/resolve_reviewers.py (R8-3), so this runner and
#     `harness doctor` agree on the effective list,
#   - writes reviewer OUTPUT to a /tmp scratch path (NOT the tracked repo — the
#     Landmine: an output/.wt.log sidecar under the repo trips the
#     working-tree guard) and COPIES IT BACK to <output-file> +
#     <output-file>.proposals.json after the guarded run returns.
#
# This script carries no literal install-time placeholder token — it resolves
# BMAD_GLOBAL_HOME at runtime via the env-default idiom (like external_agent.sh).
#
# The external run is READ-ONLY: it produces the improvement plan and a
# machine-readable KAIZEN_JSON proposals block. The MAIN session still owns the
# trusted/judgment steps and NEVER trusts the external model to self-police them:
#   - Phase 3.5 ratchet re-validation on every returned proposal (drop DOWN),
#   - Phase 4 human approval gate,
#   - Phase 5 emission.
#
# Exit codes: 0 = plan + proposals produced, 2 = no proposals block (run died?),
#             3 = no runnable reviewer CLI (launch failure),
#             4 = worktree guard tripped, 5 = empty output (engagement failure).
#
# Usage:
#   run_external_kaizen.sh <prompt-file> <output-file> [--repo <project-root>] [--reviewer <id>]
# =============================================================================
set -euo pipefail

BMAD_GLOBAL_HOME="${BMAD_GLOBAL_HOME:-$HOME/.bmad-global}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

log() { printf '[external-kaizen] %s\n' "$*" >&2; }
die() { printf '[external-kaizen] ERROR: %s\n' "$*" >&2; exit 1; }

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
#     the bmad-global install tree, since both keep scripts/{kaizen,lib}/) ──────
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
  # No reviewer CLI available: exit 3 (matches the header contract and the generic
  # launch/worktree-setup failure below — both mean "external didn't work"). The
  # main session simply runs the kaizen analysis locally instead.
  printf '[external-kaizen] ERROR: no runnable external reviewer CLI available (resolved primary=%s). Install one (e.g. codex) or run '\''/harness init --reconfigure-reviewers'\''. Falling back to local analysis.\n' \
    "${PRIMARY:-<none>}" >&2
  exit 3
fi
log "reviewer CLI: $TOOL (resolved primary='${PRIMARY:-<none>}')"

# ─── Reviewer OUTPUT goes to a /tmp SCRATCH path, never the tracked repo (the
#     Landmine). Copy back AFTER the guarded run returns. ──────────────
SCRATCH_OUT="$(mktemp -u "${TMPDIR:-/tmp}/external-kaizen-out.XXXXXX.md")"
cleanup() { rm -f "$SCRATCH_OUT" "$SCRATCH_OUT.log" "$SCRATCH_OUT.wt.log" "$SCRATCH_OUT.proposals.json" 2>/dev/null || true; }
trap cleanup EXIT

log "running external kaizen analysis ($TOOL) through the guarded worktree..."
rc=0
ext_run_guarded "$TOOL" "$PROMPT_FILE" "$SCRATCH_OUT" || rc=$?

case "$rc" in
  0) : ;;
  4) printf '[external-kaizen] ERROR: worktree guard tripped — the external run mutated the primary repo (HEAD/branch/working-tree). Review manually; NOT copying results back.\n' >&2; exit 4 ;;
  5) printf '[external-kaizen] ERROR: reviewer produced empty output (engagement failure). Try another reviewer via --reviewer <id>.\n' >&2; exit 5 ;;
  *) printf '[external-kaizen] ERROR: external run failed (rc %s). See stderr above.\n' "$rc" >&2; exit 3 ;;
esac

[ -s "$SCRATCH_OUT" ] || { printf '[external-kaizen] ERROR: reviewer output is empty — refusing to write an empty kaizen plan.\n' >&2; exit 5; }

# ─── Extract the KAIZEN_JSON proposals block into the scratch sidecar ────────
have_proposals=0
if command -v python3 >/dev/null 2>&1; then
  if python3 - "$SCRATCH_OUT" "$SCRATCH_OUT.proposals.json" <<'PY' 2>/dev/null
import json, re, sys
src, dst = sys.argv[1], sys.argv[2]
text = open(src, encoding="utf-8", errors="replace").read()
blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
chosen = None
for b in blocks:
    try:
        obj = json.loads(b)
    except Exception:
        continue
    if isinstance(obj, dict) and "proposals" in obj:
        chosen = obj
if chosen is None:
    sys.exit(1)
json.dump(chosen, open(dst, "w", encoding="utf-8"), indent=2)
PY
  then
    have_proposals=1
  fi
fi

# ─── Copy results back from scratch into the tracked artifacts ───────────────
mkdir -p "$(dirname "$OUTPUT_FILE")"
cp "$SCRATCH_OUT" "$OUTPUT_FILE"
log "external kaizen plan written → $OUTPUT_FILE"

if [ "$have_proposals" = 1 ] && [ -f "$SCRATCH_OUT.proposals.json" ]; then
  cp "$SCRATCH_OUT.proposals.json" "$OUTPUT_FILE.proposals.json"
  echo "KAIZEN: proposals extracted -> $OUTPUT_FILE.proposals.json"
  echo "NOTE: the main session MUST re-validate the ratchet invariant (Phase 3.5) before the human approval gate — the external model's self-assessment is advisory, never authoritative."
  exit 0
fi

printf '[external-kaizen] ERROR: no KAIZEN_JSON proposals block in output (run died mid-stream?) — see %s and %s.log\n' \
  "$OUTPUT_FILE" "$SCRATCH_OUT" >&2
exit 2
