# Profiles

Profiles are how the household shares Couch while keeping
per-person watch state, recommendations, and content boundaries.
Each adult gets their own profile; each kid gets a profile with
a rating cap and an allow/blocklist.

Two concepts kept deliberately separate:

- **Profile** — *who* is watching. Drives recommendations, watch
  history, "Continue Watching" content.
- **Lock** — *what's allowed*. A PIN gates the transition into a
  more-privileged profile.

## Adding a profile

From the profile picker (the first screen on boot / wake), click
**Add profile**. The form asks:

- **Name** — what shows on the picker tile.
- **Avatar** — pick from a built-in set or upload an image.
- **Profile kind**:
  - **Adult, unprotected** — anyone can pick it from the picker.
  - **Adult, PIN-protected** — requires a 4-digit PIN to enter.
  - **Kid** — rating cap + per-source allowlist enforced; no PIN
    on entry from the picker (kids should be able to pick their
    own profile), but a PIN required to *exit* into an adult
    profile.

Once added, the profile shows on the picker tile grid. The first
adult profile is created during setup; you only see the picker
when there's more than one profile.

## PIN gating

- 4-digit numeric PIN, on-screen keypad.
- Hashed with argon2id; never stored in clear.
- **Three wrong attempts → 60-second cooldown.** No "forgot my
  PIN" recovery path: at setup you're shown a longer recovery
  code; store it in a password manager (Coffer works fine for
  this). Lose both and the device has to be reset.

When the PIN dialog appears:

- **Kid → Adult transition** — always, as long as some adult
  profile has a PIN. If the adult profile has none of its own, any
  grown-up's PIN will do.
- **Adult → Adult transition** — only if the target profile is
  PIN-protected.
- **Adult → Kid** — never (no protection on entering a kid
  profile).

- **Settings, Manage Profiles, Add Profile** — from a kid profile or
  the picker, any grown-up's PIN.
- **Editing a PIN-protected adult profile** — that profile's own PIN,
  unless you're already in it.

An adult profile *without* a PIN is open to whoever picks up the
remote after the last adult. Give every adult profile a PIN if that
matters to you.

The PIN protects profile *switches*, not individual content
selections. Inside an adult profile, no PIN prompts when you pick
an R-rated movie.

## Kid-mode content filtering

Three different content surfaces, three enforcement strategies:

### Personal media (Jellyfin)

Filter by metadata rating. Each kid profile config has a
`max_content_rating` (TV-Y / TV-Y7 / TV-PG / etc.). Library
queries, search, recommendations all apply the cap at query
time — content above the cap isn't returned, not grayed out.

Items missing a rating get **hidden by default** (fail-closed).
Whitelist overrides per-item if you trust the title but it lacks
metadata.

### Live TV / IPTV

Channel-level whitelist. EPG-based per-show filtering is
unreliable across providers, so the model is "kid sees this list
of channels; everything else doesn't exist."

### YouTube

YouTube's the trickiest. Per kid profile, pick one of:

1. **Channel whitelist** (strictest) — kid sees rails of new
   uploads from the channels you picked. No search, no related,
   no recommendations.
2. **Approximated kid mode** — adult API filtered by the
   `madeForKids` flag + safeSearch=strict + a built-in
   blocklist. Looser than YouTube Kids; honest framing.
3. **Restricted with parent oversight** — adult YouTube with
   safeSearch + a per-kid watch history surfaced on the parent's
   profile.
4. **YouTube Kids via Waydroid** — Couch launches the Android
   app pre-pointed at the kid profile. Loses the unified UI but
   delegates to Google's moderation.

### Commercial streaming apps

Delegated. Couch can't enforce parental controls inside the
Netflix / Disney+ app — those apps have their own kid profile
systems. The launch from the Apps row can pre-point at the kid
section where deep links allow.

## Honest limits

Documented upfront:

- **Motivated teenagers will get around any of this.** The system
  is designed to keep accidental exposure from young kids and
  make casual circumvention annoying. It's not a security
  boundary.
- **Commercial-app enforcement is delegated.** If a kid profile
  launches Netflix and Netflix is logged into the adult Netflix
  profile, Netflix's own kid mode is what's gating the content.

## Shared profiles

For couple-watching, create a **Shared** profile (not a kid, not
PIN-protected). It has its own watch history that's distinct
from either individual's. Its recommendations come from *its
own* watch list, not from a merge of the two.

For Trakt: the shared profile defaults to no Trakt connection at
all — let the local-clustering recommendations do their thing.
A household Trakt account is an option for power users but adds
complexity that most households don't want.

## Switching profiles

The profile-picker tile in the home screen's top corner switches
profiles. Or from settings → Switch Profile. The picker reappears
on cold boot, on wake from sleep (configurable), and on demand.

When switching, the entire UI rebuilds against the new profile —
not just filtered. Rails themselves can differ (a kid profile
has different rails, not the same rails with hidden content).
