# Couch — CLAUDE.md

## What this project is

Couch is an open source 10-foot TV streaming shell aimed at Linux
mini-PCs (reference target: Intel N100 + Fedora Silverblue) plugged
straight into a TV. The MVP is a Jellyfin client with a polished
couch-friendly interface; the architecture supports adding more
sources (Spotify, YouTube, IPTV, etc.) as plugins, plus per-household
profiles with kid-mode content filtering.

App ID: `land.rob.couch`. License: GPL-3.0-or-later.

## Code quality

A core goal is well-structured, readable code that follows idiomatic Python (PEP 8) and GNOME / libadwaita conventions; the cohort-shared [`STYLE_GUIDE.md`](STYLE_GUIDE.md) layers on top. When existing code doesn't meet that bar, refactor rather than perpetuate the pattern.

## Current status

Phase 1 walking skeleton + Phase 2/3 foundations are scaffolded:

- Async loop, SQLite schema (`db.py`), models, paths.
- Provider system with abstract `MediaProvider` and a Jellyfin
  reference implementation: password auth, **Quick Connect**
  (initiate/poll/complete), library, search, resume, progress
  reporting.
- `SourceManager` + `ContentAggregator` (parallel fan-out, dedup,
  kid-mode filter).
- `ProfileManager` with PIN gating (argon2id, 60s cooldown after 3
  fails), kid profiles with rating cap, per-(profile, source)
  credentials.
- TV-styled CSS (large fonts, big focus rings, hover-disabled), tile
  + rail widgets with progressive load and skeletons.
- Pages: profile picker, home (rails + sign-in banner), library,
  search, detail, playback (libmpv via python-mpv), settings,
  first-run setup.
- Sign-in flows default to Quick Connect (`widgets/quick_connect.py`)
  with username/password as a "Use password instead" fallback. Both
  `AddSourceDialog` and `SignInDialog` host the same QC view.
- Kiosk session: `cage`-based wayland-session entry, systemd kiosk
  template, install script that wires GDM auto-login.

**Verified end-to-end**: first-run setup → add Jellyfin source →
Quick Connect pair → home rails populate with real content for the
signed-in profile.

**Pending**:

- Playback — needs `libmpv` on the host. python-mpv loads it via
  ctypes at module import, so a missing libmpv raises `OSError`
  (the playback page now catches both `ImportError` and `OSError`
  and shows an in-app message). On Silverblue:
  ```
  sudo rpm-ostree install mpv-libs
  sudo systemctl reboot
  ```
- Mpv currently uses its own window for rendering; embedding into
  `GtkGLArea` via the libmpv render API is the next refinement.
- Flatpak build hasn't been exercised yet against the new module
  layout (`pages/`, `widgets/`, `dialogs/`, `providers/`). The
  manifest still references the original scaffold module list — it
  will need updating before the first Flatpak build.

## Before making changes

Read [`STYLE_GUIDE.md`](STYLE_GUIDE.md) first when touching any of:

- Meson build files, the Flatpak manifest, or `requirements.txt`
- Anything under `data/ui/` or `data/icons/`
- New top-level Python files, or new modules under `src/<pkg>/`
- Imports — especially `import gi` / `gi.require_version`
- New launcher / `.in` substitution targets

The five-project unification (banter, clicker, finlit, jamjar, tonic)
established conventions that drift easily from intuition. A `Stop`
hook in `.claude/settings.json` runs `~/projects/style-check.py` and
will surface violations back at the end of each turn.

## Tech stack

- **Language**: Python 3.10+
- **UI toolkit**: GTK4 + libadwaita (PyGObject), Blueprint (`.blp`)
  templates compiled to `.ui` at build time and bundled via GResource
- **Build system**: Meson + Ninja
- **Packaging**: Flatpak (manifest:
  `build-aux/flatpak/land.rob.couch.json`), GNOME 50 SDK

## Source layout

```
meson.build                     Root build (APP_ID, conf, py_conf, subdirs)
build-aux/flatpak/
  land.rob.couch.json          Flatpak manifest
build-all.sh                    Multi-arch flatpak driver
fix-flatpak-deps.py             Tarball -> wheel patcher
requirements.txt                Python runtime deps
data/
  meson.build
  land.rob.couch.{desktop,metainfo.xml,gschema.xml}*.in
  icons/hicolor/{scalable,symbolic}/apps/land.rob.couch*.svg
  ui/
    meson.build                 blueprint-compiler + gnome.compile_resources
    land.rob.couch.gresource.xml
    *.blp                       Blueprint UI templates
po/
  LINGUAS, POTFILES.in, meson.build
src/couch/
  meson.build
  couch.in                     Launcher (Meson-substituted)
  const.py.in                   Build-time constants
  __init__.py, __main__.py, main.py, window.py
```

## Key conventions

- See [`STYLE_GUIDE.md`](STYLE_GUIDE.md) for the full cross-project
  convention reference (this is a sibling of banter, clicker, finlit,
  jamjar, and tonic).
- UI lives in `data/ui/*.blp`. Don't introduce inline `Gtk.Builder.new_from_string(...)`
  for new templates — author a `.blp`, register it in
  `data/ui/land.rob.couch.gresource.xml`, and use
  `@Gtk.Template(resource_path="/land/rob/couch/ui/<name>.ui")`.
