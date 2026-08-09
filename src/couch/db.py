"""SQLite schema and small access helpers.

One database file at ``data_dir()/couch.db``. All access is synchronous
— SQLite is fast for this workload — but call sites should not block
on long queries from the GTK thread; use the async loop's
``run_in_executor`` (or the ``asyncio.to_thread`` wrapper) for any
remote-style query patterns.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from . import paths

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    avatar TEXT,
    is_protected INTEGER NOT NULL DEFAULT 0,
    pin_hash TEXT,
    recovery_hash TEXT,
    is_kid INTEGER NOT NULL DEFAULT 0,
    max_content_rating TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS profile_blocked_titles (
    profile_id TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    PRIMARY KEY (profile_id, canonical_id),
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS profile_allowed_titles (
    profile_id TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    PRIMARY KEY (profile_id, canonical_id),
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS profile_allowed_sources (
    profile_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    PRIMARY KEY (profile_id, source_id),
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    display_name TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);

-- Per-(profile, source) credentials. JSON blob — schema is provider-defined.
CREATE TABLE IF NOT EXISTS source_credentials (
    profile_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    credentials_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (profile_id, source_id),
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

-- Local watch state cache. The source-of-truth still lives on the
-- provider (Jellyfin etc.) but we mirror it here for offline-first UI.
CREATE TABLE IF NOT EXISTS watch_state (
    profile_id TEXT NOT NULL,
    item_key TEXT NOT NULL,            -- "<provider_id>:<item_id>"
    canonical_id TEXT,
    position_seconds REAL NOT NULL DEFAULT 0,
    duration_seconds REAL,
    completed INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (profile_id, item_key),
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS watch_state_recent
    ON watch_state(profile_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS watchlist (
    profile_id TEXT NOT NULL,
    item_key TEXT NOT NULL,            -- "<provider_id>:<provider_item_id>"
    item_json TEXT NOT NULL,           -- serialized MediaItem
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (profile_id, item_key),
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS watchlist_recent
    ON watchlist(profile_id, added_at DESC);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Per-profile credentials for non-source integrations (Trakt, future
-- TMDB user account, etc.). Distinct from source_credentials, which
-- FKs into the sources table.
CREATE TABLE IF NOT EXISTS external_credentials (
    profile_id TEXT NOT NULL,
    integration TEXT NOT NULL,
    credentials_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (profile_id, integration),
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);

-- Followed creators on plugin sources (YouTube/PeerTube/Odysee...).
-- Per-profile: a kid profile keeps its own list. Keyed by
-- (source, channel) not URL — the same creator on two instances is
-- genuinely two channels, and URLs change. See docs/subscriptions.md.
CREATE TABLE IF NOT EXISTS subscriptions (
    profile_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    channel_name TEXT NOT NULL,
    channel_url TEXT,
    thumbnail_url TEXT,
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (profile_id, source_id, channel_id),
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS subscriptions_recent
    ON subscriptions(profile_id, added_at DESC);

-- Cache of TMDB enrichment so detail-page revisits don't re-fetch.
CREATE TABLE IF NOT EXISTS tmdb_cache (
    key TEXT PRIMARY KEY,        -- "tmdb:12345" / "tvdb:999" / "imdb:tt123"
    payload TEXT NOT NULL,       -- JSON dict (see metadata.enrich keys)
    fetched_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

_SCHEMA_VERSION = "1"

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(
        paths.db_path(),
        check_same_thread=False,
        isolation_level=None,  # autocommit; we wrap explicit txns below
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def init() -> None:
    """Open the DB and apply the schema. Safe to call repeatedly."""
    global _conn
    with _lock:
        if _conn is None:
            _conn = _connect()
            _migrate(_conn)
            _conn.executescript(_SCHEMA)
            _conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)",
                ("version", _SCHEMA_VERSION),
            )


def _migrate(c: sqlite3.Connection) -> None:
    """Forward-migrate the on-disk schema. Runs before _SCHEMA's CREATE
    IF NOT EXISTS so a stale table can be dropped first.
    """
    # watchlist v0 used (canonical_id, title); v1 stores full item_json.
    cols = {r["name"] for r in c.execute("PRAGMA table_info(watchlist)")}
    if cols and "item_json" not in cols:
        c.execute("DROP TABLE watchlist")
    # profiles gained a recovery_code_hash column for PIN reset.
    pcols = {r["name"] for r in c.execute("PRAGMA table_info(profiles)")}
    if pcols and "recovery_hash" not in pcols:
        c.execute("ALTER TABLE profiles ADD COLUMN recovery_hash TEXT")


def conn() -> sqlite3.Connection:
    if _conn is None:
        init()
    assert _conn is not None
    return _conn


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Wrap a series of writes in BEGIN/COMMIT (rollback on error)."""
    c = conn()
    with _lock:
        c.execute("BEGIN")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


def get_setting(key: str, default: str | None = None) -> str | None:
    row = conn().execute(
        "SELECT value FROM settings WHERE key = ?", (key,)
    ).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with _lock:
        conn().execute(
            "INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)",
            (key, value),
        )


def to_json(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def from_json(text: str | None) -> Any:
    if not text:
        return {}
    return json.loads(text)
