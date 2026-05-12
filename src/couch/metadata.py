"""External metadata sources — currently TMDB.

The Couch architecture treats providers (Jellyfin, etc.) as the source
of truth for the user's content; metadata services like TMDB augment
items with richer descriptions, similar lists, and trailers without
themselves being a streamable source.

The TMDB client is loaded lazily and used only when an API Read Access
Token is configured in Settings → Integrations. Without it, every
enrichment call is a no-op so the UI degrades gracefully.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from . import db

import logging

log = logging.getLogger(__name__)

try:
    from . import const as _const
except Exception:  # pragma: no cover — running uninstalled tests
    _const = None  # type: ignore


_TMDB_BASE = "https://api.themoviedb.org/3"
_TMDB_IMAGE = "https://image.tmdb.org/t/p"


def _resolve(setting_key: str, env_key: str,
             const_attr: str) -> str | None:
    """Three-tier credential lookup.

    1. Per-install runtime override in the SQLite settings table.
       Useful for development, key rotation, and testing.
    2. Environment variable. Convenient for `dev` toolbox launches
       where you don't want to commit a build-time bake.
    3. Build-time constant from const.py (set via meson option).
       This is what distribution builds ship with.

    Empty strings count as unset at every layer.
    """
    val = (db.get_setting(setting_key) or "").strip()
    if val:
        return val
    val = (os.environ.get(env_key) or "").strip()
    if val:
        return val
    if _const is not None:
        val = (getattr(_const, const_attr, "") or "").strip()
        if val:
            return val
    return None


def tmdb_token() -> str | None:
    return _resolve("api.tmdb_token", "COUCH_TMDB_TOKEN", "TMDB_TOKEN")


def trakt_client_id() -> str | None:
    return _resolve(
        "api.trakt_client_id", "COUCH_TRAKT_CLIENT_ID", "TRAKT_CLIENT_ID",
    )


def trakt_client_secret() -> str | None:
    return _resolve(
        "api.trakt_client_secret", "COUCH_TRAKT_CLIENT_SECRET",
        "TRAKT_CLIENT_SECRET",
    )


class TMDBClient:
    """Thin httpx-based TMDB v3 client using the Bearer token."""

    def __init__(self, token: str) -> None:
        self._token = token
        self._client: httpx.AsyncClient | None = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=_TMDB_BASE,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/json",
                },
                timeout=10.0,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # --- Lookups ------------------------------------------------------

    async def find_by_imdb(self, imdb_id: str) -> dict[str, Any] | None:
        try:
            r = await self._http().get(
                f"/find/{imdb_id}", params={"external_source": "imdb_id"},
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            log.exception("tmdb find_by_imdb failed")
            return None
        data = r.json() or {}
        for key in ("movie_results", "tv_results"):
            hits = data.get(key) or []
            if hits:
                return hits[0]
        return None

    async def movie(self, tmdb_id: str | int) -> dict[str, Any] | None:
        return await self._get(f"/movie/{tmdb_id}")

    async def tv(self, tmdb_id: str | int) -> dict[str, Any] | None:
        return await self._get(f"/tv/{tmdb_id}")

    async def similar_movies(self, tmdb_id: str | int) -> list[dict[str, Any]]:
        data = await self._get(f"/movie/{tmdb_id}/similar")
        return (data or {}).get("results") or []

    async def similar_tv(self, tmdb_id: str | int) -> list[dict[str, Any]]:
        data = await self._get(f"/tv/{tmdb_id}/similar")
        return (data or {}).get("results") or []

    async def trending(self, kind: str = "all",
                       window: str = "week") -> list[dict[str, Any]]:
        data = await self._get(f"/trending/{kind}/{window}")
        return (data or {}).get("results") or []

    async def videos(self, kind: str, tmdb_id: str | int) -> list[dict[str, Any]]:
        """``kind`` is 'movie' or 'tv'. Returns trailer/teaser entries."""
        data = await self._get(f"/{kind}/{tmdb_id}/videos")
        return (data or {}).get("results") or []

    async def search_multi(self, query: str) -> list[dict[str, Any]]:
        """Search TMDB for movies + TV (multi). Each hit has
        media_type: 'movie' | 'tv' | 'person'."""
        data = await self._get("/search/multi", params={"query": query})
        return (data or {}).get("results") or []

    async def _get(self, path: str,
                   params: dict[str, Any] | None = None) -> Any:
        try:
            r = await self._http().get(path, params=params)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            log.exception(f"tmdb GET {path} failed")
            return None
        return r.json()


_CACHE_TTL_SECONDS = 24 * 60 * 60


def _cache_key(item: "MediaItem") -> str | None:  # noqa: F821
    if item.canonical_id and item.canonical_id.startswith(("tmdb:", "tvdb:")):
        return item.canonical_id
    imdb = item.extras.get("imdb_id") if item.extras else None
    if imdb:
        return f"imdb:{imdb}"
    return None


def _cache_get(key: str) -> dict[str, Any] | None:
    row = db.conn().execute(
        "SELECT payload, "
        "  CAST(strftime('%s', 'now') - strftime('%s', fetched_at) AS INTEGER) AS age "
        "FROM tmdb_cache WHERE key = ?",
        (key,),
    ).fetchone()
    if not row:
        return None
    if row["age"] is not None and row["age"] > _CACHE_TTL_SECONDS:
        return None
    try:
        return db.from_json(row["payload"]) or None
    except Exception:
        return None


def _cache_put(key: str, payload: dict[str, Any]) -> None:
    with db.transaction() as c:
        c.execute(
            "INSERT OR REPLACE INTO tmdb_cache "
            "(key, payload, fetched_at) "
            "VALUES (?, ?, datetime('now'))",
            (key, db.to_json(payload)),
        )


async def enrich(item: "MediaItem") -> dict[str, Any]:  # noqa: F821
    """Fetch supplemental metadata for ``item`` from TMDB.

    Returns a dict the caller can merge into ``item.extras``. Quietly
    no-ops when no token is configured or no TMDB id can be resolved.
    Keys produced:

    - ``tagline``        — short marketing line shown under the title
    - ``tmdb_rating``    — float 0..10
    - ``trailer_url``    — YouTube watch URL when a trailer key exists
    - ``tmdb_id``        — string id used for ``similar`` later
    - ``tmdb_kind``      — "movie" or "tv"
    - ``poster_url``     — fallback poster image URL (when local missing)
    - ``backdrop_url``   — fallback backdrop image URL (ditto)
    """
    from .models import ContentType
    token = tmdb_token()
    if not token:
        return {}
    # Cache hit short-circuits the API call entirely.
    cache_key = _cache_key(item)
    if cache_key:
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached
    client = TMDBClient(token)
    try:
        kind, tmdb_id = await _resolve_tmdb_id(client, item)
        if kind is None or tmdb_id is None:
            return {}
        out: dict[str, Any] = {"tmdb_id": str(tmdb_id), "tmdb_kind": kind}
        detail = (await client.movie(tmdb_id)) if kind == "movie" \
            else await client.tv(tmdb_id)
        if detail:
            if detail.get("tagline"):
                out["tagline"] = detail["tagline"]
            if detail.get("vote_average"):
                out["tmdb_rating"] = float(detail["vote_average"])
            p = poster_url(detail.get("poster_path"))
            if p:
                out["poster_url"] = p
            b = backdrop_url(detail.get("backdrop_path"))
            if b:
                out["backdrop_url"] = b
        videos = await client.videos(kind, tmdb_id)
        for v in videos:
            if (v.get("type") == "Trailer"
                    and v.get("site") == "YouTube"
                    and v.get("key")):
                out["trailer_url"] = f"https://www.youtube.com/watch?v={v['key']}"
                break
        if cache_key:
            _cache_put(cache_key, out)
        return out
    finally:
        await client.close()


async def _resolve_tmdb_id(client: TMDBClient,
                           item: "MediaItem"):  # noqa: F821
    """Return (kind, id) where kind is 'movie' or 'tv'."""
    from .models import ContentType
    # Fast path: the provider already wrote a tmdb id into canonical_id.
    if item.canonical_id and item.canonical_id.startswith("tmdb:"):
        tmdb_id = item.canonical_id.split(":", 1)[1]
        kind = "tv" if item.content_type in (
            ContentType.SHOW, ContentType.EPISODE,
        ) else "movie"
        return kind, tmdb_id
    # Fallback: ask TMDB to find by IMDb id.
    imdb_id = item.extras.get("imdb_id")
    if imdb_id:
        hit = await client.find_by_imdb(imdb_id)
        if hit and hit.get("id"):
            kind = ("tv" if hit.get("first_air_date") or hit.get("name")
                    else "movie")
            return kind, str(hit["id"])
    return None, None


async def trending_items(limit: int = 24) -> list[dict[str, Any]]:
    """Return raw TMDB trending hits (mixed movies + TV).

    Empty list when no token is configured. Each entry is the raw
    TMDB JSON augmented with a normalized ``kind`` field
    ("movie" / "tv") for downstream callers.
    """
    token = tmdb_token()
    if not token:
        return []
    client = TMDBClient(token)
    try:
        hits = await client.trending(kind="all", window="week")
    finally:
        await client.close()
    out: list[dict[str, Any]] = []
    for hit in hits[:limit]:
        media = hit.get("media_type")
        if media not in ("movie", "tv"):
            continue
        hit["kind"] = media
        out.append(hit)
    return out


def poster_url(path: str | None, size: str = "w500") -> str | None:
    if not path:
        return None
    return f"{_TMDB_IMAGE}/{size}{path}"


def backdrop_url(path: str | None, size: str = "w1280") -> str | None:
    if not path:
        return None
    return f"{_TMDB_IMAGE}/{size}{path}"
