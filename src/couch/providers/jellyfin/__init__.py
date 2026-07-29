"""Jellyfin provider.

Implementation moved to ``suite_providers.aio.jellyfin`` (2026-07-29);
re-exported here for couch's existing import sites.
"""

from suite_providers.aio.jellyfin import JellyfinProvider

__all__ = ["JellyfinProvider"]