- `gi.require_version` is declared once in `src/couch/couch.in`;
  sub-modules just `from gi.repository import …`.

## API credentials (TMDB / Trakt)

App-level credentials (the TMDB API Read Access Token and the Trakt
client ID + secret) identify Couch to the third-party services, not
the user. They're embedded in distribution builds, not asked of every
user. Resolution order at runtime (`src/couch/metadata.py`):

1. **Per-install override** in the SQLite settings table
   (`api.tmdb_token`, `api.trakt_client_id`,
   `api.trakt_client_secret`). Settable via
   *Settings → Integrations*. Useful for development, key rotation,
   or troubleshooting.
2. **Environment variable** (`COUCH_TMDB_TOKEN`,
   `COUCH_TRAKT_CLIENT_ID`, `COUCH_TRAKT_CLIENT_SECRET`). Convenient
   for `dev` toolbox launches without committing a build-time bake.
3. **Build-time constant** in `const.py` from the meson options
   `tmdb_token` / `trakt_client_id` / `trakt_client_secret`. This
   is what distribution builds ship with —
   `meson configure _build -Dtmdb_token=…` etc.

Empty strings count as unset at every layer. With nothing configured,
the corresponding integration silently degrades (TMDB enrichment
becomes a no-op, Trakt scrobbling never happens).

# CLAUDE.md

Project context for Claude across coding sessions. This file is the source of truth for architectural decisions, design principles, and the rationale behind them. Read this before making changes; update it when significant decisions are made or revised.

---

## Project Overview

An open source 10-foot TV streaming shell, designed for a self-hosted home media setup. Built on GTK4 + libadwaita, running on a Linux mini PC (target hardware: Intel N100, plugged into a TV via HDMI). The shell provides the primary interface for the household's TV consumption, replacing commercial streaming-box UIs (Apple TV, Roku, Google TV) with something that's privacy-respecting, locally-controlled, and aligned with the household's actual content sources.

The MVP is a shell that plays content from a Jellyfin server with a polished couch-friendly interface. The architecture supports adding more sources (Spotify, YouTube, IPTV, others) as plugins. The longer-term vision includes profile management, kid-mode with content filtering, discovery and recommendations, and integration with external services for content the household already uses.

**Working name:** placeholder — not committed to a final name yet.

**Target user:** the developer's household first. Other technical households who self-host their media stack (Jellyfin/Plex + *Arr + similar) as a possible later audience. Explicitly not aimed at the "I just want to watch Netflix" mainstream user — that audience is well-served by commercial streaming boxes and shouldn't be the design constraint.

---

## Core Design Principles

These are decisions made early that should be honored throughout the project. If a feature seems to require violating one of these, that's a sign the feature needs rethinking, not the principle.

### Content first, sources second

The user wants to watch *Severance*, not navigate to "Apple TV+ → Originals → Drama → Severance." The home screen presents content as first-class objects; the source (Jellyfin server, Spotify account, YouTube) is a small badge on the tile, not a top-level navigation choice. Source attribution appears where genuinely useful (on detail pages with multiple options, in the Now Playing info overlay, in Settings) but does not dominate the daily-use experience.

### Subtraction is the design

Most TV UIs fail by adding features rather than removing complications. Kodi's UX problem is that nobody told it "no." This shell takes opposite approach: every screen should answer "what am I picking right now?" in under a second, and every feature must justify its presence by appearing in the daily-use path of a real household.

### One job per screen

A TV UI is operated with five buttons (up, down, left, right, OK) plus back. Tabs, sub-tabs, and sidebars are signals that the screen is doing too much. Decompose into multiple screens with clear pushes and pops.

### No settings during the watching path

Audio track, subtitles, and quality are the only adjustments allowed mid-stream. Everything else (scrapers, library paths, transcoding profiles) lives in a Settings area visited rarely.

### Resume should be sacred

The single most-used action on a TV is "keep watching the thing I was watching." It deserves the top-left position on the home screen, always, and pressing OK on it should immediately resume — no detail-page intermediate, no "are you sure" prompt.

### Sensible defaults, no required configuration

First-run setup asks the minimum to get to working state. Three questions max: language, what services you have, and "scan this folder for personal media?" Then it works. Power-user configuration is reachable but never blocks the default path.

### Honest about seams

Where the system can't deliver a unified experience (commercial streaming services accessed via external apps, for example), the UX should be clearly different from native experiences rather than pretending otherwise. A user should always know whether tapping a tile will play inline or launch another app.

### Privacy by default

No telemetry. No cloud accounts required for any feature unless the feature inherently requires them (Trakt, Spotify). Data stays on the device or on the user's own home servers. When a feature requires a third-party account, that's clearly disclosed at setup, with a "skip" option that doesn't break the experience.

---

## Technical Architecture

### Stack

