# Open Source TV Streaming Box: Development Process

A detailed development outline for building an open source TV streaming box on a fresh Fedora Silverblue install on an Intel N100 mini PC. This assumes a single developer (you) working with Claude as a coding collaborator, testing on real hardware, with realistic part-time hours.

This document is a roadmap, not a plan. The order is opinionated but the dates are intentionally vague — projects of this scope take as long as they take, and committing to specific timelines tends to produce either rushed shortcuts or demoralizing slips. Use it as a sequencing guide and adjust based on what actually works.

---

## Phase 0: Foundation (Week 1)

The goal of this phase is a development environment you trust, a hardware setup that boots reliably, and a clear sense of how you'll work with Claude across sessions.

### Hardware setup

- Plug N100 mini PC into the TV via HDMI, connect a wired keyboard and mouse for initial setup, and a wired ethernet connection for installs.
- Verify BIOS settings: enable wake-on-LAN if you want remote wake, set boot order, disable secure boot if it causes friction with Silverblue (it usually doesn't, but worth knowing).
- Note the audio output options in BIOS — make sure HDMI audio is enabled, and consider what AVR or soundbar setup you'll be feeding into.
- Run a basic stress test (`stress-ng` from a live USB if you want) to confirm the unit is stable under load. N100s sometimes have flaky power supplies; better to find out before you've installed everything.

### Silverblue install

- Download Fedora Silverblue (current stable, whatever it is when you do this) and install with default options.
- After first boot, set up a regular user account (not the install-time admin), enable automatic updates in GNOME Settings, and run `rpm-ostree status` to confirm the system is in a known-good state.
- Familiarize yourself with the rpm-ostree workflow if you haven't used it before: `rpm-ostree install` for layered packages (requires reboot), Toolbox or Distrobox for everything development-related (no reboot, no system pollution).
- Consider whether you actually want Silverblue versus regular Fedora Workstation. Silverblue's image-based model is genuinely valuable for a "system I want to keep working" but adds friction for development. For this project, I'd argue Silverblue is right because the streaming box you're building should eventually run on a similarly stable base, and you want to develop in conditions close to production.

### Development tooling via Toolbox

- Create a development toolbox: `toolbox create --distro fedora dev`
- Enter it: `toolbox enter dev`
- Install development dependencies inside the toolbox:
  - `sudo dnf groupinstall "Development Tools"`
  - `sudo dnf install gcc python3-devel gtk4-devel libadwaita-devel meson ninja-build flatpak-builder pkg-config`
  - `sudo dnf install python3-gobject python3-pip` (for PyGObject development if you go the Python route)
  - `sudo dnf install rust cargo` (if you go the Rust route)
- Decision point: Python or Rust for the shell? Given your existing Clicker work in Python with GTK4, Python is the path of least resistance. Rust gives better performance and tighter binaries but adds learning curve. **I'd recommend Python for this project** unless you specifically want to learn Rust as part of the journey.
- Install Flatpak tooling: `sudo dnf install flatpak flatpak-builder`
- Add Flathub: `flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo`
- Install GNOME Builder as a Flatpak: `flatpak install flathub org.gnome.Builder`

### Claude development setup

- Install Claude Code on the N100 (assuming you'll do some of the work directly on the target hardware) or on a separate dev machine and SSH in for testing.
- Set up a project directory: `~/projects/lounge` (or whatever name you settle on) and initialize a git repo immediately. Push to a private GitHub or self-hosted Gitea repo for backups.
- Create a `CLAUDE.md` file at the project root that describes:
  - The project's purpose and constraints (open source TV shell, GTK4/libadwaita, target hardware, target users)
  - The architectural decisions you've made (single shell process, plugin-based providers, profile-aware queries)
  - Coding conventions (style, naming, comment expectations)
  - What's in and out of scope for the current phase
  - Known issues and active workarounds
- This file is for Claude to read at the start of sessions to maintain context across conversations. Update it as decisions are made.
- Start using `git commit` aggressively from day one. Small, frequent commits with good messages. You'll want this when something breaks two months in and you need to bisect.

### First milestone: hello world

- Write a minimal GTK4 + libadwaita app that opens a fullscreen window with "Hello, TV" centered. Run it on the N100, confirm it works at the TV's actual resolution, confirm fonts are readable from the couch.
- This is your sanity check. If you can't get this working in a day or two, the rest of the project is going to be painful — debug the toolchain before going further.
- Commit. Tag it as `v0.0.1-hello-world`.

---

## Phase 1: The Walking Skeleton (Weeks 2-4)

The goal of this phase is to have an end-to-end flow that's ugly but functional: turn on the box, see content from your Jellyfin server, play something, exit gracefully. You'd actively avoid using this for real, but it proves the architecture works.

### Jellyfin source provider

- Read the Jellyfin API documentation and pick the endpoints you need: `/Users/AuthenticateByName`, `/Users/{userId}/Items`, `/Users/{userId}/Items/Resume`, `/Items/{itemId}/PlaybackInfo`.
- Implement a Python class `JellyfinSource` that handles auth (username/password to start, Quick Connect later), library queries, resume queries, and stream URL resolution.
- Hardcode the server URL and credentials for now in a config file. Real auth flows come later.
- Test the source class from a Python REPL before plugging it into the UI. You should be able to call `source.get_continue_watching()` and get a list of media items back.
- Commit working source code with tests against your real Jellyfin server (make sure tests can be skipped when the server isn't reachable).

### Basic shell UI

- Build a single-window app with one screen: a vertical scrolling view containing a "Continue Watching" rail and a "Library" rail.
- Each rail is a horizontal `GtkScrolledWindow` with `GtkPicture` widgets for posters. Hardcode tile sizes and rail heights — you'll tune them later.
- Wire up D-pad navigation: arrow keys move focus between tiles, Enter activates. Use GTK's built-in focus traversal as a starting point; you'll customize later.
- Style it minimally with Adwaita's defaults plus a custom CSS file for TV-appropriate sizing (large fonts, big focus rings).
- Run on the N100, verify tiles render, posters load, focus moves correctly via keyboard arrows.
- This UI is ugly. That's fine. Don't polish yet.

### mpv playback integration

- Add `python-mpv` to your dependencies. Embed an mpv instance in your app via the `libmpv` render API into a `GtkGLArea`.
- When a tile is selected and Enter is pressed, get the stream URL from the Jellyfin source, pass it to mpv, play.
- Handle the basic playback events: pause/play (space), seek (arrow keys with modifier), exit playback (Escape returns to the home screen).
- This is finicky to get working — mpv's GTK integration has rough edges, and getting the rendering pipeline right (especially with hardware decoding) takes some experimentation. Plan for this to take longer than you expect.
- Test with several content types: 1080p H.264, 4K HEVC, content with various audio configurations. Verify decode is hardware-accelerated (`mpv --hwdec=auto-safe` or equivalent in the API).

### Resume and watch state

- When playback ends or is exited, report the position back to Jellyfin via `/Users/{userId}/Items/{itemId}/PlaybackInfo` (or the appropriate progress endpoint).
- Refresh the "Continue Watching" rail when returning to the home screen — items should reflect the new position.
- Handle the edge cases: what if playback ends naturally (mark watched), what if user exits early (save position), what if user seeks to within last 5% (mark watched). Jellyfin has conventions for this; follow them.

### Milestone: usable for Jellyfin viewing

- At this point, you can sit on your couch with a wired keyboard, navigate to a show, and watch it from your Jellyfin server. The UI is bad. Navigation is keyboard-only. There's no profile system. But the core loop works.
- Commit. Tag it as `v0.1-walking-skeleton`.
- Stop and use it for a week. Watch some shows. Notice every tiny annoyance — the focus ring is too subtle, the resume position is off by 3 seconds, the audio track defaults are wrong, scrolling feels wrong, etc. Write these down. They're your tuning list for later.

---

## Phase 2: Remote and Input (Weeks 5-6)

You can't actually use the system from the couch with a wired keyboard. This phase makes input work the way a TV deserves.

### Choose and acquire a remote

- The realistic options for an open-source TV box: a Bluetooth Android TV-style remote with mic ($30-60, generic brands), or a Flirc USB receiver paired with any IR remote you have.
- For the N100, Bluetooth is the right choice if your mini PC has Bluetooth (most do). Pair the remote, verify it shows up as a HID device, test that key codes are sensible.
- If you're going the Flirc route, install the Flirc GUI in a toolbox (it's an Electron app, packaged for various distros), pair your remote, map keys.
- Either way, the remote should produce standard keyboard events: arrow keys for D-pad, Enter for OK, Escape for back, F1-F4 or media keys for play/pause/volume.

### Input handling in the shell

- Implement a key-binding layer in your shell that translates raw key events into semantic actions: `ACTION_UP`, `ACTION_OK`, `ACTION_BACK`, `ACTION_HOME`, `ACTION_PLAY_PAUSE`, etc.
- The mapping is configurable per-remote. You'll have a default mapping plus the ability to override.
- Critical: focus management. When the user presses up/down on a list of tiles, focus should move predictably. GTK4's default focus traversal is okay but not great for grid-based layouts. You'll likely need to write custom focus logic for rails-of-tiles patterns.
- Make focus rings prominent. 4px border, accent color, 150ms transform-scale on focus to give the tile a small "lift." This is the single most-noticed UI element on TV; spend time getting it right.

### CEC integration

- Install `libcec` and `cec-utils` in a toolbox: `sudo dnf install libcec cec-utils`.
- Test that CEC works: `cec-client -l` should list adapters; if your N100 has HDMI-CEC support (most do via the Pulse-Eight chipset or built-in), you can send commands like `tx 10:36` (standby).
- N100s vary on CEC support — some include it natively, some don't. If yours doesn't, a Pulse-Eight USB-CEC adapter is $40 and works reliably.
- Add CEC integration to your shell:
  - Wake the TV when the box is woken.
  - Send "active source" command on app start to switch HDMI input to your box.
  - Optionally: forward TV remote button presses (if the user uses the TV remote via CEC) into your shell's input handling.
  - Send "standby" to the TV when the box goes to sleep.

### Milestone: couch-usable

- You can now sit on your couch, pick up the remote, and operate the system. This is a meaningful milestone — the project is "real" in a way it wasn't with a keyboard.
- Commit. Tag it as `v0.2-remote-input`.
- Use it for another week. Note every place where the remote experience is annoying.

---

## Phase 3: Profile System (Weeks 7-9)

The profile system is the foundation for everything that comes later — kid mode, per-user discovery, account-bound sources. Build it before adding more features that would need to be retrofitted.

### Profile data model

- Define a `Profile` class with: id, name, avatar (path or URL), pin_hash (nullable), is_protected (bool), max_content_rating (nullable, used for kid profiles), source_credentials (dict of source-id to auth blob).
- Store profiles in SQLite at `~/.var/app/[your-app-id]/data/profiles.db` (or wherever Flatpak's data directory ends up — check this before committing to a path).
- Implement `ProfileManager` GObject with signals for `profile-changed`, `profile-added`, `profile-removed`. The manager owns the current-profile state.

### Profile picker UI

- On app start, show a profile picker: tiles for each profile, big and friendly. Match the aesthetic of Netflix/Disney+ profile pickers.
- Tap a profile to enter. If protected, show the PIN entry screen first.
- The PIN entry is a numeric on-screen keypad — D-pad navigable, OK to enter digits. Show dots for entered digits. After 4 digits, submit. Wrong PIN: shake animation, clear, allow retry. After 3 wrong attempts, 60-second cooldown.
- PIN hashing: use `argon2` via the `argon2-cffi` Python package. Don't roll your own.

### Profile-aware sources

- Refactor the Jellyfin source to be profile-aware: each call takes the current profile context, uses that profile's Jellyfin credentials.
- Store per-profile Jellyfin credentials in the profile's `source_credentials` blob.
- Add a setup flow: "Connect a Jellyfin server for this profile" — asks for server URL, username, password (or Quick Connect code).
- The Jellyfin user mapping matters: each TV profile is backed by a Jellyfin user, so watch state, library access, and parental controls all flow through Jellyfin's existing per-user model. You probably already have multiple Jellyfin users for your household; map them now.

### Profile switching

- Implement profile switching via a dedicated "Switch Profile" action (button on the home screen, or a remote button binding).
- Switching to a kid profile from an adult: free. Adult to adult: configurable (default no PIN). Adult/anything to a protected profile: PIN required.
- When switching, the entire UI rebuilds — different rails, different content, possibly different visual theme for kid profiles.

### Kid profile basics

- Kid profile config includes: max_content_rating ("TV-Y", "TV-Y7", "TV-PG", "PG-13"), allowed_sources (subset of the global source list), blocked_titles (explicit blocklist), allowed_titles (explicit allowlist that overrides rating filter).
- Filter the Jellyfin library queries by the rating cap. Items with missing ratings: hidden by default, with a "missing rating, hidden from kid profiles" surfaced in the parent's settings so they can review and mark them allowed.
- Build a kid-mode home screen variant: bigger tiles, fewer rails, no search, no settings tile. This is a different `AdwViewStack` page, not just a filter on the regular home.

### Milestone: household-ready

- At this point, your wife and kid can each have profiles, switching is gated appropriately, and the kid profile actually filters content.
- Commit. Tag it as `v0.3-profiles`.
- Demo it to your wife. Take her feedback seriously — she's your real user research.

---

## Phase 4: Source Plugin Architecture (Weeks 10-13)

The Jellyfin source has been hardcoded so far. Now refactor to make adding new sources easy. This is the architectural work that pays off across the rest of the project.

### Provider interface

- Define an abstract base class `MediaProvider` with methods: `authenticate(profile)`, `search(query, profile)`, `list_library(type, profile)`, `get_continue_watching(profile)`, `get_stream_url(item_id, profile)`, `report_progress(item_id, position, profile)`, `get_capabilities()`.
- Each method takes the active profile so the provider can scope its results appropriately.
- `get_capabilities()` returns a set of strings: `"movies"`, `"tv"`, `"music"`, `"podcasts"`, `"live_tv"`, `"search"`, `"recommendations"`. The shell uses these to decide which providers contribute to which UI surfaces.
- Refactor the Jellyfin source to implement this interface. Verify nothing regresses.

### Source manager and aggregation

- `SourceManager` owns a list of configured source instances (each one is `provider_class + config`). Multiple instances of the same provider are allowed (two Jellyfin servers, for example).
- `ContentAggregator` fans out queries across all relevant sources in parallel using `asyncio` (which integrates with GLib's main loop via `gbulb` or similar). Merge results, deduplicate by canonical ID (TMDB/TVDB), return ranked.
- Critical: results stream in as they arrive, don't block on the slowest source. The home screen should populate progressively, with skeleton tiles for pending sources.
- Test with one fast source (Jellyfin) and one artificially-slow source (a mock provider that sleeps 5 seconds). Verify the UI updates smoothly.

### Source management UI

- Settings → Sources screen: list of configured sources with status indicators (connected, offline, auth-expired).
- "Add Source" button opens a gallery: tiles for each available provider, grouped by category (Personal Media, Music, Video, Live TV, Free Streaming).
- Per-provider add flow: brief intro, auth step (with QR-code-and-device-flow where supported), naming step, confirmation.
- Removing a source asks for confirmation, removes from the database, kills any in-flight queries.

### Add the second source: Spotify

- Implement a Spotify provider using the Spotify Web API for metadata and `librespot` (via `python-librespot` or running `librespot` as a subprocess) for playback.
- Auth flow: OAuth device code. Show QR code linking to `accounts.spotify.com/pair`, poll Spotify's token endpoint, store the access token + refresh token in the profile config.
- Capabilities: `"music"`, `"search"`. Spotify's API supports search, playlists, library, recently played.
- Playback: streaming via librespot, playback control via a custom Now Playing screen (different from the video player UI).
- Test with your Spotify account. Verify Spotify Connect works — your phone should be able to hand off playback to the TV.

### Add the third source: YouTube

- Implement a YouTube provider with two backends: anonymous (no Google sign-in, uses `yt-dlp` for everything) and authenticated (Google OAuth, uses YouTube Data API for subscriptions/history).
- For the kid profile mode, implement the whitelist: per-kid-profile list of allowed channel IDs. The provider's `search` and `list_library` are filtered to only return content from whitelisted channels.
- Stream extraction via `yt-dlp` Python library. Pass the resolved URL to mpv. Handle the inevitable `yt-dlp` breakage gracefully (fall back to error message, log for debugging).
- Test on adult and kid profiles. Verify search is disabled on kid profiles in whitelist mode.

### Milestone: multi-source aggregator

- The home screen now mixes content from Jellyfin, Spotify, and YouTube. Profiles change which sources contribute. Discovery is happening from multiple places.
- Commit. Tag it as `v0.4-multi-source`.
- Use it for two weeks. Notice cross-source bugs (focus jumps between rails badly, deduplication misses some items, audio glitches when transitioning between video and music sources). Note them.

---

## Phase 5: Discovery (Weeks 14-17)

So far, the home screen is "what's in your library." Discovery adds "what should you watch next."

### TMDB integration

- Sign up for a free TMDB API key. Add a TMDB metadata service that the shell uses for: poster art (when source-provided art is missing), trending lists, similar-items lookups, content ratings.
- Cache TMDB responses aggressively in SQLite — most responses are good for 24 hours, some longer.
- Build the "Trending" rail on the home screen, populated from TMDB's trending endpoint.

### Trakt integration

- Implement a Trakt provider (or rather, an "augmenter" — Trakt isn't a content source but a recommendation/scrobbling service).
- OAuth device flow for setup. Per-profile Trakt accounts (if the user wants).
- Scrobble Jellyfin watches to Trakt (if the user has connected Trakt to that profile). For watches that already happen via Jellyfin's Trakt plugin, deduplicate — don't double-scrobble.
- Pull `/sync/recommendations` to populate a "Recommended for You" rail per profile.
- Pull `/users/me/watchlist` to populate a "Your Watchlist" rail.

### Local taste clustering

- Build a simple recommendation engine that runs on-device: take the last N watched items, pull their TMDB keywords/genres/origin countries, cluster them, generate named rails.
- Clustering can be very simple — group by overlapping keywords, take the top 3 clusters, name them based on shared keywords ("European Teen Dramas", "Slow-Burn Mysteries", etc.). The naming logic is brittle but works well enough; if you can't name a cluster meaningfully, hide it.
- Each cluster generates a rail of recommendations (TMDB items matching the cluster's keywords that the user hasn't watched). Show 8-12 per rail.

### Watchlist functionality

- Add a "+" button to detail pages that adds the item to a watchlist.
- Watchlist is per-profile, stored in your database, optionally synced to Trakt.
- Watchlist rail on home screen. Items become highlighted when they become available (e.g., a watchlist movie is now on a streaming service the user has).

### Detail page enhancements

- Expand the detail page to show: backdrop hero, title, year, runtime, rating, synopsis, cast (top 5-8 with photos), genres, similar titles rail, episode list (for shows), trailer playback (autoplay muted in background).
- Multiple action buttons: Play (primary), Watchlist (secondary), Trailer (tertiary). Show "Play from" picker only when multiple sources have the same item.
- Source attribution badges on the detail page: "Available on Jellyfin (Home), Hulu, Tubi" with the corresponding action for each.

### Milestone: discovery works

- The home screen is no longer just your library. Trending content, recommendations, watchlist, and taste clusters all populate the home rails. Detail pages are rich and informative.
- Commit. Tag it as `v0.5-discovery`.
- Use for a few weeks. The discovery quality will be mediocre at first; tune it based on what you actually find useful versus what produces noise.

---

## Phase 6: External Apps (Weeks 18-22)

Now add the ability to launch commercial streaming services that you can't integrate directly. This is a large phase because both the browser path and the Waydroid path have real complexity.

### Browser-based launching (first)

- Implement an "Apps" row on the home screen with tiles for each configured external service.
- Per-profile configuration: which apps appear, which URLs they launch, which browser profile they use.
- Launch via subprocess: `firefox --kiosk --profile [path] [url]` or equivalent for Chromium.
- Each service gets its own browser profile directory so logins persist independently.
- Press Home button on remote: kill or hide the browser, return to your shell. Killing is simpler; hiding requires being the compositor.
- For the first version, kill on home button. State is lost on each launch but the implementation is simpler.

### Waydroid setup (when you're ready for the harder path)

- Install Waydroid: this is non-trivial on Silverblue because Waydroid's standard install assumes mutable system. Options:
  - Run Waydroid in a privileged container/VM, with a custom integration to draw to your shell's display.
  - Use a Waydroid Flatpak (when/if it exists in usable form — check current state).
  - Step out of Silverblue's pure model and layer Waydroid via `rpm-ostree install` (works but adds friction).
- Honestly: this is the hardest deployment problem in the project. Plan for a week of just getting Waydroid running on Silverblue. Document what you learn for future-you.
- Once Waydroid runs, install your priority streaming apps via APK sideload or via Aurora Store. Test each one — some will work, some won't, some will require fingerprint spoofing.

### Waydroid integration

- Architecture decision: does your shell become the Wayland compositor (so it can manage Waydroid's surface), or does Waydroid run in a separate window your shell launches?
- The compositor path is harder but produces the smoothest UX. Frame this as a long-term goal; in the medium term, the launch-as-separate-window approach works.
- Launch Waydroid app, wait for it to appear, switch focus. On Home button, pause/exit the app, bring shell back to focus.
- Measure cold-start times. If Waydroid takes 15 seconds to launch from cold, find ways to keep it warm during expected use (start it in the background after an idle period, etc.).

### Deep linking (optional, advanced)

- For services that support deep links (Netflix, Disney+, Apple TV+ all do via Android intents), wire up the discovery system to launch external apps pointed at specific content.
- This requires a metadata source that maps "this item on TMDB → this content ID on Netflix" — JustWatch has this data via their API or via TMDB's streaming availability fields. Quality varies.
- Detail page: if Netflix is configured and the title is on Netflix, "Watch on Netflix" deep-links into Netflix's Android app at the title.
- This is the magic-feeling feature but it has long tail of broken cases — wrong show launched, deep link doesn't resolve, app crashes on weird input. Treat as polish, not core functionality.

### Milestone: full content access

- Commercial streaming services are now usable from the box. Quality is L3-capped (worse than native Apple TV) but functional. The seam between your shell and external apps is honest.
- Commit. Tag it as `v0.6-external-apps`.

---

## Phase 7: Setup and Configuration UX (Weeks 23-25)

Until now, configuration has been "edit JSON files manually" or "navigate the rough settings UI you built ad-hoc." Polish this into something a non-developer could survive.

### First-run experience

- On first boot of a fresh install, run a setup wizard: language → timezone → network (if not already configured) → "what services do you have?" → first source connection → first profile creation.
- Each step is a full-screen `AdwNavigationPage` push, with clear forward/back controls.
- Aim for "wife could complete this in 15 minutes if I weren't around." Test by actually having her do it.

### Settings UI

- Settings → all categories: Profiles, Sources, Display & Audio, Remote, Network, Updates, About, Advanced.
- Each category is an `AdwPreferencesPage` with `AdwPreferencesGroup` sections of `AdwActionRow`/`AdwSwitchRow`/`AdwComboRow`.
- Avoid jargon. "Stream Quality" not "Transcoding Profile." "Skip Intros" not "EDL Auto-Skip."
- Hide "Advanced" behind a toggle in About → "Show advanced settings." Power users can turn it on; everyone else never sees it.

### Companion phone app (stretch goal)

- A web-based control surface accessible from any phone on the network. Loads a page from the box's IP address, lets the user type text, search, configure new sources, etc.
- Implementation: a small web server in the shell process serving a JavaScript SPA, with the shell exposing a localhost-only API the SPA calls.
- This is genuinely a separate project. Maybe a month of work for a polished version. Worth it because text input on TV is miserable; entering Wi-Fi passwords, server URLs, search queries via phone keyboard is dramatically better.
- Defer if time-constrained, but know that the system feels much friendlier with this.

### Milestone: shippable to your household

- A non-technical user can complete first-run setup, navigate the UI, configure their profile, and use the system without your involvement.
- Commit. Tag it as `v0.7-setup-polish`.
- Actually deploy it as your household's primary TV setup. Live with it for a month. Fix what's broken.

---

## Phase 8: The Long Tail (Months 7-12)

After the major systems are in place, you spend several months on the things that aren't single big features but rather many small improvements. This phase is less linear; pick what bothers you most.

### Things in this bucket

- **Performance tuning**: home screen load time, source query parallelism, image loading, animation smoothness.
- **Accessibility**: large text mode, high contrast, voice control (if you decide to build it), screen reader integration (Orca works with GTK4 but needs testing).
- **Error handling**: every "what if this fails" case in the system. Network failures, server failures, API auth expirations, codec failures, DRM failures. Each one should produce a clear, recoverable user experience.
- **Localization**: at minimum, externalize all strings. Translate to whatever languages your household uses.
- **Music polish**: Now Playing screen with album art and track metadata, gapless playback, queue management, lyrics integration.
- **Live TV** (if you have an HDHomeRun or IPTV setup): Tvheadend integration, EPG display, DVR functionality.
- **Discovery improvements**: tune the recommendation algorithms based on what you find useful, add curated lists (Criterion, IMDB Top 250), refine the local clustering.
- **Jellyseerr integration**: request flow from detail pages, auto-approval, progress notifications.
- **Multi-room and casting**: Spotify Connect (already done if you did Spotify properly), DLNA push, Snapcast for multi-room audio.
- **Voice integration**: if you decide it's worth building, this is where it goes — Whisper.cpp for STT, push-to-talk on the remote, template-matched intents for the common 20 commands.
- **Backup and recovery**: SQLite backups, configuration export/import, "factory reset" flow.

### Cadence

- Weekly cycle: pick the most-annoying thing from the past week's use, fix it. Some weeks you fix three things; some weeks you fix one. Don't try to plan months in advance during this phase; respond to what actually causes pain.
- Continue committing aggressively. Tag releases monthly so you can roll back if something breaks.

---

## Phase 9: Sharing (Year 2+, if applicable)

If you decide to open-source this for other households to use:

### Things you'll need to do

- **License**: pick one (GPL-3.0 is conventional for this kind of project, but consider others). Add LICENSE file, headers in source files.
- **Public repository**: clean up the commit history if it's embarrassing, write a real README, set up issue templates, write CONTRIBUTING guidelines.
- **Distribution**: package as a Flatpak, submit to Flathub (or distribute via your own Flatpak repo).
- **Documentation**: install guide, configuration guide, provider-development guide for community contributions.
- **Community**: Matrix room or Discord, project website (even a basic one), some initial blog post or video to introduce the project.
- **Sustainability**: decide if you want donations (LiberaPay, Open Collective), sponsorship, or just a "no funding, hobby project" stance. Be clear about it.

### Realistic expectations

- The first year of public-ness is mostly people opening issues you don't have time to fix. The second year is when contributors might appear, if the project resonates. Don't expect this to be quick.
- Most open-source projects of this scope plateau at "small dedicated user base, occasional contributor, project owner does 90% of the work." That's a fine outcome if you're using it yourself anyway.

---

## Cross-Cutting Concerns

A few things that aren't phases but are concerns throughout the entire project.

### Testing strategy

- Unit tests for source providers (mock HTTP responses), data models, recommendation logic.
- Integration tests for the shell against a real Jellyfin server (in a Docker container, so tests can run in CI).
- Manual testing for UI changes — there's no good automated TV-UI testing framework. You're the test suite.
- Write tests for bugs as you fix them. Don't aim for high coverage; aim for "the bugs that already bit you don't bite again."

### Backup and version control hygiene

- Push to remote git often. The N100 could die; your laptop could die. Both dying simultaneously and losing the project is a recoverable horror story only if you've been pushing.
- Consider periodic database backups: a cron job that copies `profiles.db` and other state to a backup location.
- If you're using the system as your household's primary TV, treat the database with the respect it deserves — it has months of watch history, watchlist, settings.

### Working with Claude effectively

- Maintain `CLAUDE.md` as a living architecture document. Update it when you make significant decisions.
- For each new session, point Claude at `CLAUDE.md` first, then describe the specific task.
- Keep individual tasks small enough to fit in a context window comfortably. "Build the entire profile system" is too big; "implement the PIN entry widget with the keypad layout we discussed" is right-sized.
- When Claude produces code, read it before integrating. Don't accept code you don't understand. The first time something breaks, you'll need to debug it, and "I don't really know how this works" is a much worse position than "I read this and know what it does."
- Periodically ask Claude to review your codebase for consistency, dead code, missed edge cases. Treat these reviews as suggestions, not orders.

### The motivation curve

- Plan for the project to feel exciting for the first 6 weeks, then enter a long middle where progress feels slow.
- The thing that keeps projects of this scope alive is using them. If you're using your own work daily, fixing bugs feels meaningful. If you're not, every bug is just another reason to give up.
- Move to using the system as your primary TV setup as early as you can stomach (probably Phase 4 or 5). Don't wait for "good enough" — wait for "tolerable" and then iterate.
- Take breaks. A month off in the middle of a long project is fine. The code will still be there when you come back.

### The "should I keep going" check

- Every 3 months, honestly evaluate: is this project still worth the time? Compared to just buying an Apple TV 4K and a Plex client, are you ahead?
- For most of the first year, the honest answer is "no, but I'm doing this for the journey." That's a fine answer.
- If at some point the answer becomes "I'm doing this out of obligation, not enjoyment, and I'd rather just buy an Apple TV" — that's also a fine answer. Stop. The work you've done isn't wasted; it's a thing you built and learned from.

---

## What This Document Doesn't Cover

Some areas where you'll need to make judgment calls that this outline can't make for you:

- **Specific UI design decisions** beyond high-level patterns. Color palettes, exact spacing, animation curves — these come from iteration on real hardware, not from upfront planning.
- **Exact technology choices** at the margins. PyGObject vs. some other GTK4 binding, asyncio vs. trio, requests vs. httpx. These matter less than getting the architecture right.
- **Project naming, branding, and other identity questions.** "Lounge" was a placeholder I used in earlier conversation; pick whatever name resonates.
- **Whether to build voice, casting, multi-room, etc.** These are explicitly placed in Phase 8 because the decision depends on what your household wants. The basic architecture doesn't preclude any of them.

---

## Final Thought

The realistic outcome of following this outline: a working, household-usable open-source TV streaming box at month 7-9, with ongoing improvements through year 2 and beyond. It will be the best Jellyfin client your household has ever used and a respectable kid-mode YouTube experience. It will not be Apple TV 4K, and it will not be the polished "everything aggregated, all sources unified" vision that's easy to describe but takes years to deliver.

That's a real, valuable project. Build it.
