"""AutoplayMixin — end-of-file → next episode handoff.

Mixed into PlaybackPage. When an episode finishes, ask the provider
for the next one; if it returns a candidate, render a 10-second
"Up next" overlay with Play-now / Cancel before emitting `play-next`.
"""

import logging

from gi.repository import Adw, GLib, Gtk

from ... import async_loop, db
from ...models import ContentType, MediaItem

log = logging.getLogger(__name__)


class AutoplayMixin:
    def _handle_eof(self) -> bool:
        # Reached from both the credits "Up Next" button and mpv's
        # end-of-file, so the same episode can ask twice.
        if self._closed or self._eof_handled:
            return False
        self._eof_handled = True
        if self._sleep_at_end:
            self._exit()
            return False
        # If this is an episode and the provider can find a next one,
        # offer auto-play with a cancellable countdown. Otherwise exit.
        if self._item.content_type is not ContentType.EPISODE:
            self._exit()
            return False
        # Respect the user's preference: when auto-play next is off,
        # exit to the previous screen rather than popping the overlay.
        if (db.get_setting("playback.autoplay_next") or "1") == "0":
            self._exit()
            return False
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            self._exit()
            return False
        provider = self._sources.provider(self._item.provider_id)
        creds = self._profiles.credentials_for(self._profile.id, cfg.id)

        async def _go():
            return await provider.get_next_episode(self._item, creds)

        async_loop.run_async(
            _go(),
            on_result=self._on_next_episode_ready,
            on_error=lambda *_: self._exit(),
        )
        return False

    def _on_next_episode_ready(self, next_item) -> None:
        if self._closed:
            return  # user backed out while we were looking it up
        if next_item is None or not self._profile.allows_episode(
                next_item, self._item):
            self._exit()
            return
        self._show_autoplay_overlay(next_item)

    def _show_autoplay_overlay(self, next_item: MediaItem) -> None:
        # From the credits button the file is still playing; don't let
        # its audio run on underneath the countdown.
        if self._mpv is not None:
            try:
                self._mpv.pause = True
            except Exception:
                log.exception("pause for autoplay overlay failed")

        for popover in self._popovers:
            popover.popdown()

        # Build the overlay lazily; small enough to construct each
        # time and keeps state cleaner than a hidden persistent widget.
        overlay = Adw.StatusPage(
            icon_name="media-playback-start-symbolic",
        )
        title_bits = []
        s = next_item.season_index
        e = next_item.episode_index
        if s is not None and e is not None:
            title_bits.append(f"S{s:02d}E{e:02d}")
        if next_item.title:
            title_bits.append(next_item.title)
        overlay.set_title("Up next: " + (" · ".join(title_bits) or "next episode"))
        overlay.set_description(f"Playing in {self.AUTOPLAY_COUNTDOWN_S}s")
        overlay.add_css_class("couch-autoplay-overlay")
        overlay.set_vexpand(True)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        actions.set_halign(Gtk.Align.CENTER)

        play_now = Gtk.Button(label="Play now")
        play_now.add_css_class("suggested-action")
        play_now.add_css_class("pill")
        play_now.connect("clicked",
                         lambda *_: self._fire_autoplay(next_item))
        actions.append(play_now)

        cancel = Gtk.Button(label="Cancel")
        cancel.add_css_class("pill")
        cancel.connect("clicked", lambda *_: self._cancel_autoplay())
        actions.append(cancel)
        overlay.set_child(actions)

        # Replace the video holder content with the overlay.
        child = self._video_holder.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._video_holder.remove(child)
            child = nxt
        self._video_holder.append(overlay)
        self._loading.set_visible(False)
        self._osd.set_visible(False)

        self._autoplay_overlay = overlay
        self._autoplay_remaining = self.AUTOPLAY_COUNTDOWN_S
        self._autoplay_target = next_item
        self._autoplay_timer = GLib.timeout_add_seconds(
            1, self._autoplay_tick,
        )
        cancel.grab_focus()

    def _autoplay_tick(self) -> bool:
        self._autoplay_remaining -= 1
        if self._autoplay_remaining <= 0:
            self._autoplay_timer = 0
            self._fire_autoplay(self._autoplay_target)
            return False
        self._autoplay_overlay.set_description(
            f"Playing in {self._autoplay_remaining}s",
        )
        return True

    def _cancel_autoplay(self) -> None:
        self._exit()

    def _fire_autoplay(self, next_item: MediaItem) -> None:
        if self._closed:
            return
        # Tear down current mpv before navigating; the new playback
        # page will spin up a fresh instance.
        self.shutdown()
        self.emit("play-next", next_item)
