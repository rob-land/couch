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

---

## Resolution (same day)

All six findings fixed and re-verified with the same drive (three
consecutive clean runs; bottom-edge Down is now a pixel-identical
no-op):

1. **Focused card offscreen** → `CouchRail.align_focus()` scrolls the
   row so the focused tile is fully visible with a `PEEK_PX` slice of
   the neighbour on each side; the viewport's own scroll-to-focus is
   disabled (it fought the alignment).
2. **Heading scrolls out** / 3. **No stable vertical position** /
   4. **Orphan caption strips** → rails now center themselves in the
   page scroller on focus (deterministic per-rail position, heading in
   view, neighbours peeking). Root cause of the old chaos: the rail's
   `scroll_into_view` called a nonexistent GTK4 method and the
   AttributeError was silently swallowed — rail scrolling had been
   dead code, with the viewport default filling in.
   Two further traps: `get_child()` on a ScrolledWindow returns the
   auto-viewport, so bounds come back view-relative (add
   `adj.get_value()` — using them raw made alternate keypresses
   oscillate), and the align handler now logs instead of `pass`.
5. **Invisible focus** → Down past the last rail is trapped
   (keynav-failed → no-op) plus a window-level watchdog: focus landing
   on a scroller/viewport/None is handed back to the last focused
   tile.
6. **Uneven ring** → ring drawn *inside* the tile bounds
   (`outline-offset: -4px`): under `scale(1.05)` the old outside ring
   extended past the widget and got clipped by ancestor viewports —
   thin/missing top on landscape tiles. Inside the bounds it can't be
   clipped, at any scale or aspect.

---

## Pass 2 — the other pages (2026-08-02)

Same harness, extended to a page tour: home → detail → search → library
→ settings → profile picker, one screenshot per keypress (45 frames),
plus an automated "did this keypress change anything?" check. Findings
and fixes:

7. **Grids were completely unnavigable** (library, search, profile
   picker). Verified from both ends: key events reached the window and
   focus sat on a real grid tile, yet no arrow moved it. GtkFlowBox's
   built-in keynav does nothing here — with focus on the tile *or* on
   the GtkFlowBoxChild wrapper. Couch already owns its focus model in
   rails, so grids got the same treatment: `attach_grid_keynav()` walks
   the children using their real allocations (so it navigates exactly
   as the grid looks) and `append_grid_tile()` moves focus to the
   wrapper, where the existing `flowboxchild:focus > .couch-tile` CSS
   already drew the ring. Activation now rides `child-activated`.
8. **Library tabs all read "Newest first"** — the sort-menu loop reused
   `label` from the tab loop, so every ViewSwitcher tab was titled with
   the last sort key. Distinct loop variables.
9. **Library opened focused on the "Filter…" entry** — no visible ring,
   and Down couldn't escape the text widget, so the page looked dead.
   Focus now lands on the grid; the entry is one Up away.
10. **Pushed pages didn't take focus at all** (search, library,
    settings, setup, profile picker): pushing an `AdwNavigationPage`
    leaves focus on the covered page, so the new page showed no ring
    and keys still drove hidden widgets. New `input.ensure_page_focus()`
    claims focus on "shown" (preferring a page-chosen widget), and is
    a no-op on pop, where GTK restores focus itself.
11. **Home's focus watchdog stole focus from pushed pages** — during a
    push, focus goes None transiently and the watchdog (finding 5) hand
    ed it back to a hidden home tile, so typing in Search went nowhere.
    It now only reclaims while home is the visible page.
12. **Disabled/hidden buttons blocked traversal on the detail page** —
    an insensitive "Trailer" and an invisible source-picker still
    occupied grid cells, swallowing Right, so "Watched" was
    unreachable. Their FlowBoxChild cells now track visibility.
13. **Search: Down from the entry landed on the *last* filter chip**,
    and Up out of the results grid was a dead end. Both are explicit
    now (first chip; grid exit hands focus back to the chips).
14. **Any focused button now draws a ring** (`.couch button:focus`) —
    several header/settings controls had no focus indication at all.

Re-verified: the tour's only remaining no-op keypresses are legitimate
boundaries (last column of a grid, single-row action bar, Escape on the
root page), and the home-rails drive still passes unchanged.

---

## Pass 3 — field report follow-up (2026-08-02)

Three symptoms reported from real use, all reproduced headlessly:

