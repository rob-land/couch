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

from . import db, metadata

import logging

log = logging.getLogger(__name__)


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
                log.exception("trakt poll http error")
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

_INTEGRATION = "trakt"


def store_token(profile_id: str, token: dict[str, Any]) -> None:
    """Persist a Trakt token for ``profile_id``."""
    with db.transaction() as c:
        c.execute(
            "INSERT OR REPLACE INTO external_credentials "
            "(profile_id, integration, credentials_json) VALUES (?, ?, ?)",
            (profile_id, _INTEGRATION, db.to_json(token)),
        )


def stored_token(profile_id: str) -> dict[str, Any] | None:
    row = db.conn().execute(
        "SELECT credentials_json FROM external_credentials "
        "WHERE profile_id = ? AND integration = ?",
        (profile_id, _INTEGRATION),
    ).fetchone()
    if not row:
        return None
    return db.from_json(row["credentials_json"]) or None


def clear_token(profile_id: str) -> None:
    with db.transaction() as c:
        c.execute(
            "DELETE FROM external_credentials WHERE profile_id = ? "
            "AND integration = ?",
            (profile_id, _INTEGRATION),
        )


# ----------------------------------------------------------------------
# Scrobbling
# ----------------------------------------------------------------------


def _scrobble_payload(item, progress_percent: float) -> dict[str, Any] | None:
    """Build the scrobble JSON for ``item``.

    Returns None when there's no usable id — Trakt won't match by
    title alone for ambiguous content.
    """
    from .models import ContentType
    ids: dict[str, Any] = {}
    if item.canonical_id and item.canonical_id.startswith("tmdb:"):
        ids["tmdb"] = int(item.canonical_id.split(":", 1)[1])
    elif item.canonical_id and item.canonical_id.startswith("tvdb:"):
        ids["tvdb"] = int(item.canonical_id.split(":", 1)[1])
    elif item.extras.get("imdb_id"):
        ids["imdb"] = item.extras["imdb_id"]
    if not ids:
        return None
    body: dict[str, Any] = {"progress": max(0.0, min(100.0, progress_percent))}
    if item.content_type is ContentType.MOVIE:
        body["movie"] = {"ids": ids}
    elif item.content_type in (ContentType.SHOW, ContentType.EPISODE):
        body["episode"] = {"ids": ids}
        if item.season_index is not None and item.episode_index is not None:
            body["episode"].update({
                "season": item.season_index,
                "number": item.episode_index,
            })
    else:
        return None
    return body


async def _scrobble(profile_id: str, action: str, item,
                    progress_percent: float) -> None:
    if not is_configured():
        return
    token = stored_token(profile_id)
    if not token or not token.get("access_token"):
        return
    body = _scrobble_payload(item, progress_percent)
    if body is None:
        return
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token['access_token']}",
        "trakt-api-version": "2",
        "trakt-api-key": metadata.trakt_client_id() or "",
    }
    async with httpx.AsyncClient(base_url=_API, timeout=10.0,
                                  headers=headers) as c:
        try:
            r = await c.post(f"/scrobble/{action}", json=body)
            if r.status_code >= 400:
                log.debug("trakt scrobble %s -> %s: %s",
                          action, r.status_code, r.text[:200])
        except httpx.HTTPError as exc:
            log.exception(f"trakt scrobble {action} failed")


async def scrobble_start(profile_id: str, item,
                         progress_percent: float) -> None:
    await _scrobble(profile_id, "start", item, progress_percent)


async def scrobble_pause(profile_id: str, item,
                         progress_percent: float) -> None:
    await _scrobble(profile_id, "pause", item, progress_percent)


async def scrobble_stop(profile_id: str, item,
                        progress_percent: float) -> None:
    await _scrobble(profile_id, "stop", item, progress_percent)


# ----------------------------------------------------------------------
# Recommendations (uses authenticated user history)
# ----------------------------------------------------------------------


