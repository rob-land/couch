# couch QA harness

Drives couch under a nested headless compositor and screenshots after
every keypress, so D-pad regressions are caught by looking at what the
screen actually did rather than by reasoning about widget trees. This
is how findings 1-22 in `docs/qa-2026-08-01/README.md` were found.

## Running

```sh
cd tools/qa
./qa-up.sh          # fake Jellyfin + nested sway + couch, prints the display
./qa-drive2.sh      # home rails: 37 frames
./qa-drive3.sh      # page tour: detail/search/library/settings/picker
python3 diffcheck.py 'frames/[0-9]*.png'   # what did each keypress change?
```

`diffcheck.py` reports the *size* of each change. A frozen UI and a
focus ring moving on a small button are both "something changed" to a
naive comparison; only the boundaries (last column of a grid, Escape on
the root page) should come back as zero.

Headless checks need no compositor drive and run in a second:

```sh
python3 check_subs.py        # subscription store
python3 check_subfeed.py     # merged subscriptions feed + failure modes
python3 check_follow.py      # Follow control and creator rail
python3 check_multisource.py # resume path, feed rails, badges
python3 check_twosources.py  # two servers, one tile, choice of source
python3 check_sources.py     # sign-in affordances per provider
```

Scenario flags: `FAKEJF_FAIL=auth` makes the fake server reject every
credential (expired-sign-in banner), `FAKEJF_FAIL=latest` fails one
rail, `SEED_GRAYJAY=1` adds an account-less source. `qa-small.sh` runs
at 1330x770 — several defects only appear at smaller logical sizes.

## Gotchas

- **Close any other running copy of couch first** (the Flatpak one on
  the host session included). GApplication is single-instance by app
  id, so a second launch hands activation to the running copy and the
  nested session stays black — every frame identical, which reads as
  "nothing responds". `pgrep -af bin/couch` will show it.
  Isolating with `dbus-run-session` does *not* work: couch needs
  `org.freedesktop.secrets` and hangs 120 s waiting for it.
- **Always `grim -o HEADLESS-1`.** Plain `grim` can capture sway's
  `__i3` scratch output instead and returns pure black.
- **Re-create the virtual keyboard per run** (`pkill -f 'wtype -s'`
  then start a fresh one). A holder left over from an earlier nested
  sway still satisfies `pgrep` but delivers keys nowhere.
- `diffcheck.py <glob>` reports how much each keypress changed, so a
  frozen UI can't hide behind "every frame differs".
- `SEED_GRAYJAY=1 python3 seed_couch.py` adds an account-less
  (Grayjay/PeerTube) source; off by default because it has no real
  plugin, so it errors and adds a banner that shifts every baseline.
- `check_sources.py` introspects the Settings source rows without a
  GtkApplication — useful when the GUI drive can't run.
