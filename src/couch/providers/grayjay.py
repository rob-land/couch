"""Grayjay plugins as a couch source.

Grayjay plugins are JavaScript extractors for streaming platforms
(PeerTube, Odysee, Rumble, …). The host that runs them lives in
``suite_providers.grayjay``; this is the thin adapter that presents one
installed plugin as a couch ``MediaProvider``.

Plugins are never bundled: the user picks one, we fetch its config and
script at runtime and cache them under the XDG data dir. Each plugin
carries its own license (FUTO's first-party ones are AGPL-3.0).

The source's config carries ``plugin_url`` (the config JSON URL) and,
once installed, ``plugin_id``. No credentials are involved — Grayjay
plugins have no accounts of their own — so the ``credentials`` arguments
are accepted and ignored.
"""

from __future__ import annotations

import asyncio
from typing import Any

from ..models import (
    AuthStatus,
    Capability,
    ContentType,
    MediaItem,
    SourceConfig,
    StreamInfo,
)
from .base import AuthKind, MediaProvider, ProviderError


class GrayjayProvider(MediaProvider):
    provider_id = "grayjay"
    display_name = "Grayjay plugin"

    def __init__(self) -> None:
        super().__init__()
        self._inner: Any = None

    def configure(self, source: SourceConfig) -> None:
        super().configure(source)
        self.source_display_name = (source.display_name
                                    or self.config.get("plugin_name")
                                    or self.display_name)

    # -- plumbing ---------------------------------------------------------

    async def _provider(self):
        """Load (installing if needed) the plugin this source names."""
        if self._inner is not None:
            return self._inner
        url = self.config.get("plugin_url")
        plugin_id = self.config.get("plugin_id")
        if not (url or plugin_id):
            raise ProviderError("no Grayjay plugin configured for this source")

        def load():
            from suite_providers.grayjay import PluginManager

            mgr = PluginManager()
            plugin = mgr.get(plugin_id) if plugin_id else None
            if plugin is None:
                plugin = mgr.install(url)
            return plugin.load()

        try:
            self._inner = await asyncio.to_thread(load)
        except ImportError as e:      # engine extra not installed
            raise ProviderError(
                "Grayjay support needs the plugin engine: "
                "pip install 'suite-providers[grayjay]' (or Node 18+)") from e
        except Exception as e:
            raise ProviderError(f"could not load plugin: {e}") from e
        return self._inner

    # -- MediaProvider -----------------------------------------------------

    #: Plugin feeds are public (or the plugin carries its own auth) —
    #: there is no couch-level account to sign in to.
    auth_kind = AuthKind.NONE

    def get_capabilities(self) -> set[Capability]:
        # A plugin exposes one flat feed. Claiming MOVIES filed every
        # PeerTube clip under the Movies library alongside real films.
        return {Capability.FEED, Capability.SEARCH}

    async def authenticate(self, credentials=None) -> AuthStatus:
        try:
            await self._provider()
        except ProviderError as e:
            return AuthStatus(ok=False, message=str(e))
        return AuthStatus(ok=True)

    async def list_library(self, content_type: ContentType,
                           credentials=None,
                           max_content_rating_index: int | None = None,
                           limit: int = 60) -> list[MediaItem]:
        if content_type is not ContentType.VIDEO:
            # One flat feed, no library hierarchy: only the feed query
            # is meaningful here.
            return []
        provider = await self._provider()
        return self._retag(await provider.list_library(limit=limit))

    async def search(self, query: str, credentials=None,
                     max_content_rating_index: int | None = None,
                     ) -> list[MediaItem]:
        provider = await self._provider()
        return self._retag(await provider.search(query))

    async def get_continue_watching(self, credentials=None,
                                    max_content_rating_index: int | None = None,
                                    limit: int = 12) -> list[MediaItem]:
        return []   # plugins hold no watch state; couch's DB does

    async def get_channel_contents(self, channel_url: str,
                                   limit: int = 24) -> list[MediaItem]:
        provider = await self._provider()
        return self._retag(
            await provider.get_channel_contents(channel_url, limit=limit))

    async def search_channels(self, query: str,
                              limit: int = 24) -> list[dict]:
        provider = await self._provider()
        return await provider.search_channels(query, limit=limit)

    async def get_stream_url(self, item: MediaItem,
                             credentials=None) -> StreamInfo:
        provider = await self._provider()
        return await provider.get_stream_url(item)

    async def report_progress(self, item: MediaItem, position_seconds: float,
                              credentials=None, completed: bool = False) -> None:
        return None

    async def close(self) -> None:
        if self._inner is not None:
            inner, self._inner = self._inner, None
            await inner.close()

    # -- helpers -----------------------------------------------------------

    def _retag(self, items: list[MediaItem]) -> list[MediaItem]:
        """Stamp items with this source's id so couch's aggregator,
        watch-state, and credential lookups key off the configured
        source rather than the plugin's own id."""
        from dataclasses import replace

        name = self.source_display_name or self.display_name
        out = []
        for i in items:
            extras = dict(i.extras or {})
            # The shelf badges the source, not the plugin host.
            extras.setdefault("source_display_name", name)
            out.append(replace(
                i, provider_id=self.source_id or self.provider_id,
                extras=extras))
        return out
