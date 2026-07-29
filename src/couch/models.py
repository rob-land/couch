"""Core value types shared across the shell.

The media domain moved into the shared suite package (2026-07-29) so
couch, zoetrope, and hearth drive one provider layer; this module
re-exports it for couch's existing import sites.
"""

from suite_providers.media import (
    AuthStatus,
    Capability,
    ContentRating,
    ContentType,
    MediaItem,
    SourceConfig,
    StreamInfo,
    rating_at_or_below,
)

__all__ = [
    "AuthStatus",
    "Capability",
    "ContentRating",
    "ContentType",
    "MediaItem",
    "SourceConfig",
    "StreamInfo",
    "rating_at_or_below",
]
