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

## Second auto-pilot pass

### Window chrome / layout

- [ ] No "X" close button in the upper right of any page (settings,
      detail, library, search). Dialogs still have their close.
- [ ] Home page has no Adw.HeaderBar — the search/library/profile/
      settings buttons live as a slim row above the rails.

### Episode tiles

- [ ] An episode in Continue Watching shows the show name as the
      primary label and "S01E04 · Episode Title" as the subtitle.
      Search results for an episode show the same.

### Detail page

- [ ] Mark Watched button on the detail page flips the local
      watched state, toasts "Marked as watched", and the item moves
      out of Continue Watching after a home reload. Mark Unwatched
      reverses it.

### Settings → Appearance

- [ ] Display Size combo row offers Small / Default / Large /
      Extra Large; selecting one rescales the global font size live
      and persists across launches.

### Search empty state

- [ ] "Type to search" label is centered and small, not stretched
      to the size of a tile.

### Setup

- [ ] Fresh install: Done lights up after creating a profile even
      if no source is added. A "Skip — set up sources later" link
      appears below the main buttons.

### Home empty state

- [ ] If you sign out of every source on a fresh profile, home
      flips to an Adw.StatusPage with an "Open Settings" button.

### Auto-play next

- [ ] Finishing an episode pops a fullscreen Up Next overlay with a
      10-second countdown. Cancel exits to home; Play now starts the
      next episode immediately. Letting the timer run does the same.

### Library sort

- [ ] In each library tab, a sort menu next to the source chips
      offers Recently added (default), A–Z, Newest first. Switching
      sort rearranges the visible items without a refetch.

### Settings → Privacy

- [ ] "Clear search history" wipes the recent-queries chip row on
      the search page (until you do a new successful search).

### Subtitle scale

- [ ] During playback, open Subtitles and drag the size slider —
      subtitle font scales live. Marks at S/M/L/XL are clickable.

### Search type filter

- [ ] After a query returns results, the chip row "All / Movies /
      Shows / Music" appears above. Selecting one filters in-place;
      re-clicking the active chip stays selected (one is always on).

### Quit confirm

- [ ] Ctrl+Q opens "Quit Couch?" dialog instead of exiting straight
      away. Cancel keeps you running; Quit exits. Settings → About
      now also has a Quit row that fires the same dialog.

### Playback clock

- [ ] When the OSD is visible, top-right shows current time and
      "ends HH:MM" based on duration and current position.

### Continue Watching cleanup

- [ ] Mark Watched on an in-progress item, return to home — it's
      gone from Continue Watching. Items naturally finishing playback
      (eof-reached) and items at ≥95% progress also drop out.

### Persistent volume

- [ ] Volume Up/Down during playback survives a relaunch. Mute
      state is not persisted (cleared on next launch).

### Color scheme

- [ ] Settings → Appearance → Color Scheme switches Light / Dark /
      Follow system live and persists.

### Recently Added rail

- [ ] Home shows a Recently Added rail (between Watchlist and the
      per-type rails) populated from Jellyfin's Latest endpoint.

### Privacy

- [ ] Settings → Privacy → Clear local watch history wipes the
      cached resume positions for the active profile (server-side
      history untouched).

### Subtitle scale persistence

- [ ] Adjust the subtitle slider during playback, exit, replay
      another item — slider position and applied scale are restored.

### Detail backdrop

- [ ] The hero backdrop on detail pages is softly blurred so the
      poster + content reads as the foreground.

### Library + search polish

- [ ] Opening Library focuses the first tile once items load —
      D-pad navigation works without a tab.
- [ ] Search shows an Adw.Spinner with "Searching…" label while
      the query is in flight.

## Third auto-pilot pass (CLAUDE.md / phase-doc tracking)

### Detail page

- [ ] Genre pills appear below the meta line (capped to 6).
- [ ] "Directed by … · With …" line appears below the description
      when Jellyfin returns People.
- [ ] Disabled "Trailer" button sits next to Watchlist in the
      action row (placeholder until TMDB integration).
- [ ] "More like this" rail underneath the hero is populated from
      Jellyfin's Similar endpoint; auto-hides when empty.
- [ ] Resume button reads "Resume S02E04 — 23m left" for episodes
      with progress.

### Tile / rail polish

- [ ] Episode tiles show series name primary, season/episode and
      title secondary.
