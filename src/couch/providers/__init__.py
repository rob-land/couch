"""Built-in media providers.

Each provider implements ``MediaProvider`` from ``base``. Register a
new provider by adding it to ``REGISTRY`` so the source-management UI
can offer it in the "Add Source" gallery.
"""

from __future__ import annotations

from .base import (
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


def make_provider(provider_id: str) -> MediaProvider:
    cls = REGISTRY.get(provider_id)
    if cls is None:
        raise KeyError(f"unknown provider: {provider_id}")
    return cls()


__all__ = [
    "MediaProvider",
    "ProviderError",
    "ProviderAuthError",
    "ProviderUnreachableError",
    "GrayjayProvider",
    "JellyfinProvider",
    "REGISTRY",
    "make_provider",
]
