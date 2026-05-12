"""Jellyfin source provider.

Talks to a Jellyfin server over its public HTTP API. One profile maps
to one Jellyfin user; per-profile credentials carry the access token
the server issued. Library/search results are filtered server-side via
the per-user view.

Endpoints used:
- POST /Users/AuthenticateByName        — username/password auth
- POST /QuickConnect/Initiate           — start Quick Connect (preferred)
- GET  /QuickConnect/Connect            — poll Quick Connect state
- POST /Users/AuthenticateWithQuickConnect
- GET  /Users/{userId}/Items            — library + search
- GET  /Users/{userId}/Items/Resume     — continue watching
- GET  /Items/{itemId}/PlaybackInfo     — stream details
- POST /Sessions/Playing                — start playback session
- POST /Sessions/Playing/Progress       — progress ping
- POST /Sessions/Playing/Stopped        — stop session
"""

from __future__ import annotations

import socket
import uuid
from typing import Any

import httpx


from ..models import (
    AuthStatus,
    Capability,
    ContentRating,
    ContentType,
    MediaItem,
    StreamInfo,
)
from .base import (
    MediaProvider,
    ProviderAuthError,
    ProviderError,
    ProviderUnreachableError,
)

import logging

log = logging.getLogger(__name__)

# Mapping Jellyfin's `Type` field to our enum.
_TYPE_MAP = {
    "Movie": ContentType.MOVIE,
    "Series": ContentType.SHOW,
    "Season": ContentType.SEASON,
    "Episode": ContentType.EPISODE,
    "MusicAlbum": ContentType.MUSIC_ALBUM,
    "Audio": ContentType.MUSIC_TRACK,
    "MusicArtist": ContentType.MUSIC_ARTIST,
}

_INCLUDE_FIELDS = (
    "PrimaryImageAspectRatio,Overview,UserData,RunTimeTicks,"
    "ProductionYear,OfficialRating,ProviderIds,SeriesId,"
    "ParentIndexNumber,IndexNumber,SeriesName,Genres,People,Chapters"
)

_LIBRARY_TYPE_FILTER = {
    ContentType.MOVIE: "Movie",
    ContentType.SHOW: "Series",
    ContentType.MUSIC_ALBUM: "MusicAlbum",
    ContentType.MUSIC_ARTIST: "MusicArtist",
}


def _device_id() -> str:
    """Stable per-host device id Jellyfin uses to track sessions."""
    name = socket.gethostname() or "couch"
    # UUID5 over a fixed namespace to stay stable across restarts.
    ns = uuid.UUID("4b8d2f3e-9a1c-4e7d-9c6e-7d3a1c8b2f9e")
    return str(uuid.uuid5(ns, name))


def _client_name() -> str:
    return "Couch"


def _client_version() -> str:
    try:
        from .. import VERSION
        return VERSION
    except Exception:
        return "0.1.0"


def _emby_auth_header(token: str | None = None) -> str:
    """Build the X-Emby-Authorization header Jellyfin expects."""
    parts = [
        f'MediaBrowser Client="{_client_name()}"',
        f'Device="Couch"',
        f'DeviceId="{_device_id()}"',
        f'Version="{_client_version()}"',
    ]
    if token:
        parts.append(f'Token="{token}"')
    return ", ".join(parts)


def _ticks_to_seconds(ticks: int | float | None) -> float | None:
    if ticks is None:
        return None
    return float(ticks) / 10_000_000.0


def _seconds_to_ticks(seconds: float) -> int:
    return int(seconds * 10_000_000)


def _map_rating(jf_rating: str | None) -> ContentRating | None:
    if not jf_rating:
        return None
    upper = jf_rating.strip().upper().replace(" ", "")
    aliases = {
        "G": ContentRating.G,
        "TVY": ContentRating.TV_Y,
        "TVY7": ContentRating.TV_Y7,
        "TVY7FV": ContentRating.TV_Y7,
        "TVG": ContentRating.TV_G,
        "PG": ContentRating.PG,
        "TVPG": ContentRating.TV_PG,
        "PG13": ContentRating.PG_13,
        "PG-13": ContentRating.PG_13,
        "TV14": ContentRating.TV_14,
        "R": ContentRating.R,
        "TVMA": ContentRating.TV_MA,
        "NC17": ContentRating.NC_17,
        "NC-17": ContentRating.NC_17,
    }
    return aliases.get(upper)


