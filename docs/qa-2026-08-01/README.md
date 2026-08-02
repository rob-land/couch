# Rails QA — synthetic Jellyfin drive, 2026-08-01

Method: couch run headless (sway/wlroots headless output, 1920×1080),
fed by a fake Jellyfin server (24 movies / 12 shows, titles chosen to
stress ellipsization; resume rail with progress). Focus driven with
arrow keys via a virtual keyboard, one screenshot per keypress
(37 frames). Harness lives in the zoetrope work scratchpad
(`couchqa/`: `fake_jellyfin.py`, `seed_couch.py`, `qa-drive2.sh`) —
rebuildable from this description; the fake server speaks the
suite_providers.aio.jellyfin endpoint subset.

This is the QA bar from `docs/hosted-by-zoetrope.md` before couch's UI
becomes the shared face for zoetrope. Findings, most severe first:

## 1. Focused card can sit partially offscreen
Walking right, the scroller moves just enough to reveal *part* of the
newly focused card: at the rail's far end the focused card (and its
focus ring's right side) is clipped by the viewport edge.
Evidence: `crop-ring-edge.png` (S11 "Mums" focused, right side cut).
Expected: the focused card is always fully visible — ideally at a
fixed column with the next card peeking (leanback convention).

## 2. Focused rail's heading scrolls out of view
Scroll-to-focus reveals the card but not the rail heading above it —
even for the *first* rail: Continue Watching's cards can be focused
with its heading scrolled off entirely.
Evidence: `crop-heading-missing.png` (CW card focused, no heading).
Expected: focusing any card in a rail reveals that rail's heading.

## 3. Focused rail has no stable vertical position
Across Down/Up walks the focused rail lands at the bottom edge, the
middle, or the top of the window depending on approach direction.
Expected (design intent): the focused rail sits at a consistent
vertical position, neighbor rails peeking above/below — i.e. rail-
aligned vertical scrolling, not free pixel scroll-to-widget. Fixing
this also fixes #2 and #4.

## 4. Orphaned caption strips from partially scrolled rails
Free pixel scrolling can leave a rail showing only its caption row —
floating "1990 / Longest Titl… / 1992" text with no artwork, directly
under the header. Reads as rendering garbage.
Evidence: `crop-orphan-captions.png`.

## 5. Focus can become invisible (Apps rail)
Two Downs past the Shows rail produced frames with no visible focus
ring anywhere (the placeholder Apps rail: dimmed/disabled tiles).
The user has no idea where they are. Skip unfocusable rails in D-pad
traversal, or ensure whatever holds focus draws a ring.
Evidence: `crop-apps-focus.png` (whole frame had no ring).

## 6. Focus ring uneven on landscape tiles
At 1080p the ring's top segment reads thinner than the sides (the
artwork's top edge crowds it); on the real TV/glasses it disappears
entirely (field report, 2026-07-31 — same complaint class as
zoetrope's pre-fix rings). Ring should be uniform thickness around
the whole tile including the caption block; check CSS outline
width/offset vs. the picture widget overlapping it.
Evidence: `crop-ring-landscape.png` (compare top vs left thickness).

## Non-findings (working as intended in this run)
- Title ellipsization: poster and landscape captions wrap to 2 lines
  and ellipsize correctly for every stress title in the dataset.
- Initial focus lands in the header; first Down enters the rails.
- Progress bars on Continue Watching render.

## Note for the zoetrope host (stage 2 of hosted-by-zoetrope.md)
A Wayland client that maps while the seat has **no keyboard** never
receives key events, even from virtual keyboards created later in
some paths — the QA rig only worked after holding a persistent
virtual keyboard open *before* couch mapped. The zoetrope panel host
must create its virtual input device before launching couch.
