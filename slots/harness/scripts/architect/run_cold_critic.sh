#!/usr/bin/env bash
# =============================================================================
# run_cold_critic.sh — drive the skeptical (cold-critic) review of a BMAD arch
# plan through an external LLM CLI, inside the P0 guarded worktree.
#
# Ported from the upstream project architect-skill. Adapted to slots-harness:
#   - drives the CLI via scripts/lib/external_agent.sh ext_run_guarded
#     (NOT "a human runs the external CLI by hand"),
#   - resolves the effective reviewer via the ONE shared resolver
#     scripts/lib/resolve_reviewers.py (R8-3), so this runner and
#     `harness doctor` agree on the effective list,
#   - points at _bmad-output/arch/<id>.arch-plan.md +
#     skills/architect/prompts/cold-critic-system.md,
#   - writes reviewer OUTPUT to a /tmp scratch path (NOT the tracked repo — the
#     Landmine: an output/.wt.log sidecar under the repo trips the
#     working-tree guard) and COPIES IT BACK to
#     _bmad-output/arch/<id>.skeptical-review.md after the guarded run returns.
#
# This script carries no literal install-time placeholder token — it resolves
# BMAD_GLOBAL_HOME at runtime via the env-default idiom (like external_agent.sh).
#
# Convergence rule, documented in .opencode/skills/architect/SKILL.md +
# references/skeptical-reviewer.md: the cold-critic system prompt enforces the
# >=3-findings mandate, so a zero-findings verdict is unreachable — do NOT loop
# for one and NEVER weaken the mandate. Default stop rule across a multi-round
# loop: 3 consecutive zero-BLOCKER rounds = converged. This runner performs ONE
# round; the workflow owns the loop.
#
# Usage:
#   run_cold_critic.sh <story-id> [--repo <project-root>] [--reviewer <id>]
# =============================================================================
set -euo pipefail

BMAD_GLOBAL_HOME="${BMAD_GLOBAL_HOME:-$HOME/.bmad-global}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

log() { printf '[cold-critic] %s\n' "$*" >&2; }
die() { printf '[cold-critic] ERROR: %s\n' "$*" >&2; exit 1; }

# ─── Args ────────────────────────────────────────────────────────────────────
ID=""
REPO_ARG=""
REQUESTED_REVIEWER=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --repo)     REPO_ARG="${2:-}"; shift 2 ;;
    --reviewer) REQUESTED_REVIEWER="${2:-}"; shift 2 ;;
    -h|--help)  echo "Usage: $0 <story-id> [--repo <project-root>] [--reviewer <id>]"; exit 0 ;;
    -*)         die "unknown flag: $1" ;;
    *)          [ -z "$ID" ] && ID="$1" || die "unexpected arg: $1"; shift ;;
  esac
done
[ -n "$ID" ] || die "missing <story-id>. Usage: $0 <story-id> [--repo <project-root>] [--reviewer <id>]"
# Constrain the id BEFORE it is interpolated into any path: ID feeds PLAN/OUT
# under _bmad-output/arch, and the post-guard `cp "$SCRATCH_OUT" "$OUT"` happens
# outside the guarded worktree, so a separator or ".." would let it write there.
case "$ID" in
  *[!A-Za-z0-9._-]* | .* | *..*)
    die "invalid <story-id> '$ID': use only letters, digits, dot, underscore and hyphen (no path separators, no '..')" ;;
esac

# ─── Locate the shared P0 library (script-relative; works in the repo AND under
#     the bmad-global install tree, since both keep scripts/{architect,lib}/) ──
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

# ─── Inputs / outputs ────────────────────────────────────────────────────────
ARCH_DIR="$PROJECT_ROOT/_bmad-output/arch"
PLAN="$ARCH_DIR/${ID}.arch-plan.md"
OUT="$ARCH_DIR/${ID}.skeptical-review.md"
[ -f "$PLAN" ] || die "missing arch plan: $PLAN (run '/architect plan $ID' first)"

