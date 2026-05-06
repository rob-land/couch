"""Trakt OAuth device-code flow + lightweight client.

Per CLAUDE.md, Trakt is per-profile: each adult who wants
recommendations / scrobbling has their own account. The device-code
flow is what works on a TV remote — no typed passwords; the user
opens a URL on their phone, types a 6-character code, and Couch polls
for the token.

Tokens are stored as a per-profile, per-source credentials blob with
``source_id = "trakt"`` so they reuse the existing source_credentials
table without a schema change.

Calls quietly no-op when the client credentials aren't configured at
build time / settings.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from . import db, debug, metadata


_API = "https://api.trakt.tv"


class TraktError(Exception):
    pass


class TraktAuthExpired(TraktError):
    pass


def is_configured() -> bool:
    return bool(metadata.trakt_client_id() and metadata.trakt_client_secret())


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=_API,
        headers={
            "Content-Type": "application/json",
            "trakt-api-version": "2",
            "trakt-api-key": metadata.trakt_client_id() or "",
        },
        timeout=10.0,
    )


# ----------------------------------------------------------------------
# Device-code flow
# ----------------------------------------------------------------------

async def request_device_code() -> dict[str, Any]:
    """Step 1: ask Trakt for a device code.

    Returns a dict with ``device_code``, ``user_code``,
    ``verification_url``, ``expires_in``, ``interval``. Raises
    :class:`TraktError` on failure or when the client isn't configured.
    """
    if not is_configured():
        raise TraktError("Trakt client credentials not configured")
    async with _client() as c:
        try:
            r = await c.post("/oauth/device/code", json={
                "client_id": metadata.trakt_client_id(),
            })
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise TraktError(str(exc)) from exc
    return r.json()


async def poll_for_token(device_code: str,
                         expires_in: int,
                         interval: int) -> dict[str, Any]:
    """Step 2: poll for the token.

    Polls every ``interval`` seconds until the user completes the
    pairing or ``expires_in`` elapses. Returns the token dict on
    success (with ``access_token``, ``refresh_token``, ``expires_in``,
    ``created_at``, ``scope``, ``token_type``).
    """
    deadline = expires_in
    body = {
        "code": device_code,
        "client_id": metadata.trakt_client_id(),
        "client_secret": metadata.trakt_client_secret(),
    }
    async with _client() as c:
        while deadline > 0:
            await asyncio.sleep(max(interval, 1))
            deadline -= max(interval, 1)
            try:
                r = await c.post("/oauth/device/token", json=body)
            except httpx.HTTPError as exc:
                debug.exception("trakt poll http error", exc)
                continue
            if r.status_code == 200:
                return r.json()
            if r.status_code == 400:
                # Authorization pending. Keep polling.
                continue
            if r.status_code == 404:
                raise TraktError("Device code invalid")
            if r.status_code == 409:
                raise TraktError("Already used")
            if r.status_code == 410:
                raise TraktAuthExpired("Code expired")
            if r.status_code == 418:
                raise TraktError("Authorization denied by user")
            if r.status_code == 429:
                # Slow down per Trakt; bump interval for the next poll.
                interval = max(interval * 2, interval + 1)
                continue
    raise TraktAuthExpired("Code expired")


# ----------------------------------------------------------------------
# Token storage / retrieval
# ----------------------------------------------------------------------

_TRAKT_SOURCE_ID = "trakt"


def store_token(profile_id: str, token: dict[str, Any]) -> None:
    """Persist a Trakt token in source_credentials for ``profile_id``."""
    with db.transaction() as c:
        c.execute(
            "INSERT OR REPLACE INTO source_credentials "
            "(profile_id, source_id, credentials_json) VALUES (?, ?, ?)",
            (profile_id, _TRAKT_SOURCE_ID, db.to_json(token)),
        )


def stored_token(profile_id: str) -> dict[str, Any] | None:
    row = db.conn().execute(
        "SELECT credentials_json FROM source_credentials "
        "WHERE profile_id = ? AND source_id = ?",
        (profile_id, _TRAKT_SOURCE_ID),
    ).fetchone()
    if not row:
        return None
    return db.from_json(row["credentials_json"]) or None


def clear_token(profile_id: str) -> None:
    with db.transaction() as c:
        c.execute(
            "DELETE FROM source_credentials WHERE profile_id = ? "
            "AND source_id = ?",
            (profile_id, _TRAKT_SOURCE_ID),
        )
