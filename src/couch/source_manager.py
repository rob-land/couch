"""Owns the configured source instances and their credentials.

Source rows live in SQLite. ``SourceManager`` lazily instantiates a
``MediaProvider`` for each one and feeds it per-profile credentials on
each call.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from gi.repository import GObject

from . import db
from .models import SourceConfig
from .providers import REGISTRY, MediaProvider, make_provider


class SourceManager(GObject.GObject):
    __gtype_name__ = "CouchSourceManager"

    __gsignals__ = {
        "sources-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self) -> None:
        super().__init__()
        self._instances: dict[str, MediaProvider] = {}
        self._configs: dict[str, SourceConfig] = {}
        self.reload()

    def reload(self) -> None:
        """Re-read source rows from the DB."""
        rows = db.conn().execute(
            "SELECT id, provider, display_name, config_json, enabled "
            "FROM sources ORDER BY sort_order, display_name"
        ).fetchall()
        seen: set[str] = set()
        new_configs: dict[str, SourceConfig] = {}
        for row in rows:
            cfg = SourceConfig(
                id=row["id"],
                provider=row["provider"],
                display_name=row["display_name"],
                config=db.from_json(row["config_json"]),
                enabled=bool(row["enabled"]),
            )
            new_configs[cfg.id] = cfg
            seen.add(cfg.id)
        # Drop providers whose source rows disappeared.
        for sid in list(self._instances):
            if sid not in seen:
                self._instances.pop(sid, None)
        # Re-apply config to existing instances.
        for sid, cfg in new_configs.items():
            if sid in self._instances:
                self._instances[sid].configure(cfg)
        self._configs = new_configs
        self.emit("sources-changed")

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def add_source(
        self, provider: str, display_name: str,
        config: dict[str, Any] | None = None,
    ) -> SourceConfig:
        if provider not in REGISTRY:
            raise KeyError(f"unknown provider: {provider}")
        sid = f"{provider}-{uuid.uuid4().hex[:8]}"
        with db.transaction() as c:
            c.execute(
                "INSERT INTO sources (id, provider, display_name, "
                "config_json, enabled) VALUES (?, ?, ?, ?, 1)",
                (sid, provider, display_name, db.to_json(config or {})),
            )
        self.reload()
        return self._configs[sid]

    def update_source(
        self, source_id: str,
        display_name: str | None = None,
        config: dict[str, Any] | None = None,
        enabled: bool | None = None,
    ) -> None:
        cur = self._configs.get(source_id)
        if cur is None:
            raise KeyError(source_id)
        new_name = display_name if display_name is not None else cur.display_name
        new_config = config if config is not None else cur.config
        new_enabled = enabled if enabled is not None else cur.enabled
        with db.transaction() as c:
            c.execute(
                "UPDATE sources SET display_name=?, config_json=?, enabled=? "
                "WHERE id=?",
                (new_name, db.to_json(new_config), int(new_enabled), source_id),
            )
        self.reload()

    def remove_source(self, source_id: str) -> None:
        with db.transaction() as c:
            c.execute("DELETE FROM sources WHERE id=?", (source_id,))
        self.reload()

    def move_source(self, source_id: str, direction: int) -> None:
        """Swap sort_order with the neighbor in ``direction`` (-1/+1)."""
        ids = list(self._configs.keys())
        try:
            idx = ids.index(source_id)
        except ValueError:
            return
        new_idx = idx + direction
        if new_idx < 0 or new_idx >= len(ids):
            return
        with db.transaction() as c:
            for i, sid in enumerate(ids):
                if sid == source_id:
                    target_order = new_idx
                elif sid == ids[new_idx]:
                    target_order = idx
                else:
                    target_order = i
                c.execute(
                    "UPDATE sources SET sort_order=? WHERE id=?",
                    (target_order, sid),
                )
        self.reload()

    # ------------------------------------------------------------------
    # access
    # ------------------------------------------------------------------

    def configs(self) -> list[SourceConfig]:
        return list(self._configs.values())

    def enabled_configs(self) -> list[SourceConfig]:
        return [c for c in self._configs.values() if c.enabled]

    def config(self, source_id: str) -> SourceConfig | None:
        return self._configs.get(source_id)

    def provider(self, source_id: str) -> MediaProvider:
        cfg = self._configs.get(source_id)
        if cfg is None:
            raise KeyError(source_id)
        inst = self._instances.get(source_id)
        if inst is None:
            inst = make_provider(cfg.provider)
            inst.configure(cfg)
            self._instances[source_id] = inst
        return inst

    def providers_for(self, source_ids: Iterable[str] | None = None,
                      ) -> list[tuple[SourceConfig, MediaProvider]]:
        if source_ids is None:
            ids = [c.id for c in self.enabled_configs()]
        else:
            ids = [s for s in source_ids if s in self._configs
                   and self._configs[s].enabled]
        return [(self._configs[i], self.provider(i)) for i in ids]
