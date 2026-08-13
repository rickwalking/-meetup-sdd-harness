#!/usr/bin/env bash
# Hygiene gate — the vendored skills must never leak the origin project.
# No prefixed command names, no real project names, no legacy ticket ids.
set -euo pipefail
cd "$(dirname "$0")/.."

# Forbidden tokens are NOT hardcoded here (this repo is public). Set
# SLOTS_FORBIDDEN_TOKENS to an alternation regex to run the leak scan locally, e.g.
#   SLOTS_FORBIDDEN_TOKENS='origin-|realproj|TKT-[0-9]' bash scripts/hygiene-gate.sh
# Unset -> token scan skipped; the skill-copies sync check below still runs.
DIRS=(.opencode/skills .claude/skills harness)

found=0
if [ -n "${SLOTS_FORBIDDEN_TOKENS:-}" ]; then
  for dir in "${DIRS[@]}"; do
    [ -d "$dir" ] || continue
    if grep -rEn "$SLOTS_FORBIDDEN_TOKENS" "$dir" 2>/dev/null; then
      found=1
    fi
  done
fi

# Sync check: the two runtime copies must be identical.
if [ -d .opencode/skills ] && [ -d .claude/skills ]; then
  if ! diff -r .opencode/skills .claude/skills > /tmp/slots-skills-diff.log 2>&1; then
    echo "skill copies diverged (.opencode vs .claude):"
    cat /tmp/slots-skills-diff.log
    found=1
  fi
fi

if [ "$found" -ne 0 ]; then
  exit 1
fi
echo "hygiene: clean"
