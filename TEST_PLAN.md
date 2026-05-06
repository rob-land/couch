# Couch — Auto-pilot test plan (2026-05-06)

Things to spot-check after this auto-pilot run. Roughly grouped by
where to find them. Each item is independent; skip what you don't
care about.

## Startup / profile flow

- [ ] Launch Couch — last-active profile auto-enters (no picker step)
      if it's not PIN-protected. The "Switch profile" button in the
      home header still goes back to the picker.
- [ ] On the picker, the last-active profile tile is focused by
      default; pressing OK enters without a D-pad press.

## Detail page

- [ ] Pick a movie tile from a rail. The hero region shows poster
      on the left and title/meta/description/buttons on the right.
      Play and Watchlist are visible without scrolling at 1280x720.
- [ ] Long descriptions truncate with a "More" button; tap toggles
      expanded text and the button label flips to "Less".
- [ ] Tap Watchlist (or press "+" / "w") — toast appears, button
      label flips to "On Watchlist ✓". A "Watchlist" rail appears
      on home with that item.
- [ ] Tap Watchlist again — toast says "Removed", rail entry goes
      away.
- [ ] Press Esc / Backspace — pops back to home.

## Home

- [ ] Watchlist rail sits between Continue Watching and the type
      rails. Hidden when empty.
- [ ] Apps row at the bottom shows disabled tiles (Netflix, Hulu,
      Disney+, Max, Prime Video, Apple TV+, Paramount+, Peacock).
      Hover/focus shows "coming soon" tooltip.
- [ ] After a sign-in via the banner or settings, a toast appears
      ("Signed in to <name>") and rails reload with content.
- [ ] After exiting playback, Continue Watching reflects the new
      progress without a manual refresh.

## Library

- [ ] Library has Movies / Shows / Music tabs.
- [ ] If only one source is configured, no chip row appears.
- [ ] With multiple sources contributing items in a tab, an "All
      sources" + per-source chip row appears above the grid.
      Tapping a chip filters in-place (no re-fetch).

## Search

- [ ] Press "/" anywhere on home — search opens with focus on
      the entry.
- [ ] After a successful search (≥ 1 hit), the query is saved.
      Going back into search shows recent queries as pills above
      results when the entry is empty.
- [ ] Tap a recent pill — entry repopulates and the search re-runs.

## Playback

- [ ] Tap Play — Adw.StatusPage with spinner shows "Starting
      playback…" until the first video frame.
- [ ] OSD shows scrubber, "−10" and "+30" buttons (clearly
      labeled), audio/subtitle/sleep menu buttons, and exit.
- [ ] Volume Up/Down/Mute on the keyboard — flashes a "Volume:
      NN%" indicator on the OSD.
- [ ] Audio menu lists tracks; selecting one calls mpv aid=N.
      Subtitles menu has an "Off" entry plus tracks.
- [ ] Sleep menu offers 15/30/60/90 minutes, end of program,
      cancel. Selecting a preset shows confirmation; the timer
      eventually exits playback.
- [ ] Alt-tab away from the kiosk — playback pauses. Alt-tab back
      — playback resumes (only if it was auto-paused; manual pause
      stays paused).
- [ ] Esc exits playback and returns to home; Continue Watching
      now reflects the resume position.

## Help / About

- [ ] Press F1 or "?" — keyboard-shortcuts window opens with
      Navigation / Playback / General groups populated.
- [ ] Settings → About — opens Adw.AboutDialog with version,
      license, etc.
- [ ] Settings → Keyboard shortcuts — opens the help overlay.

## Robustness

- [ ] Disconnect from your Jellyfin server's network briefly
      (e.g., toggle wifi). Rails should show "Couldn't load — tap
      to retry" instead of staying as skeletons. Tapping retries.

## Known VM-only quirks (not bugs)

- Diagonal-tear / shutter scanline artifact during playback on
  this VM (Mesa/Zink can't bind a pdev). Hardware target won't hit.
- libEGL warnings during startup. Cosmetic; from GTK and mpv each
  probing EGL.
