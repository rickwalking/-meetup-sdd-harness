#!/usr/bin/env bash
# =============================================================================
# external_agent.sh — shared mechanics for running a prompt through an external
# LLM CLI. Ported + generalized from the upstream project. Sourced by the harness runners:
#   - scripts/qa/run_external_qa.sh          (bias-free QA review, P5)
#   - scripts/kaizen/run_external_kaizen.sh  (cost-offloaded analysis, P5)
#   - scripts/architect/run_cold_critic.sh   (skeptical review, P2)
#
# Encapsulates the operational hardening learned in the upstream project so it lives in ONE
# place (no drift between copies of the fragile OpenCode hang-recovery):
#   - tool fallback resolved through the reviewer catalog (binary != id contract)
#   - clean-kill before OpenCode launches (stale instances hang at init)
#   - stream health check ("stream providerID" within N seconds) + one retry
#   - no-tools engagement retry + distinct empty-output exit code
#   - guarded, DETACHED worktree with a HEAD/branch/status trip guard
#   - ANSI stripping
#
# This file defines functions only; it runs nothing at source time and does NOT
# set shell options — the wrapper owns `set -euo pipefail`.
#
# ─── CRITICAL PORT CHANGE — repo-root resolution ────────────────────────────
# the upstream project derived EXT_REPO_ROOT from the script's own location
# (scripts/lib/../..). Once installed under
# ~/.bmad-global/slots-harness/scripts/lib/, that derivation would resolve to
# the MODULE install tree, making the worktree guard protect the WRONG repo
# (silent theater). This port resolves EXT_REPO_ROOT to the CONSUMING project's
# git root instead: an explicit --repo arg, else $PWD via
# `git rev-parse --show-toplevel`, else fail loud. It is NEVER derived from the
# script install path. (The reviewer CATALOG is the one allowed exception — it
# is module data, resolved relative to this library's location; see below.)
#
# Env knobs (optional):
#   EXTERNAL_STREAM_WAIT_SECS   default 90   (OpenCode must stream within this)
#   EXTERNAL_RUN_TIMEOUT_SECS   default 1500 (hard per-run timeout)
#     (QA_RUN_TIMEOUT_SECS is honored as a back-compat fallback)
#     A pre-set EXT_STREAM_WAIT_SECS / EXT_RUN_TIMEOUT_SECS (the internal names)
#     is ALSO honored — a caller may export either the EXTERNAL_* or the EXT_*
#     form; the EXT_* form wins if both are set.
#   EXT_OPENCODE_MODEL          default opencode-go/glm-5.2
#     Funded routes (keep this list current): opencode-go/glm-5.2.
#     Do NOT use opencode/glm-5.2 — that is the Zen route opencode resolves to
#     WITHOUT -m, and it dies with "Insufficient balance". Reasoning runs take
#     3-8 min: run in background, redirect stdin from /dev/null.
#   EXT_REPO_ROOT               consuming-project git root (auto-resolved; see
#                               ext_resolve_repo_root / --repo)
#   EXT_CATALOG                 override path to reviewer-catalog.yaml
# =============================================================================

EXT_OPENCODE_LOG="${EXT_OPENCODE_LOG:-$HOME/.local/share/opencode/log/opencode.log}"
# Honor a pre-set EXT_* value first (the internal names), then the public
# EXTERNAL_* knob, then the default. Lets a caller/test export either form.
EXT_STREAM_WAIT_SECS="${EXT_STREAM_WAIT_SECS:-${EXTERNAL_STREAM_WAIT_SECS:-90}}"
EXT_RUN_TIMEOUT_SECS="${EXT_RUN_TIMEOUT_SECS:-${EXTERNAL_RUN_TIMEOUT_SECS:-${QA_RUN_TIMEOUT_SECS:-1500}}}"
EXT_OPENCODE_MODEL="${EXT_OPENCODE_MODEL:-opencode-go/glm-5.2}"

# Preamble for the engagement-retry: reasoning models sometimes go
# agentic (tool-hunting) under the plan agent and stream NOTHING back; the
# retry pins them to plain analysis. Distinct exit code so callers can react
# (e.g. fall back to codex) instead of accepting a silent empty verdict.
EXT_NO_TOOLS_PREAMBLE="IMPORTANT: do NOT use tools. Respond with analysis only."
EXT_EXIT_EMPTY_OUTPUT=5