class JellyfinProvider(MediaProvider):
    provider_id = "jellyfin"
    display_name = "Jellyfin"

    def __init__(self) -> None:
        super().__init__()
        self._client: httpx.AsyncClient | None = None

    # ------------------------------------------------------------------
    # plumbing
    # ------------------------------------------------------------------

    @property
    def server_url(self) -> str:
        url = self.config.get("server_url", "").rstrip("/")
        if not url:
            raise ProviderError("Jellyfin server URL is not configured")
        return url

    def get_capabilities(self) -> set[Capability]:
        return {
            Capability.MOVIES, Capability.TV, Capability.MUSIC,
            Capability.SEARCH, Capability.RESUME,
        }

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.server_url,
                timeout=httpx.Timeout(30.0, connect=5.0),
                limits=httpx.Limits(
                    max_connections=8,
                    max_keepalive_connections=4,
                ),
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self, credentials: dict[str, Any] | None) -> dict[str, str]:
        token = (credentials or {}).get("access_token")
        return {
            "X-Emby-Authorization": _emby_auth_header(token),
            "Accept": "application/json",
        }

    def _user_id(self, credentials: dict[str, Any] | None) -> str:
        creds = credentials or {}
        uid = creds.get("user_id")
        if not uid:
            raise ProviderAuthError("not signed in to Jellyfin")
        return uid

    async def _get(
        self, path: str, credentials: dict[str, Any] | None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        client = await self._http()
        try:
            r = await client.get(path, params=params,
                                 headers=self._headers(credentials))
        except httpx.HTTPError as exc:
            raise ProviderUnreachableError(str(exc)) from exc
        if r.status_code == 401:
            raise ProviderAuthError("Jellyfin rejected the access token")
        r.raise_for_status()
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    async def _post(
        self, path: str, credentials: dict[str, Any] | None,
        json: Any = None, params: dict[str, Any] | None = None,
    ) -> Any:
        client = await self._http()
        try:
            r = await client.post(path, json=json, params=params,
                                  headers=self._headers(credentials))
        except httpx.HTTPError as exc:
            raise ProviderUnreachableError(str(exc)) from exc
        if r.status_code == 401:
            raise ProviderAuthError("Jellyfin rejected the access token")
        r.raise_for_status()
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    async def _delete(
        self, path: str, credentials: dict[str, Any] | None,
    ) -> Any:
        client = await self._http()
        try:
            r = await client.delete(path,
                                    headers=self._headers(credentials))
        except httpx.HTTPError as exc:
            raise ProviderUnreachableError(str(exc)) from exc
        if r.status_code == 401:
            raise ProviderAuthError("Jellyfin rejected the access token")
        r.raise_for_status()
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    # ------------------------------------------------------------------
    # auth
    # ------------------------------------------------------------------

    async def authenticate(
        self, credentials: dict[str, Any] | None,
    ) -> AuthStatus:
        creds = credentials or {}
        # If we already have a token, validate it cheaply.
        if creds.get("access_token") and creds.get("user_id"):
            try:
                await self._get(f"/Users/{creds['user_id']}", credentials=creds)
                return AuthStatus(ok=True)
            except ProviderAuthError:
                pass  # fall through to re-auth
        username = creds.get("username")
        password = creds.get("password", "")
        if not username:
            return AuthStatus(ok=False,
                              message="No Jellyfin username on file")
        return await self.authenticate_password(username, password)

    async def authenticate_password(
        self, username: str, password: str,
    ) -> AuthStatus:
        try:
            data = await self._post(
                "/Users/AuthenticateByName", credentials=None,
                json={"Username": username, "Pw": password},
            )
        except ProviderAuthError:
            return AuthStatus(ok=False, message="Wrong username or password.")
        except ProviderUnreachableError as exc:
            return AuthStatus(ok=False, message=f"Couldn't reach the server: {exc}")
        if not data or not data.get("AccessToken"):
            return AuthStatus(ok=False, message="Sign-in failed.")
        new_creds = {
            "access_token": data["AccessToken"],
            "user_id": data["User"]["Id"],
            "username": data["User"]["Name"],
        }
        return AuthStatus(ok=True, credentials=new_creds)

    # ----- Quick Connect ----------------------------------------------
    #
    # Three steps:
    #   1. Initiate — server hands back a short Code + a long Secret.
    #   2. Poll Connect with the Secret until Authenticated == True.
    #   3. AuthenticateWithQuickConnect to swap the Secret for a token.

    async def quick_connect_enabled(self) -> bool:
        try:
            data = await self._get("/QuickConnect/Enabled", credentials=None)
        except ProviderError:
            return False
        if isinstance(data, bool):
            return data
        if isinstance(data, str):
            return data.strip().lower() == "true"
        return False

    async def quick_connect_initiate(self) -> dict[str, str] | None:
        try:
            data = await self._post(
                "/QuickConnect/Initiate", credentials=None,
            )
        except ProviderError as exc:
            log.exception("quick connect initiate failed")
            return None
        if not data or not data.get("Secret") or not data.get("Code"):
            return None
        return {"code": data["Code"], "secret": data["Secret"]}

    async def quick_connect_poll(self, secret: str) -> bool:
        try:
            data = await self._get(
                "/QuickConnect/Connect", credentials=None,
                params={"Secret": secret},
            )
        except ProviderAuthError:
            # Server may treat an expired secret as 401 — surface as
            # "not yet" so the dialog re-initiates.
            return False
        except ProviderError:
            return False
        return bool(data and data.get("Authenticated"))

    async def quick_connect_complete(self, secret: str) -> AuthStatus:
        try:
            data = await self._post(
                "/Users/AuthenticateWithQuickConnect", credentials=None,
                json={"Secret": secret},
            )
        except ProviderAuthError:
            return AuthStatus(ok=False,
                              message="Quick Connect code expired. Try again.")
        except ProviderUnreachableError as exc:
            return AuthStatus(ok=False, message=f"Couldn't reach the server: {exc}")
        if not data or not data.get("AccessToken"):
            return AuthStatus(ok=False, message="Quick Connect didn't return a token.")
        new_creds = {
            "access_token": data["AccessToken"],
            "user_id": data["User"]["Id"],
            "username": data["User"]["Name"],
        }
        return AuthStatus(ok=True, credentials=new_creds)

    # ------------------------------------------------------------------
    # queries
    # ------------------------------------------------------------------

    def _image_url(self, item: dict[str, Any], image_type: str = "Primary") -> str | None:
        if image_type not in (item.get("ImageTags") or {}):
            if image_type == "Backdrop":
                tags = item.get("BackdropImageTags") or []
                if not tags:
                    return None
                tag = tags[0]
            else:
                return None
        else:
            tag = item["ImageTags"][image_type]
        return (
            f"{self.server_url}/Items/{item['Id']}/Images/{image_type}"
            f"?tag={tag}&quality=90"
        )

    def _make_item(self, jf: dict[str, Any]) -> MediaItem:
        ctype = _TYPE_MAP.get(jf.get("Type", ""), ContentType.OTHER)
        provider_ids = jf.get("ProviderIds") or {}
        canonical = None
        if provider_ids.get("Tmdb"):
            canonical = f"tmdb:{provider_ids['Tmdb']}"
        elif provider_ids.get("Tvdb"):
            canonical = f"tvdb:{provider_ids['Tvdb']}"
        user_data = jf.get("UserData") or {}
        progress = _ticks_to_seconds(user_data.get("PlaybackPositionTicks"))
        if not progress:
            progress = None
        played_pct = user_data.get("PlayedPercentage")
        last_played = user_data.get("LastPlayedDate")
        title = jf.get("Name") or ""
        extras: dict[str, Any] = {
            "jellyfin_type": jf.get("Type"),
            "source_display_name": self.source_display_name,
        }
        if provider_ids.get("Imdb"):
            extras["imdb_id"] = provider_ids["Imdb"]
        if last_played:
            extras["last_played"] = last_played
        if ctype is ContentType.EPISODE:
            series = jf.get("SeriesName") or ""
            if series:
                extras["series_name"] = series
        people = jf.get("People") or []
        if people:
            cast = [p.get("Name") for p in people
                    if p.get("Type") == "Actor" and p.get("Name")]
            directors = [p.get("Name") for p in people
                         if p.get("Type") == "Director" and p.get("Name")]
            if cast:
                extras["cast"] = cast[:8]
            if directors:
                extras["directors"] = directors[:3]
        return MediaItem(
            provider_id=self.source_id or self.provider_id,
            provider_item_id=jf["Id"],
            title=title,
            content_type=ctype,
            description=jf.get("Overview") or "",
            year=jf.get("ProductionYear"),
            runtime_seconds=int(_ticks_to_seconds(jf.get("RunTimeTicks")) or 0)
                or None,
            poster_url=self._image_url(jf, "Primary"),
            backdrop_url=self._image_url(jf, "Backdrop"),
            rating=_map_rating(jf.get("OfficialRating")),
            canonical_id=canonical,
            parent_id=jf.get("SeriesId"),
            season_index=jf.get("ParentIndexNumber"),
            episode_index=jf.get("IndexNumber"),
            progress_seconds=progress,
            progress_fraction=(played_pct / 100.0) if played_pct else None,
            genres=list(jf.get("Genres") or []),
            chapters=[
                {
                    "name": c.get("Name") or "",
                    "start_seconds": _ticks_to_seconds(
                        c.get("StartPositionTicks") or 0,
                    ) or 0.0,
                }
                for c in (jf.get("Chapters") or [])
            ],
            extras=extras,
        )

    async def search(
        self, query: str, credentials: dict[str, Any] | None,
        max_content_rating_index: int | None = None,
    ) -> list[MediaItem]:
        if not query.strip():
            return []
        user_id = self._user_id(credentials)
        params = {
            "searchTerm": query,
            "IncludeItemTypes": "Movie,Series,Episode,MusicAlbum,MusicArtist",
            "Recursive": "true",
            "Limit": 50,
            "Fields": _INCLUDE_FIELDS,
        }
        data = await self._get(f"/Users/{user_id}/Items",
                               credentials, params=params)
        return [self._make_item(it) for it in (data or {}).get("Items", [])]

    async def list_library(
        self, content_type: ContentType,
        credentials: dict[str, Any] | None,
        max_content_rating_index: int | None = None,
        limit: int = 60,
    ) -> list[MediaItem]:
        user_id = self._user_id(credentials)
        jf_type = _LIBRARY_TYPE_FILTER.get(content_type)
        if jf_type is None:
            return []
        params = {
            "IncludeItemTypes": jf_type,
            "Recursive": "true",
            "Limit": limit,
            "SortBy": "DateCreated,SortName",
            "SortOrder": "Descending",
            "Fields": _INCLUDE_FIELDS,
        }
        data = await self._get(f"/Users/{user_id}/Items",
                               credentials, params=params)
        return [self._make_item(it) for it in (data or {}).get("Items", [])]

    async def get_continue_watching(
        self, credentials: dict[str, Any] | None,
        max_content_rating_index: int | None = None,
        limit: int = 12,
    ) -> list[MediaItem]:
        user_id = self._user_id(credentials)
        params = {
            "Limit": limit,
            "Recursive": "true",
            "Fields": _INCLUDE_FIELDS,
            "MediaTypes": "Video",
        }
        data = await self._get(f"/Users/{user_id}/Items/Resume",
                               credentials, params=params)
        return [self._make_item(it) for it in (data or {}).get("Items", [])]

    async def get_episodes(
        self, show: MediaItem, credentials: dict[str, Any] | None,
    ) -> list[MediaItem]:
        user_id = self._user_id(credentials)
        params = {
            "UserId": user_id,
            "Fields": _INCLUDE_FIELDS,
        }
        data = await self._get(
            f"/Shows/{show.provider_item_id}/Episodes",
            credentials, params=params,
        )
        return [self._make_item(it) for it in (data or {}).get("Items", [])]

    async def completed_items(
        self, credentials: dict[str, Any] | None,
        limit: int = 200,
    ) -> list[MediaItem]:
        try:
            user_id = self._user_id(credentials)
        except ProviderError:
            return []
        params = {
            "Recursive": "true",
            "Filters": "IsPlayed",
            "IncludeItemTypes": "Movie,Series",
            "Limit": limit,
            "Fields": _INCLUDE_FIELDS,
        }
        try:
            data = await self._get(
                f"/Users/{user_id}/Items", credentials, params=params,
            )
        except ProviderError:
            return []
        return [self._make_item(it) for it in (data or {}).get("Items", [])]

    async def list_by_genre(
        self, genre: str, content_type: ContentType,
        credentials: dict[str, Any] | None,
        limit: int = 24,
    ) -> list[MediaItem]:
        try:
            user_id = self._user_id(credentials)
        except ProviderError:
            return []
        jf_type = _LIBRARY_TYPE_FILTER.get(content_type)
        if jf_type is None:
            return []
        params = {
            "Recursive": "true",
            "IncludeItemTypes": jf_type,
            "Genres": genre,
            "Limit": limit,
            "SortBy": "Random",
            "Fields": _INCLUDE_FIELDS,
        }
        try:
            data = await self._get(
                f"/Users/{user_id}/Items", credentials, params=params,
            )
        except ProviderError:
            return []
        return [self._make_item(it) for it in (data or {}).get("Items", [])]

    async def next_up_for(
        self, show: MediaItem, credentials: dict[str, Any] | None,
    ) -> MediaItem | None:
        if show.content_type is not ContentType.SHOW:
            return None
        try:
            user_id = self._user_id(credentials)
        except ProviderError:
            return None
        params = {
            "UserId": user_id,
            "SeriesId": show.provider_item_id,
            "Limit": 1,
            "Fields": _INCLUDE_FIELDS,
        }
        try:
            data = await self._get("/Shows/NextUp", credentials,
                                   params=params)
        except ProviderError:
            return None
        items = (data or {}).get("Items") or []
        if not items:
            return None
        return self._make_item(items[0])

    def invalidate_caches(self) -> None:
        # Drop the library-id index so the next availability probe
        # rebuilds it. Doesn't touch the auth state or http client.
        self.__dict__.pop("_index_cache", None)

    async def find_by_canonical_id(
        self, canonical_id: str, credentials: dict[str, Any] | None,
    ) -> MediaItem | None:
        if not canonical_id or ":" not in canonical_id:
            return None
        scheme, value = canonical_id.split(":", 1)
        index = await self._provider_index(credentials)
        if index is None:
            return None
        return index.get((scheme.lower(), value.lower()))

    # ----- Per-source provider-id index ------------------------------
    #
    # AnyProviderIdEquals is unreliable across Jellyfin versions — some
    # silently ignore it and return arbitrary items. Instead, fetch
    # the whole movie/series catalog once with ProviderIds populated,
    # build a (scheme, id) -> MediaItem dict, and cache for an hour.
    # Lookups are then local and exact.

    _INDEX_TTL_SECONDS = 3600

    async def _provider_index(
        self, credentials: dict[str, Any] | None,
    ) -> dict[tuple[str, str], MediaItem] | None:
        import asyncio
        from time import monotonic
        creds_key = (credentials or {}).get("user_id") or ""
        lock = self.__dict__.setdefault("_index_lock", asyncio.Lock())
        async with lock:
            cached = getattr(self, "_index_cache", None)
            if cached and cached.get("user") == creds_key:
                if monotonic() - cached["at"] < self._INDEX_TTL_SECONDS:
                    return cached["index"]
            built = await self._build_provider_index(credentials, creds_key)
            # Cache failures briefly so 24 concurrent probes don't all
            # serially retry a slow / unreachable server. 60s is short
            # enough that recovery feels prompt; long enough to avoid
            # the stampede.
            if built is None:
                self._index_cache = {  # type: ignore[attr-defined]
                    "user": creds_key,
                    "at": monotonic() - (self._INDEX_TTL_SECONDS - 60),
                    "index": {},
                }
                return {}
            return built

    async def _build_provider_index(
        self, credentials: dict[str, Any] | None, creds_key: str,
    ) -> dict[tuple[str, str], MediaItem] | None:
        try:
            user_id = self._user_id(credentials)
        except ProviderError:
            return None
        index: dict[tuple[str, str], MediaItem] = {}

        # Slim Fields: only what _make_item actually consumes plus the
        # ProviderIds we're keying by. Genres/People/Chapters are
        # heavy and unused in the lookup-result MediaItem.
        slim_fields = (
            "Overview,UserData,RunTimeTicks,ProductionYear,"
            "OfficialRating,ProviderIds,SeriesId,ParentIndexNumber,"
            "IndexNumber,SeriesName"
        )
        # Page through the library so a single request doesn't have
        # to materialize thousands of items at once.
        page_size = 500
        offset = 0
        while True:
            params = {
                "Recursive": "true",
                "IncludeItemTypes": "Movie,Series",
                "Fields": slim_fields,
                "Limit": page_size,
                "StartIndex": offset,
            }
            try:
                data = await self._get(
                    f"/Users/{user_id}/Items", credentials, params=params,
                )
            except ProviderError as exc:
                log.debug("provider-index fetch failed: %s", exc)
                return None
            page = (data or {}).get("Items") or []
            for it in page:
                prov_ids = it.get("ProviderIds") or {}
                for k, v in prov_ids.items():
                    if not v:
                        continue
                    index[(k.lower(), str(v).lower())] = self._make_item(it)
            if len(page) < page_size:
                break
            offset += page_size
            if offset > 50_000:  # sanity stop
                break
        log.debug("provider-index built: %d ids", len(index))
        self._index_cache = {  # type: ignore[attr-defined]
            "user": creds_key,
            "at": __import__("time").monotonic(),
            "index": index,
        }
        return index

    async def _search_by_canonical(
        self, scheme: str, value: str,
        credentials: dict[str, Any] | None, user_id: str,
    ) -> MediaItem | None:
        from . import metadata as _md
        token = _md.tmdb_token()
        if not token:
            log.debug("avail pass2 %s:%s no tmdb token", scheme, value)
            return None
        client = _md.TMDBClient(token)
        try:
            tries: list[tuple[str, str]] = []
            if scheme.lower() == "tmdb":
                tries = [("movie", value), ("tv", value)]
            elif scheme.lower() == "tvdb":
                tries = [("tv", value)]
            title: str | None = None
            year: int | None = None
            for k, v in tries:
                try:
                    detail = (await client.movie(v)) if k == "movie" \
                        else await client.tv(v)
                except Exception:
                    detail = None
                if detail:
                    title = detail.get("title") or detail.get("name")
                    date = (detail.get("release_date")
                            or detail.get("first_air_date") or "")
                    if len(date) >= 4:
                        try:
                            year = int(date[:4])
                        except ValueError:
                            year = None
                    if title:
                        log.debug("avail pass2 %s:%s tmdb resolved: %r (%s)",
                                  scheme, value, title, year)
                        break
        finally:
            await client.close()

        if not title:
            log.debug("avail pass2 %s:%s no tmdb title", scheme, value)
            return None
        params = {
            "Recursive": "true",
            "SearchTerm": title,
            "IncludeItemTypes": "Movie,Series",
            "Limit": 5,
            "Fields": _INCLUDE_FIELDS,
        }
        if year:
            params["Years"] = str(year)
        try:
            data = await self._get(
                f"/Users/{user_id}/Items", credentials, params=params,
            )
        except ProviderError as exc:
            log.debug("avail pass2 %s:%s jf-error: %s", scheme, value, exc)
            return None
        items = (data or {}).get("Items") or []
        log.debug(
            "avail pass2 %s:%s search %r year=%s -> %d hits: %s",
            scheme, value, title, year, len(items),
            [(it.get("Name"), it.get("ProductionYear")) for it in items],
        )
        norm_title = title.lower()
        for it in items:
            it_title = (it.get("Name") or "").lower()
            it_year = it.get("ProductionYear")
            if it_title == norm_title and (
                year is None or it_year == year
            ):
                return self._make_item(it)
        return None

    async def get_similar(
        self, item: MediaItem, credentials: dict[str, Any] | None,
        limit: int = 12,
    ) -> list[MediaItem]:
        user_id = self._user_id(credentials)
        params = {
            "UserId": user_id,
            "Limit": limit,
            "Fields": _INCLUDE_FIELDS,
        }
        try:
            data = await self._get(
                f"/Items/{item.provider_item_id}/Similar",
                credentials, params=params,
            )
        except ProviderError:
            return []
        return [self._make_item(it) for it in (data or {}).get("Items", [])]

    async def get_recently_added(
        self, credentials: dict[str, Any] | None,
        max_content_rating_index: int | None = None,
        limit: int = 24,
    ) -> list[MediaItem]:
        user_id = self._user_id(credentials)
        params = {
            "Limit": limit,
            "Fields": _INCLUDE_FIELDS,
            "IncludeItemTypes": "Movie,Series,Episode,MusicAlbum",
        }
        try:
            data = await self._get(
                f"/Users/{user_id}/Items/Latest",
                credentials, params=params,
            )
        except ProviderError:
            return []
        # /Latest returns a flat list (not wrapped in {"Items": [...]}).
        if isinstance(data, list):
            return [self._make_item(it) for it in data]
        return [self._make_item(it) for it in (data or {}).get("Items", [])]

    async def get_next_episode(
        self, item: MediaItem, credentials: dict[str, Any] | None,
    ) -> MediaItem | None:
        if item.content_type is not ContentType.EPISODE or not item.parent_id:
            return None
        user_id = self._user_id(credentials)
        # Pull the show's full episode list and find what follows the
        # current one. Cheaper than a per-call NextUp query and keeps
        # behavior predictable across season boundaries.
        try:
            data = await self._get(
                f"/Shows/{item.parent_id}/Episodes",
                credentials,
                params={"UserId": user_id, "Fields": _INCLUDE_FIELDS},
            )
        except ProviderError:
            return None
        episodes = (data or {}).get("Items", []) or []
        for idx, jf in enumerate(episodes):
            if jf.get("Id") == item.provider_item_id:
                if idx + 1 < len(episodes):
                    return self._make_item(episodes[idx + 1])
                return None
        return None

    # ------------------------------------------------------------------
    # playback
    # ------------------------------------------------------------------

    async def get_stream_url(
        self, item: MediaItem, credentials: dict[str, Any] | None,
    ) -> StreamInfo:
        creds = credentials or {}
        token = creds.get("access_token")
        if not token:
            raise ProviderAuthError("no Jellyfin token")
        # Use the simple ?static=true direct-stream URL where possible.
        # Real direct-play decisioning would call /Items/{id}/PlaybackInfo
        # and pick a media source — leave that as a follow-up.
        url = (
            f"{self.server_url}/Videos/{item.provider_item_id}/stream"
            f"?static=true&api_key={token}"
        )
        start = item.progress_seconds or 0.0
        if start and item.runtime_seconds:
            # Don't resume right at the end.
            if start >= 0.95 * item.runtime_seconds:
                start = 0.0
        return StreamInfo(url=url, start_offset=start)

    async def report_progress(
        self, item: MediaItem, position_seconds: float,
        credentials: dict[str, Any] | None,
        completed: bool = False,
    ) -> None:
        body = {
            "ItemId": item.provider_item_id,
            "PositionTicks": _seconds_to_ticks(position_seconds),
            "IsPaused": False,
            "PlayMethod": "DirectStream",
        }
        path = "/Sessions/Playing/Stopped" if completed else "/Sessions/Playing/Progress"
        try:
            await self._post(path, credentials, json=body)
        except ProviderError as exc:
            log.exception("jellyfin progress report failed")

    async def set_watched(
        self, item: MediaItem, watched: bool,
        credentials: dict[str, Any] | None,
    ) -> None:
        try:
            user_id = self._user_id(credentials)
        except ProviderError as exc:
            log.exception("jellyfin set_watched: no user id")
            return
        path = f"/Users/{user_id}/PlayedItems/{item.provider_item_id}"
        try:
            if watched:
                await self._post(path, credentials)
            else:
                await self._delete(path, credentials)
        except ProviderError as exc:
            log.exception("jellyfin set_watched failed")