- **Language**: Python 3.11+. Chosen because the developer's prior projects (Clicker, Tonic) use this stack and the patterns are familiar. Rust would give better performance but adds learning curve.
- **UI toolkit**: GTK4 + libadwaita (latest stable). Custom widgets where libadwaita doesn't fit, but reuse Adwaita patterns wherever possible.
- **Bindings**: PyGObject. Has gotchas around `__gtype_name__` for custom widgets and asyncio/GLib threading; both already encountered and resolved in prior projects.
- **Async**: asyncio integrated with GLib's main loop via `gbulb` or similar. Source providers are async-native.
- **Video playback**: mpv via `python-mpv` with libmpv render API into a `GtkGLArea`.
- **Audio playback**: mpv for local files; librespot for Spotify; PipeWire for everything underneath.
- **Database**: SQLite for local state (profiles, watch history, source configs, watchlists, cached metadata). One database file in the app's data directory.
- **HTTP**: `httpx` (async-native, modern API). Cache responses where appropriate.
- **Build/packaging**: Meson + Flatpak. Target distribution is a Flatpak that runs on any Linux desktop, with the realistic deployment being Fedora Silverblue or similar atomic distro.
- **Target distribution**: Flathub eventually; private Flatpak repo or sideload during development.

### Why GTK4 + libadwaita instead of Qt/Kirigami or web tech

The previous design conversation explored this in depth. Key reasons:

- The HIG's content-first, opinionated-defaults philosophy aligns with the project's principles better than KDE's "every knob exposed" approach.
- libadwaita's adaptive widgets and design tokens give a coherent visual system without inventing one.
- Adwaita's defaults (large hit targets, generous whitespace, high contrast) translate well to TV viewing distance with relatively few overrides.
- Native performance matters at 4K HDR; web-based UIs have struggled here.

### Why not just write a Kodi skin?

Kodi's add-on architecture and UI conventions are deeply entwined with its everything-is-an-add-on philosophy. The simpler-is-better design intent of this project would fight Kodi at every turn. Building a fresh shell on top of mpv (which is what Kodi uses anyway) is more work upfront but produces something more aligned with the design goals.

### Component architecture

```
┌─────────────────────────────────────────────────────────┐
│                      Shell (UI)                         │
│  - Profile picker, home screen, library, search         │
│  - Detail pages, playback overlay, settings             │
│  - Input handling (remote, keyboard, CEC)               │
└─────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────┐
│                   ContentAggregator                     │
│  - Fans out queries across all sources in parallel      │
│  - Merges results, deduplicates by canonical ID         │
│  - Ranks by configurable preference                     │
└─────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────┐
│                    SourceManager                        │
│  - Owns list of configured source instances             │
│  - Handles auth lifecycle, status tracking              │
└─────────────────────────────────────────────────────────┘
                            │
              ┌─────────────┼─────────────┐
              ▼             ▼             ▼
        ┌──────────┐  ┌──────────┐  ┌──────────┐
        │ Jellyfin │  │ Spotify  │  │ YouTube  │  ...
        │ Provider │  │ Provider │  │ Provider │
        └──────────┘  └──────────┘  └──────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────┐
│                    ProfileManager                       │
│  - Owns active profile state                            │
│  - Per-profile auth credentials, settings, watch state  │
│  - Signals profile changes to all subscribers           │
└─────────────────────────────────────────────────────────┘
                            │
                            ▼
                  ┌──────────────────┐
                  │  Local SQLite DB │
                  └──────────────────┘
```

### Source provider interface

Every source implements an abstract `MediaProvider` base class:

```python
class MediaProvider(ABC):
    @abstractmethod
    async def authenticate(self, profile: Profile) -> AuthStatus: ...
    
    @abstractmethod
    async def search(self, query: str, profile: Profile) -> list[MediaItem]: ...
    
    @abstractmethod
    async def list_library(self, content_type: ContentType, profile: Profile) -> list[MediaItem]: ...
    
    @abstractmethod
    async def get_continue_watching(self, profile: Profile) -> list[MediaItem]: ...
    
    @abstractmethod
    async def get_stream_url(self, item_id: str, profile: Profile) -> StreamInfo: ...
    
    @abstractmethod
    async def report_progress(self, item_id: str, position_seconds: int, profile: Profile) -> None: ...
    
    @abstractmethod
    def get_capabilities(self) -> set[Capability]: ...
```

Capabilities are a set of strings: `"movies"`, `"tv"`, `"music"`, `"podcasts"`, `"live_tv"`, `"search"`, `"recommendations"`, `"watchlist"`. The shell uses these to decide which providers contribute to which UI surfaces.

Every method takes the active `Profile` so the provider can scope results, apply per-profile filtering (e.g., kid-mode rating caps), and use the right credentials.

Multiple instances of the same provider type are first-class — a household with two Jellyfin servers configures two separate sources with different names and credentials.

### Data flow for a typical query

A user opens the home screen. The shell asks `ContentAggregator` for "Continue Watching" rail content for the active profile. `ContentAggregator` iterates configured sources whose capabilities include the requested data, calls `get_continue_watching(profile)` on each, awaits all results in parallel, merges them, deduplicates by canonical ID (TMDB or TVDB), sorts by last-watched timestamp, returns to the shell. The shell renders tiles. Slow sources don't block fast ones — results stream in as they arrive, with skeleton tiles showing where pending results will land.

### Profile-aware everything

`ProfileManager` owns the current-profile state and emits `profile-changed` signals. All UI components subscribe; when the profile changes, the entire UI rebuilds because the rail set itself differs by profile (kid profiles have different rails, not just filtered versions of adult rails). All source queries take the current profile. All scrobbling, watch history, and recommendation calls go to the current profile's accounts.