# System prompt: script-relative first (repo + installed tree), then the
# absolute bmad-global asset path (the P0 asset-resolution contract).
PROMPT_SYS=""
for cand in \
  "$SCRIPT_DIR/../../skills/architect/prompts/cold-critic-system.md" \
  "$BMAD_GLOBAL_HOME/slots-harness/skills/architect/prompts/cold-critic-system.md"; do
  if [ -f "$cand" ]; then PROMPT_SYS="$(cd "$(dirname "$cand")" && pwd)/$(basename "$cand")"; break; fi
done
[ -n "$PROMPT_SYS" ] || die "could not locate prompts/cold-critic-system.md (script-relative or under \$BMAD_GLOBAL_HOME)"

# ─── Resolve the effective reviewer via the shared resolver (R8-3) ───────────
RESOLVER="$LIBDIR/resolve_reviewers.py"
PRIMARY="$REQUESTED_REVIEWER"
if [ -f "$RESOLVER" ]; then
  RESOLVED_JSON="$(python3 "$RESOLVER" --project-root "$PROJECT_ROOT" --json 2>/dev/null || echo '{}')"
  # Extract reviewers[0] (primary) and opencode_model with stdlib json only.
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

# ext_pick_tool gives the resolved primary first crack, then the locked fallback
# chain (codex, opencode, gemini, cursor, zai, kimi, qwen, ...).
TOOL="$(ext_pick_tool "$PRIMARY")"
if [ "$TOOL" = "none" ] || [ -z "$TOOL" ]; then
  die "no runnable external reviewer CLI available (resolved primary='$PRIMARY'). Install one (e.g. codex) or run '/harness init --reconfigure-reviewers'."
fi
log "reviewer CLI: $TOOL (resolved primary='${PRIMARY:-<none>}')"

# ─── Build the blind packet in /tmp (ABSOLUTE path — the landmine) ───────────
PACKET="$(mktemp "${TMPDIR:-/tmp}/cold-critic-packet.XXXXXX.md")"
{
  cat "$PROMPT_SYS"
  printf '\n\n=== PLAN (blind packet — %s) ===\n\n' "$ID"
  cat "$PLAN"
} > "$PACKET"

# Reviewer OUTPUT goes to a /tmp SCRATCH path, never the tracked repo: the runner
# cd's into a detached worktree and an output/.wt.log sidecar under the repo would
# trip the working-tree guard. Copy back AFTER the guarded run returns.
# Created (not just named) so there is no window between picking the name and
# ext_run_guarded opening it — `mktemp -u` invites a symlink race in a shared
# /tmp. ext_run_guarded writes via redirection, so an empty file is fine here.
SCRATCH_OUT="$(mktemp "${TMPDIR:-/tmp}/cold-critic-out.XXXXXX.md")"

cleanup() { rm -f "$PACKET" "$SCRATCH_OUT" "$SCRATCH_OUT.log" "$SCRATCH_OUT.wt.log" 2>/dev/null || true; }
trap cleanup EXIT

log "running cold critic ($TOOL) through the guarded worktree..."
rc=0
ext_run_guarded "$TOOL" "$PACKET" "$SCRATCH_OUT" || rc=$?

case "$rc" in
  0) : ;;
  4) die "worktree guard tripped — the external run mutated the primary repo (HEAD/branch/working-tree). Review manually; NOT copying results back." ;;
  5) die "reviewer produced empty output (engagement failure). Try another reviewer via --reviewer <id>." ;;
  *) die "external run failed (rc $rc). See stderr above." ;;
esac

[ -s "$SCRATCH_OUT" ] || die "reviewer output is empty — refusing to write an empty skeptical review"

# ─── Copy results back from scratch into the tracked artifact ────────────────
mkdir -p "$ARCH_DIR"
cp "$SCRATCH_OUT" "$OUT"
log "skeptical review written → $OUT"
echo "$OUT"
