#!/usr/bin/env bash
# Integrity gate — anti-gaming. Any NET-NEW match of the snapshot's
# integrity_patterns in an added diff line is a blocker: no new eslint-disable,
# no skipped tests, no autoUpdate outside the ratchet script.
set -euo pipefail
cd "$(dirname "$0")/.."

python3 - <<'PY'
import re
import subprocess
import sys

import yaml

snap = yaml.safe_load(open("_bmad/harness.yaml"))
patterns = snap.get("integrity_patterns") or []

diff = subprocess.run(
    ["git", "diff", "HEAD", "--", "*.js", "*.json", "*.sh", "*.yaml", "*.md"],
    capture_output=True, text=True, check=True,
).stdout
added = [l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]

hits = []
for line in added:
    for pat in patterns:
        if re.search(pat, line):
            hits.append((pat, line.strip()[:120]))

if hits:
    for pat, line in hits:
        print(f"integrity blocker: /{pat}/ in added line: {line}")
    sys.exit(1)
print(f"integrity: clean ({len(patterns)} patterns, {len(added)} added lines scanned)")
PY
