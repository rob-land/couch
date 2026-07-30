"""Profile data model and ProfileManager.

Profiles answer "who is watching." Each profile has its own watch
state, source credentials, and content boundaries. ``ProfileManager``
owns the active-profile state and emits ``profile-changed`` so UI
components can rebuild themselves.
"""

from __future__ import annotations

import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

# argon2 is provided by the argon2-cffi pip package. We import lazily so
# the module loads even if the dep isn't available yet (e.g. while the
# venv is still being populated during first-run).
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from gi.repository import GObject

from . import db
from .models import ContentRating

_hasher = PasswordHasher()


def hash_pin(pin: str) -> str:
    return _hasher.hash(pin)


def verify_pin(pin: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, pin)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


@dataclass(slots=True)
class Profile:
    id: str
    name: str
    avatar: str | None = None
    is_protected: bool = False
    pin_hash: str | None = None
    is_kid: bool = False
    max_content_rating: ContentRating | None = None
    blocked_titles: set[str] = field(default_factory=set)
    allowed_titles: set[str] = field(default_factory=set)
    allowed_sources: set[str] | None = None  # None == all sources allowed


class ProfileManager(GObject.GObject):
    __gtype_name__ = "CouchProfileManager"

    __gsignals__ = {
        "profile-changed":  (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "profiles-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self) -> None:
        super().__init__()
        self._profiles: dict[str, Profile] = {}
        self._active: Profile | None = None
        self._failed_attempts: dict[str, list[float]] = {}
        # Credentials captured before any profile exists (first-run
        # signs into a source, then creates the profile): attached to
        # the next profile created. In-memory only — the whole flow
        # happens inside one setup session.
        self._pending_credentials: dict[str, dict] = {}
        self.reload()

    # ------------------------------------------------------------------
    # state
    # ------------------------------------------------------------------

    def reload(self) -> None:
        rows = db.conn().execute(
            "SELECT * FROM profiles ORDER BY sort_order, created_at"
        ).fetchall()
        self._profiles = {row["id"]: self._row_to_profile(row) for row in rows}
        self.emit("profiles-changed")

    def _row_to_profile(self, row: Any) -> Profile:
        pid = row["id"]
        rating = row["max_content_rating"]
        blocked = {
            r["canonical_id"] for r in db.conn().execute(
                "SELECT canonical_id FROM profile_blocked_titles "
                "WHERE profile_id = ?", (pid,)
            ).fetchall()
        }
        allowed = {
            r["canonical_id"] for r in db.conn().execute(
                "SELECT canonical_id FROM profile_allowed_titles "
                "WHERE profile_id = ?", (pid,)
            ).fetchall()
        }
        sources_rows = db.conn().execute(
            "SELECT source_id FROM profile_allowed_sources WHERE profile_id = ?",
            (pid,),
        ).fetchall()
        allowed_sources: set[str] | None
        if sources_rows:
            allowed_sources = {r["source_id"] for r in sources_rows}
        else:
            allowed_sources = None
        return Profile(
            id=pid,
            name=row["name"],
            avatar=row["avatar"],
            is_protected=bool(row["is_protected"]),
            pin_hash=row["pin_hash"],
            is_kid=bool(row["is_kid"]),
            max_content_rating=ContentRating(rating) if rating else None,
            blocked_titles=blocked,
            allowed_titles=allowed,
            allowed_sources=allowed_sources,
        )

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def all_profiles(self) -> list[Profile]:
        return list(self._profiles.values())

    def get(self, profile_id: str) -> Profile | None:
        return self._profiles.get(profile_id)

    def has_any(self) -> bool:
        return bool(self._profiles)

    def stash_pending_credentials(self, source_id: str,
                                  credentials: dict) -> None:
        """Hold source credentials until a profile exists to own them
        (the first-run sign-in happens before profile creation)."""
        self._pending_credentials[source_id] = dict(credentials)

    def create_profile(
        self, name: str, *, is_kid: bool = False,
        is_protected: bool = False, pin: str | None = None,
        max_content_rating: ContentRating | None = None,
        avatar: str | None = None,
    ) -> tuple[Profile, str | None]:
        """Create a profile. Returns (profile, recovery_code_or_None).

        Recovery code is plaintext when a PIN was set; show it once
        and let the user save it.
        """
        pid = uuid.uuid4().hex[:12]
        pin_hash = hash_pin(pin) if (is_protected and pin) else None
        recovery_plain = None
        recovery_hash = None
        if pin_hash:
            recovery_plain = self.generate_recovery_code()
            recovery_hash = hash_pin(recovery_plain)
        with db.transaction() as c:
            c.execute(
                "INSERT INTO profiles (id, name, avatar, is_protected, "
                "pin_hash, recovery_hash, is_kid, max_content_rating, "
                "sort_order) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (pid, name, avatar,
                 int(bool(is_protected and pin_hash)), pin_hash,
                 recovery_hash,
                 int(is_kid),
                 max_content_rating.value if max_content_rating else None,
                 len(self._profiles)),
            )
        self.reload()
        # First-run: adopt any credentials captured before a profile
        # existed (kid profiles don't — an adult signed in during setup;
        # attach to the next adult profile instead).
        if self._pending_credentials and not is_kid:
            for source_id, creds in self._pending_credentials.items():
                self.set_credentials(pid, source_id, creds)
            self._pending_credentials.clear()
        return self._profiles[pid], recovery_plain

    def update_profile(self, profile_id: str, **fields: Any) -> None:
        if not fields:
            return
        cur = self._profiles.get(profile_id)
        if cur is None:
            raise KeyError(profile_id)
        cols: list[str] = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k == "max_content_rating" and v is not None:
                v = v.value if isinstance(v, ContentRating) else v
            if k in {"is_protected", "is_kid"}:
                v = int(bool(v))
            cols.append(f"{k} = ?")
            vals.append(v)
        vals.append(profile_id)
        with db.transaction() as c:
            c.execute(
                f"UPDATE profiles SET {', '.join(cols)} WHERE id = ?", vals,
            )
        self.reload()

    def set_pin(self, profile_id: str, pin: str | None) -> str | None:
        """Set or clear the PIN. When setting, also generate a recovery
        code, store its hash, and return the plaintext code so the
        caller can show it to the user once.

        Returns None when clearing the PIN.
        """
        if pin:
            recovery = self.generate_recovery_code()
            self.update_profile(
                profile_id,
                pin_hash=hash_pin(pin),
                recovery_hash=hash_pin(recovery),
                is_protected=True,
            )
            return recovery
        self.update_profile(
            profile_id, pin_hash=None, recovery_hash=None,
            is_protected=False,
        )
        return None

    def remove_profile(self, profile_id: str) -> None:
        with db.transaction() as c:
            c.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        if self._active is not None and self._active.id == profile_id:
            self._active = None
        self.reload()

    # ------------------------------------------------------------------
    # active profile
    # ------------------------------------------------------------------

    @property
    def active(self) -> Profile | None:
        return self._active

    def set_active(self, profile_id: str) -> Profile:
        prof = self._profiles.get(profile_id)
        if prof is None:
            raise KeyError(profile_id)
        self._active = prof
        db.set_setting("last_active_profile", profile_id)
        self.emit("profile-changed", prof)
        return prof

    def clear_active(self) -> None:
        self._active = None
        self.emit("profile-changed", None)

    # ------------------------------------------------------------------
    # PIN gating with cooldown
    # ------------------------------------------------------------------

    COOLDOWN_AFTER_FAILS = 3
    COOLDOWN_SECONDS = 60.0

    def cooldown_remaining(self, profile_id: str) -> float:
        attempts = self._failed_attempts.get(profile_id, [])
        if len(attempts) < self.COOLDOWN_AFTER_FAILS:
            return 0.0
        last = attempts[-1]
        elapsed = time.monotonic() - last
        if elapsed >= self.COOLDOWN_SECONDS:
            return 0.0
        return self.COOLDOWN_SECONDS - elapsed

    def try_pin(self, profile_id: str, pin: str) -> bool:
        cooldown = self.cooldown_remaining(profile_id)
        if cooldown > 0:
            return False
        prof = self._profiles.get(profile_id)
        if prof is None or prof.pin_hash is None:
            return False
        if verify_pin(pin, prof.pin_hash):
            self._failed_attempts.pop(profile_id, None)
            return True
        attempts = self._failed_attempts.setdefault(profile_id, [])
        attempts.append(time.monotonic())
        if len(attempts) > self.COOLDOWN_AFTER_FAILS:
            self._failed_attempts[profile_id] = attempts[-self.COOLDOWN_AFTER_FAILS:]
        return False

    def needs_pin_to_enter(self, profile_id: str) -> bool:
        """True iff entering ``profile_id`` from no-active or kid profile
        requires a PIN."""
        prof = self._profiles.get(profile_id)
        if prof is None:
            return False
        if not prof.is_protected or prof.pin_hash is None:
            return False
        if self._active is None:
            return True
        # Adult -> Adult: allowed without PIN by default.
        if not self._active.is_kid and not prof.is_kid:
            return False
        # Kid -> Adult: PIN required.
        return True

    # ------------------------------------------------------------------
    # credentials
    # ------------------------------------------------------------------

    def credentials_for(self, profile_id: str,
                        source_id: str) -> dict[str, Any] | None:
        row = db.conn().execute(
            "SELECT credentials_json FROM source_credentials "
            "WHERE profile_id = ? AND source_id = ?",
            (profile_id, source_id),
        ).fetchone()
        if not row:
            return None
        return db.from_json(row["credentials_json"]) or None

    def set_credentials(self, profile_id: str, source_id: str,
                        credentials: dict[str, Any]) -> None:
        with db.transaction() as c:
            c.execute(
                "INSERT OR REPLACE INTO source_credentials "
                "(profile_id, source_id, credentials_json) VALUES (?, ?, ?)",
                (profile_id, source_id, db.to_json(credentials)),
            )

    def clear_credentials(self, profile_id: str, source_id: str) -> None:
        with db.transaction() as c:
            c.execute(
                "DELETE FROM source_credentials WHERE profile_id = ? "
                "AND source_id = ?",
                (profile_id, source_id),
            )

    # ------------------------------------------------------------------
    # recovery code (shown once at protect-time)
    # ------------------------------------------------------------------

    def generate_recovery_code(self) -> str:
        return "-".join(secrets.token_hex(2).upper() for _ in range(4))

    def try_recovery_code(self, profile_id: str, code: str) -> bool:
        """Verify the recovery code matches the stored hash.

        Doesn't burn an attempt against the cooldown counter — the
        recovery code is the cooldown bypass.
        """
        row = db.conn().execute(
            "SELECT recovery_hash FROM profiles WHERE id = ?",
            (profile_id,),
        ).fetchone()
        if row is None or not row["recovery_hash"]:
            return False
        return verify_pin(code.strip().upper(), row["recovery_hash"])
