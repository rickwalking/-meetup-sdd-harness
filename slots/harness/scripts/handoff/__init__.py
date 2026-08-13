"""Smart-handoff harness tooling (Claude Code SessionStart/Stop hooks).

Ported from the upstream project (smart handoff). Only the on-disk state root
differs: the upstream project used ``.agent/handoff/``; this module uses ``_bmad/handoff/``
(the single ``_bmad/`` state tree, per the harness-power-up plan §2/D3).
"""
