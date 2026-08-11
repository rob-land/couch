#!/usr/bin/env python3
"""Seed a scratch couch DB: one profile, one fake-Jellyfin source,
signed-in credentials, picker skipped."""
import json
import os
import sqlite3
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                     "..", ".."))
PYVER = f"{sys.version_info.major}.{sys.version_info.minor}"
sys.path.insert(0, f"{_ROOT}/_install/lib/python{PYVER}/site-packages")

from couch import db  # noqa: E402  (for the canonical schema text)

data = os.path.join(os.environ["XDG_DATA_HOME"], "couch")
os.makedirs(data, exist_ok=True)
con = sqlite3.connect(os.path.join(data, "couch.db"))
con.executescript(db._SCHEMA)
con.execute("INSERT OR REPLACE INTO schema_meta VALUES ('version', '1')")
con.execute(
    "INSERT OR REPLACE INTO profiles (id, name, sort_order) VALUES (?, ?, 0)",
    ("p1", "Rob"),
)
con.execute(
    "INSERT OR REPLACE INTO settings VALUES ('last_active_profile', 'p1')")
con.execute(
    "INSERT OR REPLACE INTO sources (id, provider, display_name, config_json,"
    " enabled, sort_order) VALUES (?, 'jellyfin', ?, ?, 1, 0)",
    ("jf1", "Fake Jellyfin", json.dumps(
        {"server_url": "http://127.0.0.1:8811"})),
)
con.execute(
    "INSERT OR REPLACE INTO source_credentials VALUES (?, ?, ?)",
    ("p1", "jf1", json.dumps({"access_token": "tok", "user_id": "u1"})),
)
# A Grayjay/PeerTube source: no account, so no sign-in affordance.
# Opt-in (SEED_GRAYJAY=1) — it has no real plugin, so it errors and
# adds a banner that would shift every other drive's baseline.
if os.environ.get("SEED_GRAYJAY") == "1":
  con.execute(
    "INSERT OR REPLACE INTO sources (id, provider, display_name,"
    " config_json, enabled, sort_order) VALUES (?, 'grayjay', ?, ?, 1, 1)",
    ("gj1", "PeerTube", json.dumps({"plugin": "peertube"})),
  )
con.commit()
print("seeded", os.path.join(data, "couch.db"))
