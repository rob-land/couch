"""Abstract MediaProvider interface.

Moved to the shared suite package (2026-07-29); re-exported here for
couch's existing import sites. See ``suite_providers.aio.base``.
"""

from suite_providers.aio.base import (
    AuthKind,
    MediaProvider,
    ProviderAuthError,
    ProviderError,
    ProviderUnreachableError,
)

__all__ = [
    "AuthKind",
    "MediaProvider",
    "ProviderAuthError",
    "ProviderError",
    "ProviderUnreachableError",
]
