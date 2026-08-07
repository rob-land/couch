"""Built-in media providers.

Each provider implements ``MediaProvider`` from ``base``. Register a
new provider by adding it to ``REGISTRY`` so the source-management UI
can offer it in the "Add Source" gallery.
"""

from __future__ import annotations

from .base import (
    AuthKind,
    MediaProvider,
    ProviderAuthError,
    ProviderError,
    ProviderUnreachableError,
)
from .grayjay import GrayjayProvider
from .jellyfin import JellyfinProvider

# provider_id -> class
REGISTRY: dict[str, type[MediaProvider]] = {
    "jellyfin": JellyfinProvider,
    "grayjay": GrayjayProvider,
}


def auth_kind(provider_id: str) -> AuthKind:
    """How a source of this provider type signs in.

    Unknown providers are assumed to need a password rather than
    nothing, so a missing registry entry can't silently hide a
    sign-in affordance that a user needs.
    """
    cls = REGISTRY.get(provider_id)
    return cls.auth_kind if cls is not None else AuthKind.PASSWORD


def make_provider(provider_id: str) -> MediaProvider:
    cls = REGISTRY.get(provider_id)
    if cls is None:
        raise KeyError(f"unknown provider: {provider_id}")
    return cls()


__all__ = [
    "AuthKind",
    "auth_kind",
    "MediaProvider",
    "ProviderError",
    "ProviderAuthError",
    "ProviderUnreachableError",
    "GrayjayProvider",
    "JellyfinProvider",
    "REGISTRY",
    "make_provider",
]