# ─── Catalog resolution (module data — the allowed script-location exception) ─
# The reviewer catalog is MODULE data, not project data, so it is resolved
# relative to THIS library's install location:
#   {module}/scripts/lib/external_agent.sh -> {module}/assets/reviewer-catalog.yaml
# with a fallback to the pinned bmad-global install tree. BMAD_GLOBAL_HOME is
# resolved at runtime via the env-default idiom below — this portable library
# carries no rewrite placeholder (unlike install.sh, which owns the rewrite).
_ext_lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BMAD_GLOBAL_HOME="${BMAD_GLOBAL_HOME:-$HOME/.bmad-global}"
ext_catalog_path() {
  if [ -n "${EXT_CATALOG:-}" ] && [ -f "${EXT_CATALOG}" ]; then
    echo "$EXT_CATALOG"; return 0
  fi
  local rel="$_ext_lib_dir/../../assets/reviewer-catalog.yaml"
  if [ -f "$rel" ]; then
    echo "$(cd "$(dirname "$rel")" && pwd)/reviewer-catalog.yaml"; return 0
  fi
  local fallback="$BMAD_GLOBAL_HOME/slots-harness/assets/reviewer-catalog.yaml"
  if [ -f "$fallback" ]; then
    echo "$fallback"; return 0
  fi
  echo ""  # not found — callers degrade to the hard-coded fallback chain
  return 0
}

# One-time catalog parse-health check (runs at source time, in the PARENT shell —
# not inside the per-call command-substitution subshells, so it fires exactly
# once). Distinguishes an ABSENT catalog (silent — the hard-coded fallback chain
# still works) from a PRESENT but UNREADABLE/unparseable one (WARN — otherwise
# binary!=id resolution silently degrades to bare-id probing, the exact footgun
# QA flagged).
_ext_catalog_selfcheck() {
  local cat; cat="$(ext_catalog_path)"
  [ -n "$cat" ] || return 0   # absent: stay silent
  if ! python3 - "$cat" "$_ext_lib_dir" >/dev/null 2>&1 <<'PY'
import sys
sys.path.insert(0, sys.argv[2])   # dir holding yamlite.py
try:
    import yaml
except ImportError:
    import yamlite as yaml
yaml.safe_load(open(sys.argv[1]).read())
PY
  then
    echo "WARN: reviewer catalog present but unreadable/unparseable ($cat) — binary!=id resolution will fall back to bare-id probing" >&2
  fi
}
_ext_catalog_selfcheck

# ext_catalog_field <id> <field> -> prints the catalog value (empty if absent).
# Uses python3 + pyyaml (already a module prereq). Falls back to empty silently
# so the pick chain still works when the catalog is missing (the source-time
# _ext_catalog_selfcheck already warned once if the catalog was unparseable).
ext_catalog_field() {
  local id="$1" field="$2" cat
  cat="$(ext_catalog_path)"
  [ -n "$cat" ] || { echo ""; return 0; }
  python3 - "$cat" "$id" "$field" "$_ext_lib_dir" <<'PY' 2>/dev/null || echo ""
import sys
sys.path.insert(0, sys.argv[4])   # dir holding yamlite.py
try:
    import yaml
except ImportError:
    import yamlite as yaml
path, cid, field = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    data = yaml.safe_load(open(path).read()) or {}
except Exception:
    print(""); sys.exit(0)
for e in (data.get("reviewers") or []):
    if str(e.get("id")) == cid:
        v = e.get(field)
        if isinstance(v, bool):
            print("true" if v else "false")
        elif v is None:
            print("")
        else:
            print(v)
        sys.exit(0)
print("")
PY
}

# ext_binary_for <id> -> the catalog `binary` field, or the id itself if the
# catalog is unavailable / does not name a binary (binary != id contract).
ext_binary_for() {
  local id="$1" bin
  bin="$(ext_catalog_field "$id" binary)"
  [ -n "$bin" ] && { echo "$bin"; return 0; }
  echo "$id"
}

