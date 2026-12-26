"""Fan-out content queries across configured sources.

The shell asks the aggregator for "continue watching" / "library" /
"search" results. The aggregator queries every relevant source in
parallel, dedupes by canonical id, returns a sorted list. UI consumers
get progressive callbacks so a slow source doesn't block fast ones.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from .models import Capability, ContentType, MediaItem
from .profile import Profile, ProfileManager
from .providers import MediaProvider, ProviderAuthError, ProviderError
from .source_manager import SourceManager

log = logging.getLogger(__name__)


PartialCallback = Callable[[str, list[MediaItem]], None]
DoneCallback = Callable[[list[MediaItem]], None]
ErrorCallback = Callable[[str, BaseException], None]


def _dedup(items: Iterable[MediaItem]) -> list[MediaItem]:
    seen: dict[str, MediaItem] = {}
    for it in items:
        key = it.dedup_key
        cur = seen.get(key)
        if cur is None:
            seen[key] = it
            continue
        # Prefer the one with progress data when deduping.
        if (it.progress_seconds or 0) > (cur.progress_seconds or 0):
            seen[key] = it
    return list(seen.values())


class ContentAggregator:
    """Queries multiple providers in parallel.

    Async-only — UI callers schedule via ``async_loop.run_async``.
    """

    def __init__(self,
                 sources: SourceManager,
                 profiles: ProfileManager) -> None:
        self.sources = sources
        self.profiles = profiles
        # Per-source last error message — populated whenever a query
        # raises ProviderError. Cleared on the next successful query
        # for that source. Home polls this to render the error banner.
        self.source_errors: dict[str, str] = {}
        #: channel key -> (fetched_at, items)
        self._subscription_cache: dict = {}
        #: source_id -> "auth" | "unreachable"; drives which recovery
        #: the shell offers.
        self.source_error_kinds: dict[str, str] = {}

    # ------------------------------------------------------------------
    # filters
    # ------------------------------------------------------------------

    def _eligible(self, profile: Profile, capability: Capability,
                  ) -> list[tuple[str, MediaProvider, dict[str, Any] | None]]:
        out: list[tuple[str, MediaProvider, dict[str, Any] | None]] = []
        allowed = profile.allowed_sources
        for cfg, prov in self.sources.providers_for():
            if allowed is not None and cfg.id not in allowed:
                continue
            if capability not in prov.get_capabilities():
                continue
            creds = self.profiles.credentials_for(profile.id, cfg.id)
            out.append((cfg.id, prov, creds))
        return out

    def _apply_kid_filter(self, profile: Profile,
                          items: list[MediaItem]) -> list[MediaItem]:
        return [it for it in items if profile.allows(it)]

    def _local_sources(self, profile: Profile):
        """Enabled (config, provider) pairs this profile may use."""
        allowed = profile.allowed_sources
        return [
            (cfg, prov) for cfg, prov in self.sources.providers_for()
            if cfg.enabled and (allowed is None or cfg.id in allowed)
        ]

    # ------------------------------------------------------------------
    # query primitives
    # ------------------------------------------------------------------

    async def _gather(
        self,
        profile: Profile,
        capability: Capability,
        per_source: Callable[[MediaProvider, dict[str, Any] | None],
                             Awaitable[list[MediaItem]]],
    ) -> list[MediaItem]:
        targets = self._eligible(profile, capability)
        if not targets:
            return []

        async def _safe(sid: str, prov: MediaProvider,
                        creds: dict[str, Any] | None) -> list[MediaItem]:
            try:
                result = await per_source(prov, creds)
                # Clear sticky error on first success.
                self.source_errors.pop(sid, None)
                self.source_error_kinds.pop(sid, None)
                return result
            except ProviderAuthError as exc:
                # Rejected credentials are not a connectivity problem:
                # retrying forever won't help, signing in again will.
                log.warning("%s rejected our credentials: %s", sid, exc)
                self.source_errors[sid] = str(exc) or "sign-in expired"
                self.source_error_kinds[sid] = "auth"
                return []
            except ProviderError as exc:
                log.exception(f"{sid} query failed")
                self.source_errors[sid] = str(exc) or type(exc).__name__
                self.source_error_kinds[sid] = "unreachable"
                return []
            except Exception as exc:  # pragma: no cover
                log.exception(f"{sid} query crashed")
                self.source_errors[sid] = str(exc) or type(exc).__name__
                self.source_error_kinds[sid] = "unreachable"
                return []

        results = await asyncio.gather(
            *(_safe(sid, prov, creds) for sid, prov, creds in targets)
        )
        merged: list[MediaItem] = []
        for batch in results:
            merged.extend(batch)
        return self._apply_kid_filter(profile, _dedup(merged))

    # ------------------------------------------------------------------
    # public queries
    # ------------------------------------------------------------------

    async def continue_watching(self, profile: Profile,
                                limit: int = 12) -> list[MediaItem]:
        items = await self._gather(
            profile, Capability.RESUME,
            lambda p, c: p.get_continue_watching(c, limit=limit),
        )
        # Drop items effectively finished — they shouldn't keep
        # pestering the user from Continue Watching.
        items = [it for it in items
                 if (it.progress_fraction or 0.0) < 0.95]
        # Sort by last-played timestamp (newest first). Falls back
        # to in-item progress position so providers without that
        # field still produce a stable order.
        items.sort(
            key=lambda it: (
                str(it.extras.get("last_played") or ""),
                it.progress_seconds or 0,
            ),
            reverse=True,
        )
        return items[:limit]

    #: How long a channel's fetched items stay fresh. A household with
    #: fifty subscriptions must not fan out fifty plugin calls every
    #: time Home appears (docs/subscriptions.md).
    SUBSCRIPTION_TTL_S = 15 * 60
    #: Concurrent channel fetches, so one slow plugin can't stall the
    #: rest of the feed.
    SUBSCRIPTION_FANOUT = 6

    async def subscription_feed(self, profile: Profile, channels,
                                limit: int = 24,
                                force: bool = False) -> list[MediaItem]:
        """Newest items across every followed creator, merged.

        You follow people, not sources, so this is one rail rather than
        one per source. Results are cached per channel; a stale channel
        is refetched, a fresh one is served from memory.
        """
        import asyncio
        import time

        cache = self._subscription_cache
        now = time.monotonic()
        sem = asyncio.Semaphore(self.SUBSCRIPTION_FANOUT)

        async def _one(channel):
            if (profile.allowed_sources is not None
                    and channel.source_id not in profile.allowed_sources):
                return []
            hit = cache.get(channel.key)
            if hit and not force and now - hit[0] < self.SUBSCRIPTION_TTL_S:
                return hit[1]
            try:
                prov = self.sources.provider(channel.source_id)
            except KeyError:
                # Source removed since you followed them; the row stays
                # so re-adding the source restores the subscription.
                return []
            fetch = getattr(prov, "get_channel_contents", None)
            if fetch is None or not channel.url:
                return []
            async with sem:
                try:
                    items = await fetch(channel.url, limit=limit)
                except Exception:
                    log.warning("subscription fetch failed for %s",
                                channel.name)
                    # Serve whatever we had rather than blanking the rail.
                    return hit[1] if hit else []
            cache[channel.key] = (now, items)
            return items

        batches = await asyncio.gather(*[_one(c) for c in channels])
        merged = [item for batch in batches for item in batch]
        merged = self._apply_kid_filter(profile, merged)
        return _dedup(merged)[:limit]

    def feed_sources(self, profile: Profile) -> list[tuple[str, str]]:
        """(source_id, display_name) for sources that publish a feed."""
        out = []
        for sid, prov, _creds in self._eligible(profile, Capability.FEED):
            cfg = self.sources.config(sid)
            out.append((sid, (cfg.display_name if cfg else None)
                        or prov.display_name or sid))
        return out

    async def feed(self, profile: Profile, source_id: str,
                   limit: int = 24) -> list[MediaItem]:
        """One source's feed. Kept per-source rather than merged: a
        feed is the source's own editorial order, and blending several
        into one rail loses both the ordering and the attribution."""
        for sid, prov, creds in self._eligible(profile, Capability.FEED):
            if sid != source_id:
                continue
            try:
                items = await prov.list_library(
                    ContentType.VIDEO, creds, limit=limit)
            except Exception:
                log.exception("%s feed failed", sid)
                self.source_errors[sid] = "feed unavailable"
                return []
            return self._apply_kid_filter(profile, items)
        return []

    async def list_library(self, profile: Profile, content_type: ContentType,
                           limit: int = 60) -> list[MediaItem]:
        cap = {
            ContentType.MOVIE: Capability.MOVIES,
            ContentType.SHOW: Capability.TV,
            ContentType.MUSIC_ALBUM: Capability.MUSIC,
            ContentType.MUSIC_ARTIST: Capability.MUSIC,
        }.get(content_type, Capability.MOVIES)
        return await self._gather(
            profile, cap,
            lambda p, c: p.list_library(content_type, c, limit=limit),
        )

    async def search(self, profile: Profile, query: str) -> list[MediaItem]:
        return await self._gather(
            profile, Capability.SEARCH,
            lambda p, c: p.search(query, c),
        )

    async def search_tmdb(self, profile: Profile, query: str,
                          limit: int = 24) -> list[MediaItem]:
        """TMDB /search/multi for ``query``, returned as MediaItems
        with provider_id="" and canonical_id="tmdb:N".

        Empty when no TMDB token configured. Includes availability
        probe so existing-in-library hits get the green badge.
        """
        from . import metadata
        token = metadata.tmdb_token()
        if not token:
            return []
        client = metadata.TMDBClient(token)
        try:
            try:
                hits = await client.search_multi(query)
            except Exception:
                hits = []
        finally:
            await client.close()
        out: list[MediaItem] = []
        for hit in hits[:limit]:
            mt = hit.get("media_type")
            if mt not in ("movie", "tv"):
                continue
            tmdb_id = hit.get("id")
            title = hit.get("title") or hit.get("name") or ""
            if not title or not tmdb_id:
                continue
            year = None
            date = (hit.get("release_date")
                    or hit.get("first_air_date") or "")
            if len(date) >= 4:
                try:
                    year = int(date[:4])
                except ValueError:
                    pass
            out.append(MediaItem(
                provider_id="",
                provider_item_id=f"tmdb:{tmdb_id}",
                title=title,
                content_type=(ContentType.SHOW if mt == "tv"
                              else ContentType.MOVIE),
                description=hit.get("overview") or "",
                year=year,
                poster_url=metadata.poster_url(hit.get("poster_path")),
                backdrop_url=metadata.backdrop_url(hit.get("backdrop_path")),
                canonical_id=f"tmdb:{tmdb_id}",
                extras={"tmdb_search": True, "tmdb_kind": mt},
            ))
        await self._probe_availability(profile, out)
        return self._apply_kid_filter(profile, out)

    async def recently_added(self, profile: Profile,
                             limit: int = 24) -> list[MediaItem]:
        items = await self._gather(
            profile, Capability.MOVIES,  # any provider that lists items
            lambda p, c: p.get_recently_added(c, limit=limit),
        )
        return items[:limit]

    async def trakt_history(self, profile: Profile,
                            limit: int = 24) -> list[MediaItem]:
        """User's recent Trakt history (watched-anywhere).

        Distinct from local Continue Watching — covers items watched
        on other devices / services scrobbled to Trakt.
        """
        import asyncio

        from . import metadata, trakt
        hits = await trakt.user_history(profile.id, limit=limit * 2)
        # Trakt returns episodes individually; collapse so a binge of
        # one show doesn't fill the rail with the same poster.
        seen: set[str] = set()
        out: list[MediaItem] = []
        for hit in hits:
            ids = hit.get("ids") or {}
            tmdb_id = ids.get("tmdb")
            title = hit.get("title") or ""
            if not title or not tmdb_id:
                continue
            key = f"tmdb:{tmdb_id}"
            if key in seen:
                continue
            seen.add(key)
            kind = hit.get("kind", "movie")
            out.append(MediaItem(
                provider_id="",
                provider_item_id=str(tmdb_id),
                title=title,
                content_type=(ContentType.SHOW if kind == "show"
                              else ContentType.MOVIE),
                description=hit.get("overview") or "",
                year=hit.get("year"),
                canonical_id=key,
                extras={"trakt_history": True,
                        "imdb_id": ids.get("imdb"),
                        "watched_at": hit.get("watched_at")},
            ))
            if len(out) >= limit:
                break
        if metadata.tmdb_token() and out:
            await asyncio.gather(
                *[self._attach_tmdb_image(it) for it in out],
                return_exceptions=True,
            )
        await self._probe_availability(profile, out)
        return self._apply_kid_filter(profile, out)

    async def trakt_watchlist(self, profile: Profile,
                              limit: int = 24) -> list[MediaItem]:
        """Items on the active profile's Trakt watchlist.

        Same shape as trakt_recommendations — provider_id="" and
        availability gets probed before returning.
        """
        import asyncio

        from . import metadata, trakt
        hits = await trakt.user_watchlist(profile.id, limit=limit)
        out: list[MediaItem] = []
        for hit in hits:
            ids = hit.get("ids") or {}
            tmdb_id = ids.get("tmdb")
            title = hit.get("title") or ""
            if not title:
                continue
            kind = hit.get("kind", "movie")
            canonical = f"tmdb:{tmdb_id}" if tmdb_id else None
            out.append(MediaItem(
                provider_id="",
                provider_item_id=str(tmdb_id or ids.get("imdb") or title),
                title=title,
                content_type=(ContentType.SHOW if kind == "show"
                              else ContentType.MOVIE),
                description=hit.get("overview") or "",
                year=hit.get("year"),
                canonical_id=canonical,
                extras={"trakt_watchlist": True,
                        "imdb_id": ids.get("imdb")},
            ))
        if metadata.tmdb_token() and out:
            await asyncio.gather(
                *[self._attach_tmdb_image(it) for it in out],
                return_exceptions=True,
            )
        await self._probe_availability(profile, out)
        return self._apply_kid_filter(profile, out)

    async def trakt_recommendations(self, profile: Profile,
                                    limit: int = 24) -> list[MediaItem]:
        """Trakt-personalized recs for ``profile``.

        Same shape as trending() — provider_id="" and tap should
        resolve to a local match before navigating.
        """
        import asyncio

        from . import metadata, trakt
        hits = await trakt.recommendations(profile.id, limit=limit)
        out: list[MediaItem] = []
        for hit in hits:
            ids = hit.get("ids") or {}
            tmdb_id = ids.get("tmdb")
            title = hit.get("title") or ""
            if not title:
                continue
            kind = hit.get("kind", "movie")
            canonical = f"tmdb:{tmdb_id}" if tmdb_id else None
            out.append(MediaItem(
                provider_id="",
                provider_item_id=str(tmdb_id or ids.get("imdb") or title),
                title=title,
                content_type=(ContentType.SHOW if kind == "show"
                              else ContentType.MOVIE),
                description=hit.get("overview") or "",
                year=hit.get("year"),
                canonical_id=canonical,
                extras={"trakt_recommendation": True,
                         "imdb_id": ids.get("imdb")},
            ))
        # Trakt's reply doesn't include posters. Fetch them in
        # parallel from TMDB (cache-aware via metadata.enrich) so
        # the rail tiles aren't blank cards.
        tmdb = metadata.tmdb_token()
        if tmdb and out:
            await asyncio.gather(
                *[self._attach_tmdb_image(it) for it in out],
                return_exceptions=True,
            )
        await self._probe_availability(profile, out)
        return self._apply_kid_filter(profile, out)

    async def _attach_tmdb_image(self, item: MediaItem) -> None:
        from . import metadata
        try:
            extras = await metadata.enrich(item)
        except Exception:
            return
        if extras.get("poster_url"):
            item.poster_url = extras["poster_url"]
        if extras.get("backdrop_url"):
            item.backdrop_url = extras["backdrop_url"]

    async def _probe_availability(self, profile: Profile,
                                  items: list[MediaItem]) -> None:
        """Mark each item with extras["available_in"] = list of source
        display names that have a match by canonical_id.

        TMDB and Trakt lists carry no certification, so an unrated item
        also takes the rating of the first match that has one. That is
        what lets a kid profile see the ones it's allowed to.

        Concurrency is throttled with a semaphore so a discovery rail
        with 24 items doesn't fire 24+ parallel requests at the source
        and read-timeout the whole rail.
        """
        import asyncio
        eligible = self._local_sources(profile)
        if not eligible:
            return

        # Credentials don't change between items in one probe; reading
        # them per-source upfront avoids a 24-tile rail hitting SQLite
        # 24×N_sources times for the same N_sources rows.
        creds_by_source = {
            cfg.id: self._creds(profile, cfg.id) for cfg, _ in eligible
        }

        semaphore = asyncio.Semaphore(4)

        async def _check(item: MediaItem) -> None:
            if not item.canonical_id:
                return
            found: list[str] = []
            for cfg, prov in eligible:
                creds = creds_by_source.get(cfg.id)
                async with semaphore:
                    try:
                        hit = await prov.find_by_canonical_id(
                            item.canonical_id, creds,
                        )
                    except Exception:
                        hit = None
                if hit is not None:
                    found.append(cfg.display_name)
                    if item.rating is None:
                        item.rating = hit.rating
            if found:
                item.extras["available_in"] = found

        await asyncio.gather(
            *[_check(it) for it in items],
            return_exceptions=True,
        )

    def _creds(self, profile: Profile, source_id: str):
        # Aggregator doesn't hold a ProfileManager reference; fetch
        # credentials directly via db to avoid a circular import.
        from . import db
        row = db.conn().execute(
            "SELECT credentials_json FROM source_credentials "
            "WHERE profile_id = ? AND source_id = ?",
            (profile.id, source_id),
        ).fetchone()
        if not row:
            return None
        return db.from_json(row["credentials_json"]) or None

    async def top_genre(self, profile: Profile) -> str | None:
        """Most-watched genre across the profile's completed items.

        Returns None when there's not enough signal yet.
        """
        items = await self._gather(
            profile, Capability.MOVIES,
            lambda p, c: p.completed_items(c, limit=200),
        )
        if not items:
            return None
        from collections import Counter
        counter: Counter = Counter()
        for it in items:
            for g in it.genres or []:
                counter[g] += 1
        if not counter:
            return None
        # Need at least 3 picks before we trust a "preference."
        most_common = counter.most_common(1)[0]
        if most_common[1] < 3:
            return None
        return most_common[0]

    async def by_genre(self, profile: Profile, genre: str,
                       limit: int = 24) -> list[MediaItem]:
        items = await self._gather(
            profile, Capability.MOVIES,
            lambda p, c: p.list_by_genre(
                genre, ContentType.MOVIE, c, limit=limit,
            ),
        )
        return items[:limit]

    async def matches_for(self, profile: Profile,
                          item: MediaItem) -> list[MediaItem]:
        """Every source's copy of ``item``.

        Prefers the canonical id, and falls back to a title search
        filtered by ``match_key`` so libraries without TMDB ids still
        get a choice of source instead of silently playing whichever
        copy the dedup happened to keep.
        """
        if item.canonical_id:
            found = await self.all_matches(profile, item.canonical_id)
            if found:
                return found

        import asyncio
        wanted = item.match_key
        eligible = self._eligible(profile, Capability.SEARCH)
        if not eligible or not item.title:
            return []

        async def _search(sid, prov, creds):
            try:
                hits = await prov.search(item.title, creds)
            except Exception:
                return []
            return [h for h in hits
                    if h.match_key == wanted and profile.allows(h)]

        results = await asyncio.gather(
            *[_search(sid, prov, creds) for sid, prov, creds in eligible],
        )
        # One per source, original first so the picker's default is the
        # copy the user actually opened.
        out: list[MediaItem] = [item]
        seen = {item.provider_id}
        for hits in results:
            for hit in hits:
                if hit.provider_id not in seen:
                    seen.add(hit.provider_id)
                    out.append(hit)
        return out if len(out) > 1 else []

    async def all_matches(self, profile: Profile,
                          canonical_id: str) -> list[MediaItem]:
        """Return every local source's match for ``canonical_id``.

        Used by the detail page's "Play from" picker when the same
        title is present on more than one configured source.
        """
        import asyncio
        eligible = self._local_sources(profile)
        if not eligible or not canonical_id:
            return []

        async def _check(cfg, prov):
            creds = self._creds(profile, cfg.id)
            try:
                return await prov.find_by_canonical_id(
                    canonical_id, creds,
                )
            except Exception:
                return None

        results = await asyncio.gather(
            *[_check(cfg, prov) for cfg, prov in eligible],
            return_exceptions=False,
        )
        return [r for r in results
                if r is not None and profile.allows(r)]

    async def trending(self, profile: Profile,
                       limit: int = 24) -> list[MediaItem]:
        """TMDB-powered Trending rail.

        Items have an empty provider_id; tile activation should do a
        title-based search to find a local match before navigating.
        Empty list when no TMDB token is configured.
        """
        from . import metadata
        hits = await metadata.trending_items(limit=limit)
        out: list[MediaItem] = []
        for hit in hits:
            kind = hit.get("kind")
            tmdb_id = hit.get("id")
            if not tmdb_id:
                continue
            title = hit.get("title") or hit.get("name") or ""
            if not title:
                continue
            year = None
            date_str = hit.get("release_date") or hit.get("first_air_date")
            if date_str and len(date_str) >= 4:
                try:
                    year = int(date_str[:4])
                except ValueError:
                    pass
            out.append(MediaItem(
                provider_id="",
                provider_item_id=f"tmdb:{tmdb_id}",
                title=title,
                content_type=(ContentType.SHOW if kind == "tv"
                              else ContentType.MOVIE),
                description=hit.get("overview") or "",
                year=year,
                poster_url=metadata.poster_url(hit.get("poster_path")),
                backdrop_url=metadata.backdrop_url(hit.get("backdrop_path")),
                canonical_id=f"tmdb:{tmdb_id}",
                extras={"trending": True, "tmdb_kind": kind},
            ))
        await self._probe_availability(profile, out)
        return self._apply_kid_filter(profile, out)