---

## UI Design Patterns

### Navigation structure

Three top-level destinations only:

1. **Home** — vertical scroll of horizontal rails (Continue Watching, Up Next, New in Library, recommendations, Apps row at bottom)
2. **Library** — personal media organized by type (Movies, Shows, Music, Podcasts, Photos)
3. **Search** — universal fuzzy search across all sources

Settings is reachable from a profile avatar in the top corner or a hold-the-menu gesture. Not a top-level destination.

### The "Apps" row

External services that can't be integrated as native sources (commercial streaming, services without good APIs) live in a dedicated Apps row at the bottom of the Home screen. Tapping a tile launches the corresponding app (browser or Waydroid Android app). This is the explicit front door for "open Hulu and browse" rather than pretending Hulu's content is available natively.

### Detail page

One screen with: backdrop hero art, title, single big Play button (resume-aware, labeled "Resume S2E4 — 23m left" or "Play"), secondary action row (Trailer, Watchlist, More Like This), and optional episode list rail for shows. No dropdown of stream sources, audio language pickers, subtitle pickers, video quality selectors visible by default — those are in an Options overflow.

When multiple sources have the same content (Jellyfin + Hulu both have *The Bear*), a small "Play from: Jellyfin ▾" picker appears. Hidden when only one source has it.

### Playback OSD

Four things visible: scrub bar, audio track, subtitles, "More" overflow. That's it. Up arrow reveals next-episode info; down arrow reveals subtitle/audio quick-toggles. Auto-play next episode at end of episode with a clearly visible cancel.

### Focus management