# ext_runnable <id> -> 0 if the catalog marks the entry runnable (default true
# when the catalog is silent) AND a _ext_run_<id> implementation exists.
ext_runnable() {
  local id="$1" flag
  flag="$(ext_catalog_field "$id" runnable)"
  [ "$flag" = "false" ] && return 1
  # Require an actual runner implementation (skips claude/aider — no _ext_run_*).
  case "$id" in
    codex|opencode|gemini|cursor|zai|kimi|qwen) return 0 ;;
    *) return 1 ;;
  esac
}

# ─── Repo-root resolution (consuming project — the CRITICAL port change) ──────
# ext_resolve_repo_root [--repo <path>] -> sets EXT_REPO_ROOT to the consuming
# project's git toplevel. Order: explicit --repo, else $PWD via
# `git rev-parse --show-toplevel`, else FAIL LOUD. NEVER the script location.
ext_resolve_repo_root() {
  local explicit=""
  if [ "${1:-}" = "--repo" ] && [ -n "${2:-}" ]; then
    explicit="$2"
  fi
  if [ -n "$explicit" ]; then
    if [ -d "$explicit/.git" ] || git -C "$explicit" rev-parse --show-toplevel >/dev/null 2>&1; then
      EXT_REPO_ROOT="$(git -C "$explicit" rev-parse --show-toplevel 2>/dev/null || echo "$explicit")"
      return 0
    fi
    echo "FATAL: --repo '$explicit' is not a git repository (external_agent.sh)" >&2
    return 2
  fi
  local root
  root="$(git -C "${PWD}" rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -z "$root" ]; then
    echo "FATAL: EXT_REPO_ROOT could not be resolved — not inside a git repo and no --repo given (external_agent.sh)" >&2
    echo "       cwd=$PWD. Pass --repo <project-root> or run from within the project." >&2
    return 2
  fi
  EXT_REPO_ROOT="$root"
  return 0
}

# If EXT_REPO_ROOT is already exported by a caller we honor it; otherwise a
# best-effort resolution from $PWD (callers that need hard failure should invoke
# ext_resolve_repo_root explicitly and check its rc).
if [ -z "${EXT_REPO_ROOT:-}" ]; then
  EXT_REPO_ROOT="$(git -C "${PWD}" rev-parse --show-toplevel 2>/dev/null || echo "")"
fi

# ext_pick_tool [requested] -> prints the first available runnable CLI id, or
# "none". Iterates the locked fallback chain
#   codex, opencode, gemini, cursor, zai, kimi, qwen, claude, aider
# resolving each id to its catalog `binary` (never `command -v` on the bare id
# when binary != id). SKIPS entries with runnable:false or no _ext_run_* impl.
ext_pick_tool() {
  local requested="${1:-}" id bin
  local chain="codex opencode gemini cursor zai kimi qwen claude aider"
  # A requested id gets first crack (if runnable + installed).
  if [ -n "$requested" ] && ext_runnable "$requested"; then
    bin="$(ext_binary_for "$requested")"
    if command -v "$bin" >/dev/null 2>&1; then
      echo "$requested"; return 0
    fi
  fi
  for id in $chain; do
    ext_runnable "$id" || continue          # skips claude/aider (runnable:false)
    bin="$(ext_binary_for "$id")"           # cursor -> cursor-agent, etc.
    if command -v "$bin" >/dev/null 2>&1; then
      echo "$id"; return 0
    fi
  done
  echo "none"
}

# ESC is built with printf, not written as '\x1b': BSD/macOS sed does not expand
# \x escapes in the pattern, so the literal form silently leaves ANSI in place.
ext_strip_ansi() {
  local esc
  esc="$(printf '\033')"
  sed -e "s/${esc}\[[0-9;]*m//g" "$1" > "$1.clean" && mv "$1.clean" "$1"
}

