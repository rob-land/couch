# Couch as zoetrope's hosted interface

Decided 2026-08-01. Full rationale and staged plan:
`beampro/docs/17-zoetrope-ui-spec.md` §8c (the zoetrope repo).

**Summary:** couch's UI — not a reimplementation of it — becomes the
media interface inside zoetrope (the AR-glasses spatial shell). Couch
runs unmodified as a fullscreen GTK client on a headless wlroots
output; zoetrope captures the output and projects it onto a flat or
curved panel in the spatial stage. Both shells showed the same UI bug
classes (focus-ring geometry, clipped titles, missing rail headings),
so the rails/browse/detail surface gets built and fixed once — here.

What couch will grow for this (small, each independently useful):

1. **Control socket** (extends `input.py`): d-pad/activate/back events
   as JSON lines over a local socket. Also the hook for a phone
   remote on the TV deployment.
2. **Playback handoff mode**: when hosted, "play" on stereo-3D content
   sends `(url, stereo report)` to the host instead of playing via
   libmpv; the host's per-eye theater renders it and reports progress
   back (couch's watch state stays the source of truth). 2D playback
   stays in-process.
3. (Only if needed after an on-glasses legibility check) a `glass.css`
   variant generated from the suite tokens for the additive display,
   where dark surfaces render as transparency.

**QA bar before the switch** (same list zoetrope was held to): the
focus ring fully encloses the focused card on every aspect; focus
never scrolls offscreen; titles ellipsize or wrap, never clip; a rail's
heading is visible whenever the rail is; the focused rail holds a
stable vertical position with neighbor rails peeking above/below.