15. **"Selection gets stuck, like multiple key presses are happening."**
    Root cause was the focus watchdog added in finding 5: `grab_focus()`
    drops focus to None for an instant, the watchdog saw that and
    restored the *previously* focused tile on the next idle — so every
    deliberate move raced against a snap-back. It now re-checks at idle
    time and only restores if focus is still nowhere useful. Two
    related hardening fixes: a stale alignment (queued by a tile the
    focus has already left) no longer scrolls its rail, and a
    `_last_tile` that has left the tree (a rail repopulating drops it)
    falls back to the first rail tile instead of focusing nothing and
    deadening the whole UI.
    Before: the rails drive scored 14/16/20/28 dead keypresses across
    runs. After: 11, three runs running, every one identical.
16. **Up/Down between rails stopped working once a rail was scrolled.**
    Geometric focus movement only considers what is on screen, so a
    neighbouring rail that had been scrolled along had no candidate at
    the current horizontal position. Rails now navigate explicitly and
    remember their own last-focused tile, so Up/Down lands where you
    left that rail (standard leanback behaviour).
17. **Down from the "Couldn't reach …" banner landed mid-rail.** Down
    out of any top bar (action row, sign-in banner, error banner) now
    goes to the first tile of the first visible rail instead of
    whatever happened to sit under the pressed button.

The Jellyfin connection failure itself is a server/network condition —
the banner and its Retry are working as designed; only the focus
behaviour around it was wrong.

---

## Pass 4 — smaller window / HiDPI (2026-08-03)

Two more from real use, both reproduced by running the harness at a
1330×770 logical output (the earlier passes only ever ran 1920×1080,
which is why they missed these):

18. **The focused tile's ring bottom and its last line of text were
    cut off.** `transform: scale(1.05)` is a render-time effect and
    reserves no layout space, so a focused tile grows ~2.5% of its
    height past its allocation top and bottom and the rail's scroller
    clips it. The 14 px of slack around the tile row wasn't enough for
    a ~500 px poster card — the ring's bottom edge and the year/"30m
    ago" line disappeared. `CouchRail.FOCUS_HEADROOM_PX` (28) now sizes
    that slack, and the scroller's minimum height includes it.
19. **The "Apps" rail was visible but unreachable.** Its placeholder
    tiles were `set_sensitive(False)`, and an insensitive widget can't
    take focus, so there was nothing for Down to land on. The tiles are
    focusable now and say what they are when activated ("Netflix isn't
    available yet"), Down from the last rail enters the row, Up leaves
    it for the rail above, and the row scrolls itself into view (the
    viewport's automatic scroll-to-focus is off because rails position
    themselves).

**Harness note:** the virtual keyboard must be re-created against the
*current* compositor. A holder left over from an earlier nested sway
still passes `pgrep`, so the drive silently sends keys nowhere and
every frame comes back identical — which reads as "nothing responds"
or, if you only count identical frames, as a suspiciously perfect
score. `diffcheck.py` now reports the size of each change so a frozen
UI and a tiny focus-ring move can't be confused, and the drives always
rebind the keyboard.

---

## Pass 5 — multi-source UX (2026-08-08)

Audited the multi-source path against the project's own design
principles rather than hunting for visual defects. Three gaps, all
fixed:

20. **"Resume should be sacred" wasn't honoured.** Every tile
    activation pushed a detail page, so the single most-used action on
    a TV cost an extra press each time. Continue Watching now plays
    immediately; Info (remote Info/Menu, `i` on a keyboard) opens the
    detail page for the focused tile, which is the usual 10-foot split
    between "play it" and "tell me about it".
21. **Plugin feeds were filed as movies.** Grayjay declared
    `Capability.MOVIES`, so PeerTube clips sat in the Movies library
    next to films. It declares `Capability.FEED` now and each feed
    source gets its own home rail named after the source, below the
    library rails.
22. **The same film on two servers appeared twice, with no choice of
    source.** Dedup and the "Play from" picker both required a TMDB
    id, which plenty of home libraries lack. Both now use
    `MediaItem.match_key` (canonical id, else normalized title+year,
    movies/shows only), and the picker falls back to a title search
    filtered by that key.

Also: tiles badged the plugin host, so several Grayjay sources all
showed a meaningless "G". The badge initials the source now.

**Harness lessons this round** (all cost a wrong "regression"):
- A section that mis-counts its keypresses poisons every later section
  — the tour now unwinds to Home between pages, and its detail-page
  step uses Info since OK on Continue Watching goes to the player.
- "Up once reaches the header" stopped being true when Up started
  stepping rail-by-rail; helpers must saturate rather than count.
- A check script that registers a stub provider must delete its source
  row afterwards, or the real app can't build a provider for it and
  comes up blank.