# _ext_run_opencode <prompt-file> <output-file> -> 0 if it streamed, 3 if hung.
_ext_run_opencode() {
  local prompt_file="$1" output_file="$2"
  pkill -9 opencode 2>/dev/null || true
  local marker
  marker=$(wc -l < "$EXT_OPENCODE_LOG" 2>/dev/null || echo 0)
  # -m pins the FUNDED route: without it opencode's plan agent
  # resolves to the unfunded Zen glm-5.2 and dies with "Insufficient balance".
  timeout "$EXT_RUN_TIMEOUT_SECS" opencode run -m "$EXT_OPENCODE_MODEL" --agent plan \
    "$(cat "$prompt_file")" \
    > "$output_file" 2> "$output_file.log" &
  local pid=$! waited=0 wrc
  while [ "$waited" -lt "$EXT_STREAM_WAIT_SECS" ]; do
    if tail -n +"$((marker + 1))" "$EXT_OPENCODE_LOG" 2>/dev/null | grep -q "stream providerID"; then
      # Capture timeout(1)'s rc so a timed-out opencode (rc 124) is surfaced as
      # TRUNCATED, not returned as a clean complete review (same contract as the
      # non-opencode runners).
      wrc=0; wait "$pid" || wrc=$?
      _ext_finalize_run "$wrc" "$output_file"; return 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      wrc=0; wait "$pid" || wrc=$?   # finished fast (small prompt) — let caller decide
      _ext_finalize_run "$wrc" "$output_file"; return 0
    fi
    sleep 5; waited=$((waited + 5))
  done
  echo "WARN: opencode never reached streaming after ${EXT_STREAM_WAIT_SECS}s — killing (hung-at-init)" >&2
  kill -9 "$pid" 2>/dev/null || true
  pkill -9 opencode 2>/dev/null || true
  return 3
}

# _ext_finalize_run <rc> <output-file>
#   Shared post-processing for EVERY runner (opencode + the rest). Given the run's
#   captured rc (never swallowed with `|| true`):
#     - rc 124 (timeout-kill): the partial output would otherwise read as a
#       COMPLETE review — emit a stderr WARN and append an explicit truncation
#       marker so the reviewer/caller sees the run was cut off.
#     - any other non-zero rc (e.g. 1 = auth/quota death after partial stdout):
#       emit a stderr WARN naming the rc so a partial run is not read as clean.
#   A genuinely empty (rc 0) output is still caught by ext_run's
#   empty→EXT_EXIT_EMPTY_OUTPUT contract; the engagement retry semantics are
#   preserved (opencode still retries an empty NON-timeout reply once).
_ext_finalize_run() {
  local rc="$1" output_file="$2"
  if [ "$rc" = 124 ]; then
    echo "WARN: external CLI run hit the ${EXT_RUN_TIMEOUT_SECS}s timeout (rc 124) — output is TRUNCATED" >&2
    printf '\n[external-agent: TRUNCATED — run exceeded EXT_RUN_TIMEOUT_SECS=%ss and was killed by timeout(1)]\n' \
      "$EXT_RUN_TIMEOUT_SECS" >> "$output_file"
  elif [ "$rc" != 0 ]; then
    echo "WARN: external CLI run exited non-zero (rc $rc) — output may be incomplete" >&2
  fi
  return 0
}

_ext_run_codex() {
  local rc
  timeout "$EXT_RUN_TIMEOUT_SECS" codex exec --sandbox read-only --skip-git-repo-check \
    -C "$EXT_REPO_ROOT" - < "$1" > "$2" 2> "$2.log"
  rc=$?; _ext_finalize_run "$rc" "$2"
}

_ext_run_cursor() {
  # binary != id: the agent-capable CLI is cursor-agent (never the IDE shim).
  local rc
  timeout "$EXT_RUN_TIMEOUT_SECS" cursor-agent --print "$(cat "$1")" \
    > "$2" 2> "$2.log"
  rc=$?; _ext_finalize_run "$rc" "$2"
}

# New P0 runners. Read-only sandbox where the CLI supports it (per catalog);
# --print/-p/--prompt one-shot mode where it exists. Each captures rc and routes
# through _ext_finalize_run so a timeout-kill is surfaced (not read as complete);
# a non-zero/empty run becomes the empty-output condition ext_run detects.
_ext_run_gemini() {
  # Gemini CLI supports a sandbox + non-interactive --prompt.
  local rc
  timeout "$EXT_RUN_TIMEOUT_SECS" gemini --sandbox --prompt "$(cat "$1")" \
    > "$2" 2> "$2.log"
  rc=$?; _ext_finalize_run "$rc" "$2"
}

_ext_run_qwen() {
  local rc
  timeout "$EXT_RUN_TIMEOUT_SECS" qwen --prompt "$(cat "$1")" \
    > "$2" 2> "$2.log"
  rc=$?; _ext_finalize_run "$rc" "$2"
}

