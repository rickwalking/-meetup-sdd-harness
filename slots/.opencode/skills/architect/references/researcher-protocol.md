# Research Protocol

Ported from the upstream project architect-skill, adapted to `_bmad-output/arch/`.

## Source priority

1. `docs/decisions/` / ADRs, `CLAUDE.md`, `docs/architecture/`, project `docs/plans/`
2. Official vendor docs / Context7
3. GitHub (org + reputable OSS)
4. Engineering articles
5. Reddit / gist — weak signal; label confidence LOW

## Parallel threads (one message, N subagents — READ-ONLY)

- `official-docs` — vendor + Context7
- `github` — implementations, issues
- `articles` — web search, blogs
- `community` — Reddit/HN summaries
- `repo` — this project's patterns, ADRs, existing modules

**Every research subagent is read-only: no writes, no edits, no parallel writes.**
Only the primary architect thread writes the synthesized outputs, serially, after
the fan-out returns.

## Rounds

1. Decompose the question into threads
2. Parallel gather (read-only)
3. Synthesize an option matrix (pros/cons/risk/effort/ADR fit)
4. Human checkpoint — pick or request more ideas
5. Update the arch plan; max **3** rounds default (`max_research_rounds` in config.yaml)

## Outputs

- `_bmad-output/arch/<id>.research.md`
- `_bmad-output/arch/<id>.options.md` (recommended option marked)
