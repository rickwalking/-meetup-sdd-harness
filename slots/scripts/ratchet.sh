#!/usr/bin/env bash
# Ratchet — the ONLY sanctioned way to raise the coverage floor.
# Runs coverage with autoUpdate (rewrites the thresholds in vitest.config.js
# to the measured values, rounded down) and then reminds you to commit.
# Never enable autoUpdate in gates.sh or on stage.
set -euo pipefail
cd "$(dirname "$0")/.."

npx vitest run --coverage --coverage.thresholds.autoUpdate=true

echo
echo "Floor raised in vitest.config.js. Review the diff and commit it:"
echo "  git diff vitest.config.js"
