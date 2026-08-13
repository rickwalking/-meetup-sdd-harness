#!/usr/bin/env bash
# Scenario gate — every Cenário in docs/stories/*.feature must have a test
# named after it (it('Cenário: <nome>')). Deterministic: a scenario without a
# runnable test is a FAIL, never a review opinion.
set -euo pipefail
cd "$(dirname "$0")/.."

python3 - <<'PY'
import re
import sys
from pathlib import Path

scenario_re = re.compile(r"^\s*Cenário:\s*(.+?)\s*$")
test_re = re.compile(r"""it\(\s*['`]Cenário:\s*(.+?)['`]""")

scenarios = {}  # name -> feature file
for feature in sorted(Path("docs/stories").glob("*.feature")):
    # Enforcement follows the board: a story still in backlog is spec, not
    # yet a contract. Its scenarios become binding when development starts.
    story = feature.with_suffix(".md")
    status = "backlog"
    if story.is_file():
        m = re.search(r"^status:\s*(\S+)", story.read_text(), re.M)
        if m:
            status = m.group(1)
    if status == "backlog":
        continue
    for line in feature.read_text().splitlines():
        m = scenario_re.match(line)
        if m:
            scenarios.setdefault(m.group(1), feature.name)

tests = set()
for testfile in Path("test").glob("**/*.test.js"):
    for m in test_re.finditer(testfile.read_text()):
        tests.add(m.group(1))

missing = [(name, src) for name, src in scenarios.items() if name not in tests]
if missing:
    for name, src in missing:
        print(f"scenario gate: '{name}' ({src}) has no test named 'Cenário: {name}'")
    sys.exit(1)
print(f"scenario gate: {len(scenarios)} scenarios, all with matching tests")
PY