_ext_run_kimi() {
  local rc
  timeout "$EXT_RUN_TIMEOUT_SECS" kimi --print "$(cat "$1")" \
    > "$2" 2> "$2.log"
  rc=$?; _ext_finalize_run "$rc" "$2"
}

_ext_run_zai() {
  local rc
  timeout "$EXT_RUN_TIMEOUT_SECS" zai --print "$(cat "$1")" \
    > "$2" 2> "$2.log"
  rc=$?; _ext_finalize_run "$rc" "$2"
}

# ext_output_engaged <output-file> -> 0 if the file has non-whitespace content.
ext_output_engaged() {
  [ -s "$1" ] && grep -q '[^[:space:]]' "$1"
}

# _ext_opencode_engaged <prompt-file> <output-file>
#   Runs OpenCode (with the hung-launch retry) and then applies the engagement
#   sanity check: an empty/whitespace-only reply gets ONE retry with the
#   no-tools preamble prepended; a second empty reply is a hard failure with a
#   distinct exit code (EXT_EXIT_EMPTY_OUTPUT) so the caller can fall back to
#   another tool instead of accepting a silent empty verdict.
_ext_opencode_engaged() {
  local prompt_file="$1" output_file="$2"
  if ! _ext_run_opencode "$prompt_file" "$output_file"; then
    echo "external-agent: retrying once after hung launch" >&2
    _ext_run_opencode "$prompt_file" "$output_file" || {
      echo "ERROR: opencode hung twice" >&2; return 3; }
  fi
  ext_output_engaged "$output_file" && return 0

  echo "WARN: opencode returned empty output — retrying once with the no-tools preamble" >&2
  local preamble_prompt="$output_file.no-tools-prompt"
  { echo "$EXT_NO_TOOLS_PREAMBLE"; echo; cat "$prompt_file"; } > "$preamble_prompt"
  if ! _ext_run_opencode "$preamble_prompt" "$output_file"; then
    echo "ERROR: opencode hung on the engagement retry" >&2; return 3
  fi
  ext_output_engaged "$output_file" && return 0
  echo "ERROR: opencode produced empty output twice — engagement failure" >&2
  return "$EXT_EXIT_EMPTY_OUTPUT"
}

# ext_run <tool-id> <prompt-file> <output-file>
#   Runs the prompt; for OpenCode retries once on a hung launch and once on an
#   empty (non-engaged) reply.
#   Returns 0 on a run that produced output, 3 on launch failure / double-hang,
#   EXT_EXIT_EMPTY_OUTPUT (5) on a double-empty OpenCode reply.
ext_run() {
  local tool="$1" prompt_file="$2" output_file="$3"
  echo "external-agent: tool=$tool prompt=$prompt_file" >&2
  case "$tool" in
    opencode)            _ext_opencode_engaged "$prompt_file" "$output_file" || return $? ;;
    codex)               _ext_run_codex  "$prompt_file" "$output_file" ;;
    gemini)              _ext_run_gemini "$prompt_file" "$output_file" ;;
    cursor|cursor-agent) _ext_run_cursor "$prompt_file" "$output_file" ;;
    zai)                 _ext_run_zai    "$prompt_file" "$output_file" ;;
    kimi)                _ext_run_kimi   "$prompt_file" "$output_file" ;;
    qwen)                _ext_run_qwen   "$prompt_file" "$output_file" ;;
    none|*) echo "ERROR: no runnable external CLI available (checked codex/opencode/gemini/cursor/zai/kimi/qwen)" >&2; return 3 ;;
  esac
  # Strip ANSI escapes from whatever the runner produced (header contract).
  [ -f "$output_file" ] && ext_strip_ansi "$output_file"
  # Engagement check for the non-opencode runners (opencode already enforced its
  # own engagement retry above): an empty/whitespace-only reply becomes
  # EXT_EXIT_EMPTY_OUTPUT so the caller can fall back to the next tool instead of
  # accepting a silent empty verdict.
  if [ "$tool" != opencode ]; then
    if ! ext_output_engaged "$output_file"; then
      echo "WARN: $tool produced empty output — treating as non-engaged (exit $EXT_EXIT_EMPTY_OUTPUT)" >&2
      return "$EXT_EXIT_EMPTY_OUTPUT"
    fi
  fi
  return 0
}

