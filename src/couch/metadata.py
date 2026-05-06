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

from typing import Any

import httpx

from . import db, debug


_TMDB_BASE = "https://api.themoviedb.org/3"
_TMDB_IMAGE = "https://image.tmdb.org/t/p"


def tmdb_token() -> str | None:
    """Read the API Read Access Token (Bearer). Empty / unset → None."""
    tok = (db.get_setting("api.tmdb_token") or "").strip()
    return tok or None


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
            debug.exception("tmdb find_by_imdb failed", exc)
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

    async def _get(self, path: str,
                   params: dict[str, Any] | None = None) -> Any:
        try:
            r = await self._http().get(path, params=params)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            debug.exception(f"tmdb GET {path} failed", exc)
            return None
        return r.json()


def poster_url(path: str | None, size: str = "w500") -> str | None:
    if not path:
        return None
    return f"{_TMDB_IMAGE}/{size}{path}"


def backdrop_url(path: str | None, size: str = "w1280") -> str | None:
    if not path:
        return None
    return f"{_TMDB_IMAGE}/{size}{path}"
