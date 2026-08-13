# Meetup: Desenvolvimento com SDD e Harness no workflow de agentes

Tech talk (40 min + Q&A) on Spec-Driven Development and agent harness workflows.

## Deck

Live reveal.js deck — open `presentation/index.html` in a browser, or serve it:

```bash
cd presentation
nohup python3 -m http.server 8931 --bind 127.0.0.1 > /tmp/deck-server.log 2>&1 & disown
# http://127.0.0.1:8931/index.html
```

reveal.js is vendored locally (`presentation/lib/`) for offline safety. Google Fonts
(Open Sans) is the only network dependency, with `system-ui` fallback.

### Export

`presentation/meetup-sdd-harness.pptx` — Google Slides-compatible export (24 slides,
16:9, full-bleed PNGs, animations frozen). Not text-editable; present the live deck for
true animations.

## Contents

- `presentation/` — reveal.js deck (`index.html`, `deck.css`), images, talk-track
  (`meetup-sdd-harness.md`), and the PPTX export.
- `handoff/` — session handoff + learnings log.

## Notes

- Slide copy is em-dash-free by design (verify after edits:
  `grep -n '—' presentation/index.html` should return nothing).
- Generated imagery carries the design tokens: bg `#0a0e17`, cyan `#22d3ee`,
  magenta `#ec4899`; Open Sans 300–800.