# ext_run_guarded <tool-id> <prompt-file> <output-file>
#   Runs the external (non-sandboxed) CLI inside a throwaway, DETACHED git
#   worktree so it cannot mutate the primary working tree or move the working
#   branch, and ABORTS if the primary repo's HEAD, branch, OR working-tree status
#   changed during the run (the rogue-detach / off-branch-commit incident). HEAD
#   and branch are restored on a trip; a working-tree change is reported and trips
#   the guard but is NOT auto-reverted (it could be the operator's legitimate
#   uncommitted work). The worktree is auto-cleaned. The external run's /tmp
#   <output-file> stays authoritative.
#   Returns: ext_run's rc, 3 on worktree-setup failure, or 4 on a tripped guard.
ext_run_guarded() {
  local tool="$1" prompt_file="$2" output_file="$3"
  local primary="$EXT_REPO_ROOT"
  if [ -z "$primary" ]; then
    echo "FATAL: EXT_REPO_ROOT unset — call ext_resolve_repo_root first" >&2
    return 3
  fi
  local head_before branch_before status_before
  head_before="$(git -C "$primary" rev-parse HEAD 2>/dev/null)"
  branch_before="$(git -C "$primary" rev-parse --abbrev-ref HEAD 2>/dev/null)"
  status_before="$(git -C "$primary" status --porcelain 2>/dev/null)"

  local wt
  wt="$(mktemp -d "${TMPDIR:-/tmp}/ext-wt.XXXXXX")"
  if ! git -C "$primary" worktree add --quiet --detach "$wt" HEAD 2>"$output_file.wt.log"; then
    echo "ERROR: could not create isolated worktree:" >&2
    cat "$output_file.wt.log" >&2
    rmdir "$wt" 2>/dev/null || true
    return 3
  fi

  # Run the CLI with the worktree as both cwd and repo root.
  local rc
  EXT_REPO_ROOT="$wt"
  (cd "$wt" && ext_run "$tool" "$prompt_file" "$output_file")
  rc=$?
  EXT_REPO_ROOT="$primary"

  # Auto-clean: --force because the tool may have left rogue/untracked files.
  git -C "$primary" worktree remove --force "$wt" 2>/dev/null || rm -rf "$wt"
  git -C "$primary" worktree prune 2>/dev/null || true

  # Guard: the PRIMARY repo's HEAD, branch, and working-tree status must be
  # exactly as before.
  local head_after branch_after status_after
  head_after="$(git -C "$primary" rev-parse HEAD 2>/dev/null)"
  branch_after="$(git -C "$primary" rev-parse --abbrev-ref HEAD 2>/dev/null)"
  status_after="$(git -C "$primary" status --porcelain 2>/dev/null)"
  if [ "$head_after" != "$head_before" ] || [ "$branch_after" != "$branch_before" ]; then
    echo "FATAL: primary git HEAD/branch changed during the external run:" >&2
    echo "  before=${branch_before}@${head_before}  after=${branch_after}@${head_after}" >&2
    if [ "$branch_before" != "HEAD" ]; then
      git -C "$primary" checkout --quiet --force "$branch_before" 2>/dev/null || true
    fi
    git -C "$primary" reset --hard --quiet "$head_before" 2>/dev/null || true
    # Re-read AFTER the restore attempt: if HEAD/branch STILL mismatch, the
    # restore itself failed — say so loudly instead of implying a clean recovery.
    local head_restored branch_restored
    head_restored="$(git -C "$primary" rev-parse HEAD 2>/dev/null)"
    branch_restored="$(git -C "$primary" rev-parse --abbrev-ref HEAD 2>/dev/null)"
    if [ "$head_restored" != "$head_before" ] || [ "$branch_restored" != "$branch_before" ]; then
      echo "FATAL: restore FAILED — repo left at ${branch_restored}@${head_restored} (wanted ${branch_before}@${head_before}); manual recovery required" >&2
    else
      echo "  : primary restored to ${branch_before}@${head_before}" >&2
    fi
    return 4
  fi
  if [ "$status_after" != "$status_before" ]; then
    echo "FATAL: primary working tree changed during the external run." >&2
    echo "  Inspect with 'git -C \"$primary\" status'; not auto-reverted." >&2
    return 4
  fi
  return "$rc"
}