async def user_watchlist(profile_id: str,
                         limit: int = 24) -> list[dict[str, Any]]:
    """Return the user's Trakt watchlist (movies + shows mixed).

    Each entry is a Trakt watchlist row flattened — top-level
    ``title``, ``year``, ``ids`` lifted from the nested ``movie`` or
    ``show`` field, with a ``kind`` tag added.
    """
    if not is_configured():
        return []
    token = stored_token(profile_id)
    if not token or not token.get("access_token"):
        return []
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token['access_token']}",
        "trakt-api-version": "2",
        "trakt-api-key": metadata.trakt_client_id() or "",
    }
    out: list[dict[str, Any]] = []
    async with httpx.AsyncClient(base_url=_API, timeout=10.0,
                                  headers=headers) as c:
        for path, kind in (
            ("/sync/watchlist/movies", "movie"),
            ("/sync/watchlist/shows", "show"),
        ):
            try:
                r = await c.get(path, params={"limit": limit // 2 or 1})
                if r.status_code != 200:
                    continue
                for entry in (r.json() or [])[: limit // 2 or 1]:
                    inner = entry.get(kind) or {}
                    if not inner:
                        continue
                    out.append({
                        "kind": kind,
                        "title": inner.get("title"),
                        "year": inner.get("year"),
                        "ids": inner.get("ids") or {},
                        "overview": inner.get("overview") or "",
                    })
            except httpx.HTTPError as exc:
                log.exception(f"trakt {path} failed")
    return out[:limit]


async def user_history(profile_id: str,
                       limit: int = 24) -> list[dict[str, Any]]:
    """Recent /sync/history entries for the user, flattened.

    Returns Trakt watch-history items mixed across types. Each entry
    has ``kind``, ``title``, ``year``, ``ids``, plus ``watched_at``
    so callers can preserve recency order.
    """
    if not is_configured():
        return []
    token = stored_token(profile_id)
    if not token or not token.get("access_token"):
        return []
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token['access_token']}",
        "trakt-api-version": "2",
        "trakt-api-key": metadata.trakt_client_id() or "",
    }
    out: list[dict[str, Any]] = []
    async with httpx.AsyncClient(base_url=_API, timeout=10.0,
                                  headers=headers) as c:
        try:
            r = await c.get("/sync/history", params={"limit": limit})
            if r.status_code != 200:
                return []
        except httpx.HTTPError as exc:
            log.exception("trakt /sync/history failed")
            return []
        for entry in r.json() or []:
            kind = "movie" if entry.get("type") == "movie" else (
                "show" if entry.get("type") in ("episode", "show") else None
            )
            if kind is None:
                continue
            inner = (entry.get("movie") if kind == "movie"
                     else entry.get("show"))
            if not inner:
                continue
            out.append({
                "kind": kind,
                "title": inner.get("title"),
                "year": inner.get("year"),
                "ids": inner.get("ids") or {},
                "overview": inner.get("overview") or "",
                "watched_at": entry.get("watched_at"),
            })
    return out[:limit]


async def recommendations(profile_id: str,
                          limit: int = 24) -> list[dict[str, Any]]:
    """Personalized Trakt recs for ``profile_id``.

    Returns a mixed list of movies + shows in Trakt's wire format
    (each with title, year, ids dict). Empty when no token configured
    for the profile.
    """
    if not is_configured():
        return []
    token = stored_token(profile_id)
    if not token or not token.get("access_token"):
        return []
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token['access_token']}",
        "trakt-api-version": "2",
        "trakt-api-key": metadata.trakt_client_id() or "",
    }
    out: list[dict[str, Any]] = []
    async with httpx.AsyncClient(base_url=_API, timeout=10.0,
                                  headers=headers) as c:
        for path, kind in (
            ("/recommendations/movies", "movie"),
            ("/recommendations/shows", "show"),
        ):
            try:
                r = await c.get(path, params={"limit": limit // 2 or 1})
                if r.status_code != 200:
                    continue
                for hit in (r.json() or [])[: limit // 2 or 1]:
                    hit["kind"] = kind
                    out.append(hit)
            except httpx.HTTPError as exc:
                log.exception(f"trakt {path} failed")
    return out[:limit]
