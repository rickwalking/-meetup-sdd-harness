# HANDOFF — Meetup talk package: SDD & Harness (2026-07-30, session 2)

## Mission

Continue the meetup talk **"Desenvolvimento com SDD e Harness no workflow de agentes"**
(40 min + Q&A). This session applied two feedback rounds to the reveal.js deck and
exported a Google Slides-compatible PPTX. **State: deck complete, 24 slides, all
feedback applied and verified in-browser. Server live at
http://127.0.0.1:8931/index.html** (nohup, log `/tmp/deck-server.log`).

## What changed this session

**Round 1 — layout bugs:**
- Nav arrows: were `color:#000` (reveal.css default) on navy — invisible. Now cyan,
  13px base, neon glow (deck.css:417-429).
- Typographic slides now truly centered: reveal.js writes inline `display:block` on
  sections, which had silently killed the stylesheet flex centering. Fixed with
  `display:flex !important` + centered 74rem content column on
  `section:not(.slide--hero):not(.slide--split)` (deck.css:398-411). Hero/split stay
  full-bleed by design.

**Round 2 — copy edits (all in index.html):**
- Slide 1: times removed; "meetup técnico" → "Tech Talk".
- Slide 2: social handles are now real links (`<a target="_blank">`):
  github.com/rickwalking · linkedin.com/in/pedro-marins · instagram.com/pedromarins.ai
- Agenda: "Tempo" column removed.
- SDD divider: "A spec é o artefato, a documentação viva. O código é regenerável pelo
  artefato." — needed new `.display--wide` (26ch) variant; at 14ch the longer text
  wrapped to 7 lines and pushed the kicker **off the top of the screen** (hero-body is
  justify-content:flex-end, overflow escapes upward).
- CTA slide: kicker "Para segunda-feira" → "Um harness básico com um loop".

**Export:** `presentation/meetup-sdd-harness.pptx` (13MB, 24 slides, 16:9) —
full-bleed 1600×900 PNGs, fragments revealed, controls/progress/slide-number hidden,
animations frozen via injected CSS. Made with python-pptx (`pip install --user`, v1.0.2).
Not editable text; user accepted that. True animations are impossible in Google Slides
(its own animation system) — if fidelity matters, present the live deck.

## The big pains (solved)

- **reveal.js inline styles beat your stylesheet** — layout JS writes
  `display:block` on every section. Any slide-layout CSS touching `display` needs
  `!important` or it silently no-ops.
- **Playwright fragment verification is fiddly**: `Reveal.slide(h,0,-1)` updates
  indices but doesn't render fragments; batched `Reveal.next()` races the fade
  transition and overshoots slides. Reliable: inject CSS forcing
  `.fragment{opacity:1;visibility:visible}` or add `visible` class manually.
- **Foreground servers die by tool timeout** — `nohup ... & disown` always.
- **Screenshots land in repo root** — clean `deck-*.jpg` after verification.

## Landmines

- hero-body `justify-content:flex-end`: overflow escapes UPWARD (kicker dies first).
  Watch display max-width whenever copy lengthens.
- `presentation/` is **untracked on branch `fix/sync-reexec-new-installer`** —
  committing here mixes the talk with unrelated sync-installer work. Final home still
  undecided.
- `.playwright-mcp/` is MCP scratch — never commit.
- Never name real projects in deck copy (standing constraint).
- Em-dashes banned from slide copy: re-verify `grep -n '—' presentation/index.html`.
- Google Fonts is the only network dependency at talk time; fallback is system-ui.

## Next steps (in order)

1. User reviews the deck at http://127.0.0.1:8931/index.html (restart server if needed:
   `nohup python3 -m http.server 8931 --bind 127.0.0.1 > /tmp/deck-server.log 2>&1 & disown`
   from `presentation/`).
2. Iterate on new feedback.
3. Decide the final home for `presentation/`.
4. Optional: sync `meetup-sdd-harness.md` talk-track with this session's copy changes
   (it still has old copy: times, meetup técnico, divider text, CTA kicker).
5. Optional: upload the PPTX to Google Drive as the Google Slides backup.

## Verification

- `grep -c '—' presentation/index.html` → `0`
- `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8931/index.html` → `200`
- PPTX opens with 24 slides (python-pptx round-trip verified at creation)
