#!/usr/bin/env bash
# Harness gates — the single source of truth for "is this change acceptable".
# Every loop iteration (dev-story, qa) runs this. Failing = not done.
set -euo pipefail
cd "$(dirname "$0")/.."

fail=0
gate() {
  local name="$1"; shift
  if "$@" > /tmp/slots-gate.log 2>&1; then
    echo "PASS  $name"
  else
    echo "FAIL  $name"
    sed 's/^/      /' /tmp/slots-gate.log
    fail=1
  fi
}

gate "lint"         npm run lint --silent
gate "format"       npm run format:check --silent
gate "test"         npm run coverage --silent
gate "hygiene"      bash scripts/hygiene-gate.sh
gate "integrity"    bash scripts/integrity-gate.sh
gate "quality"      bash scripts/quality-gate.sh fast
gate "scenarios"    bash scripts/scenario-gate.sh

if [ "$fail" -ne 0 ]; then
  echo "GATES: FAIL"
  exit 1
fi
echo "GATES: PASS"