- [ ] Source badge is a compact circle with the source's display-
      name initial (so two Jellyfin servers don't both say "J").
- [ ] Continue Watching tiles show "yesterday / 3d ago / 2h ago"
      timestamps from Jellyfin's LastPlayedDate.
- [ ] Skeleton tiles show a shimmer animation instead of static
      gray.

### Library

- [ ] Type into the filter entry above the grid — items filter by
      title substring without a refetch. Esc clears the entry.

### Watchlist dedup

- [ ] If the same canonical title is on two sources, the watchlist
      stores it once (uses canonical_id when set).

### Profile picker

- [ ] "Last used" badge appears alongside Kid / Protected on the
      most-recently-active profile tile.

### Home

- [ ] Refresh button (between Library and the right-side icons) on
      the action row reloads all rails.

### Playback

- [ ] Codec failures (e.g., on a host without RPM Fusion's full
      ffmpeg) show a clear in-app message pointing at the install
      instead of a frozen loading screen.
- [ ] Settings → Playback → Auto-load subtitles (language) takes
      a code like "eng"; on next playback, mpv preselects a
      matching subtitle track if present.

### Settings

- [ ] About row subtitle now reads "… · No telemetry".

## Fourth auto-pilot pass (TMDB / Trakt + screenshot fixes)

### Screenshot feedback fixes

- [ ] Rail focus rings no longer clipped at top, bottom, or first
      tile's left edge.
- [ ] Home action row shows "Library" with a grid icon as a pill
      button (clearly clickable, not a page title).
- [ ] Settings → Sources rows have a trash button; tapping opens
      a confirm dialog and removes the source on confirm.
- [ ] Tile source badge shows the bundled Jellyfin logo SVG
      instead of a single letter. Falls back to letter for any
      future provider that doesn't have a logo yet.

### TMDB integration (requires token in Settings → Integrations)

- [ ] Detail page on a Jellyfin item with a TMDB id shows an
      italic tagline under the title once the async fetch lands.
- [ ] Meta line gets a "★ N.N" rating prefix from TMDB.
- [ ] Trailer button activates and opens the YouTube trailer in
      the default browser when one exists.
- [ ] Without a token, detail pages look exactly as before
      (silent no-op).

### Trakt OAuth + scrobbling (requires client ID + secret)

- [ ] Settings → (Manage profiles) → Edit profile shows a "Trakt"
      row with Connect / Disconnect when the client creds are
      configured.
- [ ] Connect opens a dialog with a 6-character user code +
      verification URL. After authorizing on phone/desktop, the
      dialog closes and the row flips to "Connected".
- [ ] Playback fires scrobble_start, scrobble_pause on user
      pause, and scrobble_stop on exit. Verify on
      https://trakt.tv/users/<you>/watching during a session.
- [ ] Disconnect clears the per-profile token immediately.

## Fifth auto-pilot pass

### Rail focus + scroll

- [ ] Focused tile's outline isn't clipped at top, bottom, or
      first-tile left edge.
- [ ] D-pad down to a different rail then back up — the original
      rail's title scrolls back into view alongside the focused
      tile (was scrolling off the top before).
- [ ] FlowBox-based grids in Library and Search show the same
      outline + scale animation on focus that rails do.

### Trakt connect (FK fix)

- [ ] Settings → Manage Profiles → Edit → Connect Trakt completes
      the device-code flow without "FOREIGN KEY constraint failed".
      Tokens land in the new external_credentials table.

### Discovery rails

- [ ] Home shows a "Trending This Week" rail when a TMDB token is
      configured. Tiles are TMDB-derived (no provider_id).
- [ ] Tapping a Trending tile searches local sources for the
      title; opens the local detail page on a match, toasts
      "<title> isn't in your library yet" otherwise.
- [ ] Home shows a "Suggested for You" rail when the active
      profile has a Trakt token. Posters resolve from TMDB on
      load (cache-aware).
- [ ] Both rails auto-hide when the corresponding integration
      isn't configured.

### Detail enrichment + cache

- [ ] Opening a detail page hits TMDB once on first view (when
      a token is configured); revisits within 24h return cached
      results without an API call.
- [ ] Items missing local poster/backdrop fall back to TMDB
      images.

### Settings

- [ ] Profile rows now also show "Trakt ✓" alongside Kid /
      PIN-protected when applicable.
- [ ] Settings → Sources rows have a trash icon that removes the
      source after confirmation.
- [ ] Settings → Playback → "Auto-play next episode" switch
      disables the Up Next overlay when off.
- [ ] Settings → Integrations now reads "advanced override" and
      explains that distribution builds ship with the keys baked.

### Continue Watching ordering

- [ ] Items sort by last-played time (newest first) instead of
      in-item progress position.

### Playback navigation

- [ ] Pressing the Home key during playback exits to the previous
      screen (same as Back).

## Sixth auto-pilot pass

### Availability indicator on discovery tiles

- [ ] Each Trending / Suggested / Trakt-Watchlist tile shows
      either "✓ In library" (green pill, tooltip lists matching
      sources) or "Not in library" (subdued pill).

### Multi-source detail picker

- [ ] When the same canonical_id is on >1 configured source, the
      detail page shows a "Play from: <source>" MenuButton next to
      Play. Switching it routes Play through that source.

### Local taste clustering rail

- [ ] After watching a few items in a single genre, home shows
      "More <Genre>" rail filtered to that genre. Auto-hides when
      no signal.

### Profile recovery code

- [ ] Setting a PIN on a profile pops a one-time dialog showing
      a "AB12-CD34-EF56-7890"-style recovery code with "I've
      saved it" confirm.
- [ ] PIN entry dialog has a "Forgot PIN — use recovery code"
      link that walks through verify → set new PIN.

### Trakt watchlist rail

- [ ] Profile with a connected Trakt token sees a "Your Trakt
      Watchlist" rail on home. Tiles get availability indicators.

### Subtitle delay slider

- [ ] Subtitles popover has a sub-delay slider (-5s to +5s) below
      the size slider. Marks at -3 / 0 / +3 are clickable.

### Library genre chips

- [ ] Each library tab shows a genre chip row when ≥2 distinct
      genres show up in the loaded items. Selecting a chip filters
      the visible grid; "All" clears.

### Show detail Smart Play button

- [ ] Opening a show detail rewrites the Play label to
      "Resume S01E03 — 12m left" or "Play S01E04" based on Jellyfin
      NextUp; Play hits that episode rather than the show.

### Source reorder

- [ ] Settings → Sources rows have ↑/↓ arrows. Tapping changes
      sort_order; affects merge order in rails and default in the
      multi-source picker.

### Setup wizard Trakt step

- [ ] First-run setup with Trakt creds configured shows a
      "Connect Trakt (optional)" button after a profile exists.
      Successful connect updates the label to "Trakt connected ✓".

## Seventh auto-pilot pass

### Library availability index

- [ ] Log line `provider-index built: NNN ids` appears once per
      session. Subsequent availability checks are instant.
- [ ] Items in the user's library show "✓ In library" on
      Trending / Suggested / Trakt Watchlist / TMDB-search tiles.
- [ ] Force a re-scan via Settings → Privacy → Refresh source index.

### Trakt history rail

- [ ] "Recently Watched on Trakt" rail surfaces items scrobbled
      across devices, posters fetched from TMDB, deduped to one
      tile per show.

### Playback OSD

- [ ] New "1×" pill opens a popover with 0.5/0.75/1/1.25/1.5/2×
      presets. Selected preset shows a bullet; speed persists
      across launches.

### Source feedback

- [ ] When a configured source returns errors, a banner appears
      on home: "Couldn't reach <name>" with a Retry button. Banner
      goes away on next successful query.

### Discovery activation

- [ ] Tapping a Trending / Suggested / search-augmented TMDB tile
      that's also in your library opens the LOCAL detail page
      (Play button works directly). If no source has it, the
      TMDB-only detail page opens.

### Settings

- [ ] Settings → Appearance → "Show Apps row on home" hides the
      placeholder commercial-streaming row.
- [ ] Settings → Home rails: 7 toggles for the discovery rails;
      switching any off hides it on next home render.
- [ ] Ctrl+, opens Settings.

### Profile picker

- [ ] Pressing 1-9 selects the corresponding profile by index.

### Search augmentation

- [ ] When local sources return <12 hits, TMDB results are
      appended below them with availability indicators on each.



- Diagonal-tear / shutter scanline artifact during playback on
  this VM (Mesa/Zink can't bind a pdev). Hardware target won't hit.
- libEGL warnings during startup. Cosmetic; from GTK and mpv each
  probing EGL.