Focus is the cursor. The default Adwaita focus ring (subtle 2px outline) is too timid for TV viewing distance. Override with:
- 4px ring in accent color
- Subtle outer glow
- 150ms transform-scale to ~1.05 on focus, giving the tile a small "lift"
- Disable hover states entirely (they don't exist on TV)

Focus traversal across rails-of-tiles is the most error-prone interaction pattern. GTK4's default focus traversal is okay but not great for grid-based layouts. Custom focus logic is required.

### Theming

Adwaita has a CSS engine. Ship a "TV" stylesheet that overrides:

- Base font size to 18-20pt (from 11pt)
- Focus ring to 4px with 2px outer glow
- Row heights to 64-72px (from 48px)
- Button padding ~1.5x default
- Hover states disabled
- Transitions: `transform 150ms` on tiles, `opacity 200ms` on rail loading states

Settings → Appearance → Display Size lets users scale all of the above globally for accessibility (small screens, low vision).

### What deviates from the HIG

The HIG is content-first and content-focused, which aligns well, but a few conventions don't survive contact with a remote:

- **Header bars are gone or radically reduced.** Back is a hardware button on the remote; menu is reachable via long-press or via a profile-avatar in the top corner. A traditional GTK header bar with title and hamburger is wrong for TV.
- **Modal dialogs are minimized.** Most decisions become full-screen `AdwNavigationView` pushes rather than floating dialogs. Exceptions: PIN entry (truly modal/blocking), a few critical confirmations.
- **Hover states are meaningless.** Every interactive element needs a focus state as strong as a hover-plus-press combined.
- **Text input is hostile.** On-screen keyboards must be designed for D-pad use (grid layout, not phone QWERTY). Text input is avoided wherever possible — search supports voice, recent queries, predictive completion aggressively.

Settings screens are the one place the HIG works mostly unmodified — `AdwPreferencesPage` and friends translate fine to TV with just font-size bumps.

---

## Profile System

Profiles are how the household shares the device while keeping per-person watch state, recommendations, and content boundaries.

### Two distinct concepts

**Profiles** are *who is watching*. They affect what's shown, what gets resumed, what counts as "watched," and what recommendations appear. Profiles are a UX convenience.

**Locks** are *what's allowed*. They're an enforcement layer that gates content based on rules. A profile may be associated with a lock level, but the lock is the gatekeeper.

Keeping these separate matters: the profile is *who*; the PIN protects the *transition* to a higher-privilege profile.

### Profile model

```python
@dataclass
class Profile:
    id: str
    name: str
    avatar: Path | URL
    is_protected: bool  # requires PIN to enter
    pin_hash: str | None  # argon2id hash
    is_kid: bool
    max_content_rating: ContentRating | None  # for kid profiles
    allowed_sources: set[str]  # source IDs that this profile can use
    blocked_titles: set[str]  # canonical IDs explicitly blocked
    allowed_titles: set[str]  # canonical IDs explicitly allowed (overrides rating cap)
    source_credentials: dict[str, AuthBlob]  # per-source auth tokens
```

### Profile picker

On boot or wake, profile picker is the first screen — four big tiles with avatars and names, D-pad to select, OK to enter. This makes "who is watching?" the first interaction, before anyone sees content they shouldn't.

### PIN gating

- Selecting a kid profile from the picker: enter immediately, no PIN.
- Selecting an adult profile: PIN required if `is_protected` is true. Default for first adult profile is protected.
- Switching mid-session: same rules. Kid → Adult requires PIN. Adult → Kid is free. Adult → Adult: configurable, default is "no PIN between adult profiles."
- 4-digit numeric PIN, on-screen keypad. Hashed with argon2id.
- Three wrong attempts → 60-second cooldown.
- Recovery: longer recovery code shown once at setup, stored in user's password manager. No email reset, no security questions. Lose both → device reset.
- PIN protects profile *switches*, not individual content items. Inside an adult profile, no PIN prompts for individual mature content.

### Kid mode content filtering

Three categories of content, three enforcement strategies:

**Personal media (Jellyfin):** Filter by metadata rating. Kid profile config has a `max_content_rating`. Library queries, search, recommendations all respect the cap at query level — content doesn't appear grayed-out, it's simply not in the result set. Items with missing ratings: hidden by default (fail-closed). Whitelist override available for specific titles.

**Live TV / IPTV:** Channel-level whitelist or blacklist. EPG-based per-show filtering is unreliable; channel-level is the primary mechanism.

**YouTube:** See the YouTube section below — multiple modes ranging from channel whitelist to launching YouTube Kids via Waydroid.

**Commercial streaming apps via Waydroid:** Delegated to the apps' own parental controls. The shell can launch apps pre-pointed at kids modes where deep links allow, but cannot enforce from outside.

### Honest limits

These are documented for users at setup, not hidden:

- Motivated teenagers will get around any of this. The system is designed to keep accidental exposure away from young kids and make casual circumvention annoying. It is not a security boundary against an adversary in the household.
- Commercial streaming app enforcement is delegated. If the kid profile launches Netflix and Netflix is logged into the adult profile, it's relying on Netflix's own kid mode.

### Shared profile

A "Shared" profile for couple-watching is just another profile with its own watch state. Its recommendations come from the shared profile's own watch history (not from individual profiles). For Trakt, the shared profile defaults to no Trakt connection at all (local recommendations only), with a household Trakt account as an optional power-user setup.

---

## Sources

### Jellyfin (primary, MVP)

The first source and the one driving the architecture. Key endpoints:

- `/Users/AuthenticateByName` — username/password auth
- `/Users/AuthenticateWithQuickConnect` — Quick Connect auth (preferred for TV setup; no typed passwords)
- `/Users/{userId}/Items` — library queries
- `/Users/{userId}/Items/Resume` — continue watching
- `/Items/{itemId}/PlaybackInfo` — get stream info, including direct-play vs. transcode
- `/Sessions/Playing` and `/Sessions/Playing/Progress` — progress reporting

Each TV profile is backed by a Jellyfin user. The Jellyfin Trakt plugin handles scrobbling per-Jellyfin-user, so per-profile scrobbling works as long as each profile is mapped correctly.

For setup: prefer Quick Connect over password entry. mDNS discovery to suggest servers on the local network.

### Spotify

Web API for metadata (search, library, playlists, recently played) + librespot for actual playback. OAuth device-code flow for setup.

Spotify Connect integration: the box advertises as a Spotify Connect target via librespot. Phone hand-off works.

Now Playing screen for music is its own UI, not video chrome — fullscreen art, scrubber, queue, lyrics if available.

### YouTube

Two backends, configurable per-profile:

**Direct (anonymous):** yt-dlp for stream extraction, no Google sign-in, no subscriptions. Privacy-best, recommendations come from public trending data.

**Direct (authenticated):** Google OAuth device flow, YouTube Data API for subscriptions/history/library, yt-dlp for stream extraction. Full subscriptions and watch history.

**Via Invidious:** point at a self-hosted or public Invidious instance. Privacy-good, but adds maintenance burden when YouTube changes APIs. Power-user option.

For kid profiles, YouTube has separate modes (see YouTube Kids handling below).

### Future sources (planned)

- **Plex** (similar to Jellyfin, second-class citizen — Jellyfin is primary)
- **Emby** (similar)
- **Local files** (DLNA scan, direct folder mount)
- **Subsonic-compatible music servers**
- **IPTV via M3U/Tvheadend/HDHomeRun**
- **Free streaming (Tubi, Pluto, archive.org)**
- **Podcasts via RSS**
- **Bandcamp**

Each is a pluggable provider implementing the same interface. The Jellyfin source is the reference implementation.

### Provider plugin model

Built-in providers (Jellyfin, Plex, local files, M3U, YouTube, Spotify, Subsonic, Tubi, Pluto, podcasts) ship with the shell, are vetted, and update with the system.

Beyond that, a community provider repository — like Flathub but for media providers, or a curated subset of Kodi's add-on ecosystem. Community providers labeled clearly, with a "this is community-maintained" prompt on first install. Sandboxed where possible (separate processes, restricted permissions).

This preserves Kodi's extensibility (a real strength) while keeping the default experience clean.

---

## YouTube Kids Handling

YouTube is two products masquerading as one. Adult YouTube and YouTube Kids have fundamentally different content sets and moderation. Kid profiles get one of several modes:

### Mode 1: Channel whitelist (strictest, default for younger kids)

Parent selects allowed channels at setup. Kid sees rails for newest uploads from those channels. No search, no related videos, no recommendations beyond the whitelist. Kids hate it; parents sleep at night.

### Mode 2: Approximated kids mode

Regular YouTube API filtered by Made-for-Kids flag + Restricted Mode + a built-in blocklist. Looser than YouTube Kids but in the same neighborhood. Honest framing for parents: "this is our best approximation; it's looser than YouTube Kids."

### Mode 3: Restricted with parent oversight (older kids)

Adult-style YouTube with `safeSearch=strict`, watch history visible to the parent on adult profiles, channel subscriptions require parent approval. Training wheels for kids responsible enough to mostly self-regulate.

### Mode 4: YouTube Kids app via Waydroid

Kid profile's YouTube tile launches the YouTube Kids Android app. Sidesteps building moderation; trusts Google's. Loses unified UI (context switch into a separate app).

### Search on kid profiles

In whitelist mode: search disabled or limited to "search within whitelisted channels." Typing "fire truck" returns fire truck videos only from allowed channels.

### Watch history surveillance

Kid profile playback logs to a parent-visible history accessible from the adult profile's settings. This is surveillance, but it's surveillance the parent opts into about their own child, and it's a feature parents legitimately want. Clearly labeled as such, not hidden.

---

## Discovery & Recommendations

### Sources of recommendation data

- **TMDB** for metadata and similar-items (free API, decent recommendations from metadata similarity)
- **Trakt** for collaborative filtering (per-user accounts, optional, ~$30/year for VIP)
- **Local clustering** on watch history (privacy-best, runs on-device, reveals implicit taste clusters like "European Teen Dramas")
- **MDBList** for curated lists (Letterboxd Top 250, IMDB Top 250, etc.)

### Per-profile recommendations

Each profile gets its own watch history → recommendation pipeline. Mom's slow-burn mysteries, Dad's sci-fi, the shared profile's prestige drama all stay separate.

Kid profiles get simpler discovery: trending kid-appropriate content, new uploads from whitelisted channels, new episodes of shows they're watching, curated kids' lists. No collaborative filtering, no Trakt scrobbling.

### Discovery rails on home screen

- *Trending Now* — global trending (Trakt or TMDB)
- *Because You Watched [X]* — anchored to a specific recently-completed item
- *New on Streaming* — what's new on services the user has configured
- *Critically Acclaimed New Releases* — high-rated recent stuff matching genre preferences
- *Your taste clusters* — derived from watch history ("More European Teen Dramas")

### Inline availability badges

Every tile shows where the content is available: "On Jellyfin" (your server), "On Netflix" (streaming app you have), "Request" (not available, can request via Sonarr/Radarr), "Coming Soon" (not yet released). The badge tells the user what tapping the tile does.

### Multi-source detail pages

For an item available from multiple sources (Jellyfin + Hulu), the detail page has a single Play button defaulting to the best source (configurable preference, default "highest quality"). A "Play from" picker shows alternatives. Personal libraries take precedence over streaming.

### Trakt integration specifics

Per-profile Trakt accounts. Setup via OAuth device flow on TV (QR code + short code). Each adult who wants personalized recs needs their own Trakt account.

Free tier mostly works; VIP unlocks calendar, history depth, bulk features.

Scrobbling: server-side via Jellyfin's Trakt plugin for Jellyfin watches; client-side via direct Trakt API for non-Jellyfin sources (YouTube, Spotify, etc.).

Shared profiles default to no Trakt — local recommendations only. Don't try to be clever with dual-scrobbling.

Skip-Trakt is a viable option for any profile. Local clustering + TMDB metadata produces decent recommendations without it.

### Jellyseerr request integration

Detail pages have a "Request from Sonarr" tertiary action. One button → Jellyseerr API → auto-approval (if configured) → Sonarr grabs → episode appears in Jellyfin → detail page updates to show "Play" pointing at the local copy.

UI never mentions "Sonarr," "Radarr," "Jellyseerr," "indexers," or "quality profiles." User sees "Request" → "Requesting" → "Available."

Failure modes get plain-language errors ("Couldn't find a copy yet — we'll keep trying for the next 24 hours") rather than Sonarr's raw error messages.

Requests are disabled on kid profiles. Auto-approval defaults to enabled for adult profiles (configurable).

---

## External Apps (Commercial Streaming)

### The honest framing

Commercial streaming services (Netflix, Hulu, Disney+, Max, Prime Video) cannot be integrated as native sources. DRM (Widevine L1/L3), closed APIs, and licensing terms make this technically and legally impossible. The shell delegates to external apps.

### Two paths: browser vs. Waydroid

**Browser (Firefox/Chromium kiosk)**: Simpler operationally, web video DRM is L3-capped (480p-720p depending on service), most streaming sites have web UIs designed for mouse rather than D-pad. Worse UX for actual TV use, but easier to integrate.

**Waydroid (Android apps)**: Apps designed for TV (or at least D-pad-friendly) deliver better in-app UX. DRM cap is similar (L3), but generally hits slightly higher resolutions than browsers. Operationally heavier — Waydroid is a full Android container. Worth it for major services.

**Decision**: ship browser-based first (Phase 6 in roadmap), add Waydroid as preferred path for major services later. The browser path is the fallback for services without good apps.

### Quality reality check

L3 caps mean 480p-720p on Netflix/Hulu/Max/Prime. No 4K, no HDR. This is acceptable for many users but not all. Honest disclosure at setup: "for HD/4K on commercial streaming services, use a separate streaming device on a different HDMI input."

### Transition UX

Pressing Home on the remote returns to the shell from any external app. Implementation: shell intercepts the keypress, hides external app surface, shows home screen.

For the cleanest transition, the shell becomes the Wayland compositor managing app surfaces. Architectural decision deferred — initial implementation can launch external apps as separate windows; long-term goal is full compositor integration.

### Deep linking (optional)

Where supported (Netflix, Disney+, Apple TV+ all do via Android intents), the shell can launch external apps pointed at specific content. Requires a metadata source mapping TMDB IDs to streaming app content IDs (JustWatch, Reelgood, or TMDB's streaming availability fields).

Detail page: if the title is on Netflix and Netflix is configured, "Watch on Netflix" deep-links into the app at the title. Falls back to "open Netflix at home page" if deep link fails.

### What about unified search across services?

Search results group by source. "Available on" badges show what's where. For commercial services, results launch the app via deep link (or open the app at search query). No unified continue-watching across commercial services unless the Android Watch Next content provider can be made to work via Waydroid (uncertain, worth investigating).

Don't pretend the unification is more than it is. Apple TV's "TV" app does this with Apple's leverage and it's still rough.

---

## Hardware Target

### Reference hardware

- **Intel N100 mini PC** with 16GB RAM, 256GB+ NVMe, HDMI 2.0+, gigabit ethernet, Bluetooth, Wi-Fi 6. ~$150-200. Quiet, low-power, broad codec support, mainline Linux works flawlessly.
- **Alternative**: Rockchip RK3588 SBC (Radxa Rock 5C, Orange Pi 5 Plus). ARM, harder DRM situation, more variable mainline support, but cheaper and more open.

The reference development target is N100 because it has the fewest gotchas. ARM support is a goal but not a primary constraint.

### Critical hardware concerns

- **Cooling**: passively cooled where possible; small fan acceptable if quiet. Thermal throttling during 4K HEVC playback is a real risk on poorly-cased systems.
- **Standby**: aim for <2 second wake from idle. Often easier to never fully suspend — blank display, idle low-CPU. N100 idles at ~5-7W, which is fine.
- **HDMI-CEC**: required for "TV remote controls the box" UX. N100s vary on built-in CEC; fallback is a Pulse-Eight USB-CEC adapter ($40).
- **Audio passthrough**: Atmos/DTS:X/TrueHD passthrough through PipeWire is fiddly. HDMI handshake issues on wake are common. Plan for this to be its own debugging session.
- **HDR**: HDR10 passthrough works. HDR10+ rare. Dolby Vision impossible (proprietary). Disclose to users at setup.

### Remote

Default recommended remote: a Bluetooth Android-TV-style remote with a microphone. Generic brands $30-60. Pairs as standard HID device.

Alternative: Flirc USB receiver + any IR remote (universal, including Logitech Harmony if you have one).

CEC integration lets the TV's own remote control the box for basic playback.

---

## Voice (Future, Optional)

Voice on TV is doable on-device but quality matters more than checkboxes. The household's actual use case determines whether to build this.

### Architecture

- **Push-to-talk** on a remote with a microphone, NOT always-listening with a wake word. (Wake words in living rooms are unreliable due to TV audio interference.)
- **STT**: whisper.cpp with the base.en model. ~200-400ms transcription on N100.
- **Intent recognition**: template matching for the common 20 commands; optional fallback to a small local LLM (Phi-3 mini, Llama 3.2 3B, Qwen 2.5 3B) for natural phrasings.
- **TTS**: Piper if the system needs to speak back.
- **Latency target**: 2-5 seconds end-to-end. Worse than Roku's cloud-backed 1-2s, but in the usable range.

### Command tiers

**Tier 1** (must work, template-matchable, fast): play/watch [title], continue [title], pause/play, skip [intro|forward 30|back 10], subtitles on/off, volume, open [app], go home, search for [query].

**Tier 2** (LLM helpful): "play the new episode of [show]," "show me [genre]," "what's trending," "switch to [profile]."

**Tier 3** (LLM-required): "find movies with [actor]," "what's that show about [description]," general questions.

Ship Tier 1 only initially. Add Tier 2/3 only if usage justifies it.

### Alternative: Home Assistant integration

If the household runs Home Assistant, expose shell commands via HA's voice infrastructure rather than building voice into the shell directly. Lower effort, reuses existing voice setup.

---

## What Claude Should Know About This Project

### Code style

- Python 3.11+ idioms. Type hints everywhere. `dataclasses` for value types, `attrs` if more flexibility needed.
- Async/await for everything I/O bound. Sync code only for genuinely-fast operations (database access via SQLite, in-memory transformations).
- One class per file for major components; multiple related classes per file is fine for tight clusters.
- Docstrings on all public methods. Comment the *why*, not the *what*.
- No clever code. The next person to read this file will be future-me, six months from now, debugging a bug at 11pm. Optimize for legibility.
- Tests where they prevent regressions, not for coverage's sake.

### Architecture conventions

- Pure functions where possible. Side effects isolated to clear boundaries.
- No circular dependencies between modules.
- The shell talks to `ContentAggregator` and `ProfileManager` only — never directly to providers.
- Providers don't know about each other. Aggregation logic lives in `ContentAggregator`.
- UI components subscribe to GObject signals from manager objects; no polling.
- Errors surface via typed exceptions. Each provider wraps its API errors in `ProviderError` subclasses.
- All user-facing strings go through gettext from day one. Even if there's no translation yet, the infrastructure is in place.

### Things to avoid

- **Adding configuration knobs.** Every preference is a tax. Default to opinionated behavior; expose configuration only when there's a real user need.
- **Premature provider abstractions.** The provider interface should grow as new providers reveal common patterns, not be designed upfront for every possible source. Refactor when the third source needs the same thing.
- **Coupling UI to source specifics.** The detail page doesn't know whether content is Jellyfin or Plex. The home screen doesn't know whether the music is Spotify or Subsonic.
- **Heavy dependencies.** Each new library is something to maintain. Prefer the standard library or already-included deps where reasonable.
- **Reinventing libadwaita.** If a libadwaita widget exists for a use case, use it (with TV-appropriate styling overrides) rather than building custom. Custom widgets are last resort.

### Working with Claude

- Read this file at session start to refresh context.
- For each new task, the human will describe the specific scope. Stay within that scope unless the task can't be completed without venturing outside.
- Ask before making architectural decisions that would affect other parts of the codebase. Suggest, don't impose.
- When uncertain about an API or library behavior, say so. Don't confabulate. Test or look up the actual behavior.
- Output that creates files goes through `create_file` and is presented properly. Code snippets for the human to read inline are fine for small examples.
- Updating this file: when a significant decision is made or revised in conversation, propose an edit to CLAUDE.md to capture it. The human approves the edit before it's made.

---

## Roadmap Summary

Detailed roadmap is in `ROADMAP.md`. Brief version:

- **Phase 0** (Week 1): Toolchain setup, hardware, hello-world GTK4 app
- **Phase 1** (Weeks 2-4): Walking skeleton — Jellyfin source, basic shell, mpv playback, resume
- **Phase 2** (Weeks 5-6): Remote and CEC input
- **Phase 3** (Weeks 7-9): Profile system with PIN gating, kid profile basics
- **Phase 4** (Weeks 10-13): Source plugin architecture, add Spotify and YouTube
- **Phase 5** (Weeks 14-17): Discovery — TMDB, Trakt, local clustering, watchlist, rich detail pages
- **Phase 6** (Weeks 18-22): External apps (browser-based first, Waydroid later)
- **Phase 7** (Weeks 23-25): Setup UX, settings polish, optional companion phone app
- **Phase 8** (Months 7-12): Long tail — polish, accessibility, localization, music polish, live TV, voice if desired
- **Phase 9** (Year 2+): Public release if applicable

The realistic outcome: a working, household-usable system at month 7-9, with ongoing improvements through year 2.

---

## Honest Limits & Non-Goals

What this project will NOT do:

- **Compete with Apple TV 4K on UI polish** in v1 or even v2. The polish gap between commercial and open-source TV experiences is real and takes years to close. Aim for "household uses it daily" first.
- **Provide Netflix at 4K HDR.** L3 DRM caps make this impossible. Users who require 4K commercial streaming need a separate device.
- **Be a Roku replacement for non-technical users.** This is for households that already self-host. Setup involves real complexity even with polish.
- **Pretend external apps are unified with native sources.** The seam is honest. Apps row exists explicitly.
- **Ship anything that helps circumvent DRM.** No L1 hacks, no stream ripping from commercial services beyond what yt-dlp does for YouTube. Legal exposure plus moral hazard.
- **Beat Google/Apple at recommendations** in raw quality. They have collaborative filtering at planetary scale. The local approach offers different value (privacy, transparency, your-taste-not-engagement-optimization), not better-by-the-numbers.

What this project WILL do well:

- Best-in-class experience for personal media (Jellyfin, Plex, local files)
- Genuinely useful kid mode with real content filtering across multiple sources
- Music handling that treats music as first-class, not an afterthought
- Privacy-respecting telemetry-free experience
- Discovery that surfaces YOUR taste clusters with honest labels
- Cross-source watchlist and continue-watching where technically possible
- A platform extensible by community providers without compromising the default experience

These are the durable value propositions. Build toward them; don't get distracted competing with commercial systems on their strengths.

---

## Glossary

- **Shell**: the main UI application (this project).
- **Source / Provider**: a backend the shell pulls content from (Jellyfin, Spotify, YouTube). "Source" usually refers to a configured instance; "provider" usually refers to the code that talks to that kind of backend.
- **Capability**: a string describing what a source can do (`"movies"`, `"music"`, `"search"`).
- **Profile**: a household member's identity within the shell. Per-profile credentials, watch state, recommendations.
- **Canonical ID**: TMDB or TVDB ID, used to deduplicate the same content across sources.
- **External app**: a commercial streaming service (Netflix, Hulu) accessed via browser or Waydroid, not as a native source.
- **Detail page**: the screen shown when a user selects a content tile.
- **Rail**: a horizontal row of tiles on the home screen.
- **OSD**: on-screen display, the controls overlaid on video during playback.
- **CEC**: HDMI Consumer Electronics Control, the protocol for devices to control each other over HDMI.
- **DRM**: Digital Rights Management. Widevine is the relevant scheme for streaming services. L1/L2/L3 are security tiers; L1 is hardware-backed and required for HD on most services.

---

*This document evolves with the project. When uncertainty arises about why something is the way it is, the answer is here or it's missing — and missing is itself useful information.*
