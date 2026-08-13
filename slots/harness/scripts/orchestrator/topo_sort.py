#!/usr/bin/env python3
"""topo_sort.py — deterministic story DAG resolver for `orchestrator` (P4).

The orchestrator drives the dev↔QA loop across an epic in DEPENDENCY ORDER. The
ordering must be deterministic and reproducible, so it is computed HERE (a tiny
stdlib-only helper) rather than left to the LLM to "sort in its head". The
workflow calls this and consumes the JSON.

Contract (BMAD story-id-agnostic, R8-4 — this is a REFRAME, not a port of
the upstream board/WIP orchestrator):

  Discovery
    Stories are discovered from `<root>/prd-docs/sprint-status.yaml`
    (`stories:` mapping). The in-scope set is every story whose `status` is one
    of DISCOVER_STATUSES = {ready-for-dev, in-progress}. `in-progress` stories
    are INCLUDED so a resumed/interrupted epic re-discovers its live work.

  Dependency edges
    From each in-scope story's own file `<root>/docs/stories/<id>.md`
    frontmatter key `depends-on: [<story-id>, ...]` (alias `blocked-by:`; the two
    are unioned). The ids are opaque strings — no ticket-id-shape assumption.
    Missing key  ⇒  the story is INDEPENDENT (no edges).

  Emitted JSON  ({order, queued, cycles, independent})
    order        topological order of the in-scope stories the orchestrator can
                 sequence (deterministic; alphabetical tie-break). Stories in a
                 cycle — or downstream of one — are NOT emitted here (they can
                 never start until the cycle is broken by a human).
    queued       in-scope stories with >=1 dependency NOT yet done/review
                 (DONE_STATES). "unmet deps ⇒ queued, not started." Evaluated
                 against CURRENT statuses, so it shrinks as the epic progresses.
    cycles       each detected dependency cycle as a member list, REPORTED
                 UNBROKEN (no auto-break) so the workflow can ESCALATE.
    independent  in-scope stories with no depends-on/blocked-by key.

`analyze()` is a pure function (no I/O) so it is unit-testable in isolation.

Usage:
    topo_sort.py [--project-root DIR] [--json]     # JSON is the default output

pyyaml is NOT guaranteed (the install.sh contract is bash+git+python3+rsync). We
prefer it and fall back to the stdlib-only yamlite loader shipped in scripts/lib.
Set FORCE_YAMLITE=1 to force the fallback path (used by the test fixtures to
exercise BOTH backends on a machine that has pyyaml).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Reach the shared stdlib-only yamlite fallback (scripts/lib/yamlite.py).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
if os.environ.get("FORCE_YAMLITE"):
    import yamlite as yaml  # type: ignore

    _HAVE_PYYAML = False
else:
    try:
        import yaml  # type: ignore

        _HAVE_PYYAML = True
    except ImportError:  # pragma: no cover - exercised on clean (no-pyyaml) machines
        import yamlite as yaml  # type: ignore

        _HAVE_PYYAML = False

# Statuses that put a story IN SCOPE for an orchestrated span.
DISCOVER_STATUSES = ("ready-for-dev", "in-progress")
# Statuses that count a DEPENDENCY as satisfied (it is complete or in review).
DONE_STATES = ("done", "review")
# Frontmatter keys that declare dependencies (unioned; blocked-by is an alias).
DEP_KEYS = ("depends-on", "blocked-by")


# ─── pure DAG core (no I/O — unit-testable) ─────────────────────────────────
def _tarjan_scc(nodes: list[str], succ: dict[str, list[str]]) -> list[list[str]]:
    """Iterative Tarjan SCC. `succ[n]` are the nodes n points TO. Returns the
    SCCs (each a list of member ids). Small graphs, but iterative so a pathological
    dep chain can never blow the recursion limit."""
    index_of: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []
    counter = 0

    for root in nodes:
        if root in index_of:
            continue
        # work stack of (node, iterator-position)
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, pi = work[-1]
            if pi == 0:
                index_of[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            succs = succ.get(node, [])
            if pi < len(succs):
                work[-1] = (node, pi + 1)
                nxt = succs[pi]
                if nxt not in index_of:
                    work.append((nxt, 0))
                elif nxt in on_stack:
                    low[node] = min(low[node], index_of[nxt])
            else:
                if low[node] == index_of[node]:
                    comp: list[str] = []
                    while True:
                        w = stack.pop()
                        on_stack.discard(w)
                        comp.append(w)
                        if w == node:
                            break
                    result.append(comp)
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
    return result


def analyze(
    scope: list[str],
    deps_by_id: dict[str, list[str]],
    status_by_id: dict[str, str],
) -> dict:
    """Pure resolver. `scope` = in-scope story ids; `deps_by_id[id]` = that
    story's declared dependency ids (already unioned across depends-on/blocked-by);
    `status_by_id` = status of EVERY known story (used to judge whether a
    dependency is satisfied). Returns {order, queued, cycles, independent}."""
    scope_set = set(scope)

    independent = sorted(s for s in scope if not deps_by_id.get(s))

    # In-scope dependency subgraph. pred[s] = in-scope deps that gate s;
    # succ[d] = in-scope stories that d unblocks. Self-loops kept (they are cycles).
    pred: dict[str, list[str]] = {}
    succ: dict[str, list[str]] = {s: [] for s in scope}
    for s in scope:
        in_scope_deps = [d for d in deps_by_id.get(s, []) if d in scope_set]
        # de-dup while preserving determinism
        seen: set[str] = set()
        uniq = [d for d in in_scope_deps if not (d in seen or seen.add(d))]
        pred[s] = uniq
        for d in uniq:
            succ.setdefault(d, []).append(s)

    # Cycles (SCCs of size>1, plus explicit self-loops), reported UNBROKEN.
    cycles: list[list[str]] = []
    for comp in _tarjan_scc(sorted(scope), succ):
        if len(comp) > 1:
            cycles.append(sorted(comp))
        elif len(comp) == 1 and comp[0] in pred.get(comp[0], []):
            cycles.append([comp[0]])
    cycles.sort()

    # Deterministic Kahn topo sort. Cycle nodes (and anything downstream of one)
    # never reach in-degree 0, so they fall out of `order` automatically.
    indeg = {s: len(pred[s]) for s in scope}
    ready = sorted(s for s in scope if indeg[s] == 0)
    order: list[str] = []
    while ready:
        n = ready.pop(0)
        order.append(n)
        newly: list[str] = []
        for m in succ.get(n, []):
            if m in indeg:
                indeg[m] -= 1
                if indeg[m] == 0:
                    newly.append(m)
        if newly:
            ready = sorted(ready + newly)

    # Queued: any dependency (in scope or not) that is not yet done/review.
    def dep_satisfied(d: str) -> bool:
        return status_by_id.get(d) in DONE_STATES

    queued = sorted(
        s
        for s in scope
        if any(not dep_satisfied(d) for d in deps_by_id.get(s, []))
   )

    return {
        "order": order,
        "queued": queued,
        "cycles": cycles,
        "independent": independent,
    }


# ─── I/O layer ──────────────────────────────────────────────────────────────
def _load_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text())
    except Exception as exc:  # noqa: BLE001 - fail loud, do not silently mis-order
        sys.stderr.write(f"topo_sort.py: ERROR parsing {path}: {exc}\n")
        raise
    return data if isinstance(data, dict) else {}


def _parse_frontmatter(text: str) -> dict:
    """Extract the leading `---` YAML frontmatter block from a story markdown
    file. No frontmatter ⇒ {} (the story is independent)."""
    if not text.startswith("---"):
        return {}
    lines = text.splitlines()
    # first line is the opening fence; find the closing fence
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}
    block = "\n".join(lines[1:end])
    try:
        data = yaml.safe_load(block)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"topo_sort.py: WARNING — bad frontmatter: {exc}\n")
        return {}
    return data if isinstance(data, dict) else {}


def _deps_from_frontmatter(fm: dict) -> list[str]:
    out: list[str] = []
    for key in DEP_KEYS:
        val = fm.get(key)
        if isinstance(val, list):
            out.extend(str(v) for v in val)
        elif isinstance(val, str) and val.strip():
            out.append(val.strip())
    return out


def load_project(project_root: Path) -> dict:
    """Read sprint-status + story frontmatter, then run analyze(). Fails loud if
    sprint-status.yaml is missing (the orchestrator has nothing to discover)."""
    sprint = project_root / "prd-docs" / "sprint-status.yaml"
    if not sprint.exists():
        sys.stderr.write(f"topo_sort.py: ERROR — no sprint-status at {sprint}\n")
        raise SystemExit(2)
    data = _load_yaml(sprint)
    stories = data.get("stories")
    if not isinstance(stories, dict):
        sys.stderr.write("topo_sort.py: ERROR — sprint-status has no `stories:` mapping\n")
        raise SystemExit(2)

    status_by_id: dict[str, str] = {}
    for sid, meta in stories.items():
        status = ""
        if isinstance(meta, dict):
            status = str(meta.get("status", "")).strip()
        status_by_id[str(sid)] = status

    scope = sorted(sid for sid, st in status_by_id.items() if st in DISCOVER_STATUSES)

    deps_by_id: dict[str, list[str]] = {}
    for sid in scope:
        story_file = project_root / "docs" / "stories" / f"{sid}.md"
        if story_file.exists():
            fm = _parse_frontmatter(story_file.read_text())
            deps_by_id[sid] = _deps_from_frontmatter(fm)
        else:
            # In-scope per sprint-status but has NO story file — we cannot read its
            # deps, so it defaults to independent + startable. That is a real risk
            # (a story with hidden dependencies would be run out of order), so WARN
            # loudly and name it rather than classify it silently. Visible-but-
            # flagged beats hidden.
            sys.stderr.write(
                f"topo_sort.py: WARNING — in-scope story {sid} has no file at "
                f"{story_file}; treating it as independent (deps unknown)\n"
           )
            deps_by_id[sid] = []

    return analyze(scope, deps_by_id, status_by_id)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Resolve the story DAG for orchestrator.")
    ap.add_argument(
        "--project-root",
        default=os.getcwd(),
        help="project root containing prd-docs/ and docs/stories/ (default: cwd)",
   )
    ap.add_argument("--json", action="store_true", help="emit JSON (this is the default)")
    args = ap.parse_args(argv)

    result = load_project(Path(args.project_root).resolve())
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
