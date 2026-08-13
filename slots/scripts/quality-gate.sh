#!/usr/bin/env bash
# Quality gate — measure each tool, compare against the committed ratchet
# baseline (_bmad/quality-baseline.json). The comparator is deterministic:
# metric drop, scope shrink, config-hash change or catalog-contract change all
# fail loudly with distinct exit codes. Never a silent pass.
# Fast lane: jscpd, knip, eslint-quality. Full lane adds stryker (mutation).
set -euo pipefail
cd "$(dirname "$0")/.."

LANE="${1:-fast}"
TOOLS=(jscpd knip eslint-quality)
[ "$LANE" = "full" ] && TOOLS+=(stryker)

fail=0
for t in "${TOOLS[@]}"; do
  case "$t" in
    stryker) pkg="@stryker-mutator/core" ;;
    eslint-quality) pkg="eslint" ;;
    *) pkg="$t" ;;
  esac
  ver=$(node -p "require('./node_modules/${pkg}/package.json').version")
  if ! python3 harness/scripts/quality/run_tool.py --tool "$t" \
      --catalog harness/assets/quality-tool-catalog.yaml \
      --project-root . --src src --lane "$LANE" > /tmp/slots-q-run.json 2>&1; then
    echo "FAIL  quality:$t (run)"
    sed 's/^/      /' /tmp/slots-q-run.json
    fail=1
    continue
  fi
  if python3 harness/scripts/quality/ratchet_check.py --tool "$t" \
      --output "_bmad-output/quality/$t.json" --tool-version "$ver" \
      --catalog harness/assets/quality-tool-catalog.yaml \
      --project-root . > /tmp/slots-q-check.json 2>&1; then
    echo "PASS  quality:$t"
  else
    echo "FAIL  quality:$t (ratchet)"
    sed 's/^/      /' /tmp/slots-q-check.json
    fail=1
  fi
done

[ "$fail" -eq 0 ] || exit 1
echo "quality: all tools pass ($LANE lane)"
