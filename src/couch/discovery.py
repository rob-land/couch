"""mDNS discovery for self-hosted media servers.

Currently scoped to Jellyfin (``_jellyfin._tcp.local.``). The browser
is started/stopped on demand — typically while an Add Source dialog
is open — so no zeroconf threads run in the background otherwise.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from gi.repository import GLib

log = logging.getLogger(__name__)


@dataclass
class DiscoveredServer:
    name: str
    url: str          # e.g. "http://192.168.1.10:8096"


class JellyfinDiscovery:
    """Browses ``_jellyfin._tcp.local.`` and notifies on each find.

    The notify callback runs on the GLib main loop via ``GLib.idle_add``
    so the UI can append rows directly.
    """

    SERVICE = "_jellyfin._tcp.local."

    def __init__(self, on_found: Callable[[DiscoveredServer], None]) -> None:
        self._on_found = on_found
        self._zc = None
        self._browser = None
        self._seen: set[str] = set()

    def start(self) -> None:
        try:
            from zeroconf import ServiceBrowser, Zeroconf
        except ImportError as exc:
            log.exception("zeroconf unavailable")
            return
        try:
            self._zc = Zeroconf()
            self._browser = ServiceBrowser(
                self._zc, self.SERVICE, handlers=[self._on_state_change],
            )
        except Exception as exc:
            log.exception("zeroconf start failed")
            self.stop()

    def stop(self) -> None:
        try:
            if self._browser is not None:
                self._browser.cancel()
            if self._zc is not None:
                self._zc.close()
        except Exception as exc:
            log.exception("zeroconf stop failed")
        self._browser = None
        self._zc = None
        self._seen.clear()

    def _on_state_change(self, zeroconf, service_type, name, state_change):
        # `state_change` is a zeroconf.ServiceStateChange enum value.
        # We only react to Added; Removed/Updated aren't useful for our
        # one-shot picker UI.
        try:
            from zeroconf import ServiceStateChange
        except ImportError:
            return
        if state_change is not ServiceStateChange.Added:
            return
        info = zeroconf.get_service_info(service_type, name, timeout=1500)
        if info is None or not info.parsed_addresses():
            return
        host = info.parsed_addresses()[0]
        port = info.port or 8096
        scheme = "https" if port == 443 or port == 8920 else "http"
        url = f"{scheme}://{host}:{port}"
        if url in self._seen:
            return
        self._seen.add(url)
        display = info.name.replace(self.SERVICE, "").rstrip(".")
        if not display:
            display = host
        server = DiscoveredServer(name=display, url=url)
        GLib.idle_add(lambda: (self._on_found(server), False)[1])
