# Couch — Quick start

An open-source 10-foot TV streaming shell. Built for a Linux
mini-PC plugged into a TV (reference target: Intel N100 +
Fedora Silverblue), driven by a Bluetooth Android-TV-style
remote with a D-pad. Plays your Jellyfin library natively;
launches external apps for the streaming services that can't be
integrated (Netflix, Hulu, etc.).

This is not a phone app. The whole UI is sized for viewing
distance: 18-20pt fonts, 4px focus rings, generous tile padding.

## Install

Couch's Flatpak isn't published yet — see the project README for
the meson + flatpak-builder one-liner. The first published target
is a kiosk session run via `cage` on Silverblue.

Once installed:

```bash
flatpak install --user rob-land land.rob.couch
```

(Pending publish — track the rob-land repo.)

## First-run setup

The setup page asks three things:

1. **Language** — what UI strings to use (po/ is empty for now,
   so this is forward-looking).
2. **Services you have** — which sources to wire up. Currently
   Jellyfin; later Spotify, YouTube, Subsonic, IPTV, etc.
3. **Scan a folder for local media?** — optional; pointed at a
   Movies / TV folder to add a Jellyfin-less local-files source.

For Jellyfin specifically, after picking it as a source:

- **Server URL** — discovered via UDP broadcast on port 7359 (the
  Jellyfin "find my server" protocol). Or type it.
- **Sign in** — Quick Connect is the default (the TV shows a
  6-digit code, you confirm it from any signed-in Jellyfin
  client). "Use password instead" toggles to a username +
  password form.

After setup the home screen has populated rails: Continue
Watching, Recently Added, Trending (via TMDB), recommendations.

## Daily use

Five buttons drive everything: D-pad (up/down/left/right) + OK.
Plus Back and Home on the remote for navigation, plus volume +
play/pause / fast-forward / rewind.

### Home screen

Vertical scroll of horizontal rails. The top-left tile is always
the *single most useful action*: the next thing to resume. OK on
it jumps straight into playback — no detail page intermediate.

Rails (in order of priority):

- **Continue Watching** — items where progress is between 5% and
  95% across all configured sources.
- **New in your library** — recently-added Jellyfin items.
- **Trending Now** — TMDB-driven; needs a TMDB token configured.
- **Because you watched X** — anchored on a recently-completed
  item.
- **Trakt Watchlist / Recommendations** — per-profile, needs a
  Trakt account.
- **Apps row** — external streaming services that can't be
  integrated natively. Tapping launches the corresponding app.

### Detail page

One screen per item:

- Backdrop hero art at the top.
- One big **Play** button (resume-aware: "Resume S2E4, 23m left"
  or "Play").
- Secondary actions: Trailer, Watchlist, More Like This.
- For shows: an episode list rail.

If multiple sources have the same content (Jellyfin + Hulu both
have *The Bear*), a small "Play from: Jellyfin ▾" picker appears
above the Play button. Personal libraries take precedence by
default.

### Playback

mpv is the player. On-screen display:

- Scrub bar with timestamp.
- Audio track selector.
- Subtitles toggle.
- "More" overflow (speed, quality, sleep timer, sub delay /
  scale).

Up arrow on remote shows next-episode info; down arrow toggles
the OSD. Auto-play next episode at end-of-episode with a 10-second
visible cancel countdown.

## Profiles

If your household has more than one person, profiles separate
watch history, recommendations, and content boundaries. See
[`profiles.md`](profiles.md) for setup, PIN protection, and
kid-mode content filtering.

## Where things are kept

| What | Path |
| --- | --- |
| Profile + source config | SQLite at `~/.var/app/land.rob.couch/data/couch/couch.db` |
| API tokens (per profile / per source) | libsecret (`couch.keyring`) |
| Image cache | `~/.var/app/land.rob.couch/cache/couch/` |
| Logs | `~/.var/app/land.rob.couch/data/couch/couch.log` |

## Notable limits

- **Playback embedding isn't wired up yet** — mpv runs in its own
  window for now. GtkGLArea + libmpv render API embedding is the
  next refinement.
- **Commercial streaming services are L3 DRM only** — Netflix /
  Hulu / Max / Prime cap at 480p–720p in browser/Android-app
  paths. There's no way around this in user space; for HD/4K on
  those, use a separate streaming box on a different HDMI input.
- **Flatpak manifest hasn't been exercised against the current
  module layout** — first build will likely need a manifest
  refresh; ride along with the meson tree until then.
- **The Apps row is browser-based first**, Waydroid second — both
  are roadmap items. Today the row exists but launches just open
  the configured external app's web UI.

## Reference hardware

Couch was designed for Intel N100 mini-PCs (~$150-200), passively
cooled or quietly fanned, plugged into a TV via HDMI 2.0+ with
Bluetooth + Wi-Fi 6. ARM (Rockchip RK3588) is supported in
principle but less tested.

Voice is on the roadmap as **push-to-talk** with on-device STT
(whisper.cpp + template-matched intents). Not always-on; the
living-room audio interference makes wake-word reliability
poor.
