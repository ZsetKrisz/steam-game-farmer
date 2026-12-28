# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""GTK4 desktop frontend for Steam Game Farmer.

All Steam/gevent work runs on one dedicated worker thread. The GUI thread
only builds widgets and talks to the worker through a queue + GLib callbacks,
because gevent hubs are bound to the thread that created them.
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import requests

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("Gsk", "4.0")
    gi.require_version("Graphene", "1.0")
    from gi.repository import Gdk, Gio, GLib, GObject, Graphene, Gsk, Gtk, Pango
except (ImportError, ValueError) as exc:  # pragma: no cover - depends on system
    raise ImportError(
        "The GUI requires GTK4 and PyGObject. Install them with your package "
        "manager (for example 'sudo pacman -S gtk4 python-gobject' on Arch, "
        "'sudo apt install python3-gi gir1.2-gtk-4.0' on Debian/Ubuntu) and run "
        "from an environment that can see the system packages."
    ) from exc

from . import __app_name__, __version__
from .badges import CommunityBadgeSource
from .blacklist import blacklist_file, load_blacklist, save_blacklist
from .border_animation import BorderAnimator
from .capsules import capsule_state, capsule_url, games_with_card_drops
from .config import Config, config_dir, load_config
from .console import Console, format_clock, format_duration
from .cookies import build_cookie_header
from .engine import IdleEngine, SessionStats
from .errors import ConfigError, CookieError
from .i18n import (
    DOMAIN,
    LOCALE_DIR,
    _,
    available_languages,
    current_language,
    download_translation,
    fetch_translation_index,
    install_translation,
    language_name,
    locale_file,
    save_language,
    setup,
    translator_credit,
    user_translation_file,
    user_translations_dir,
)
from .logging_setup import log_file_path, setup_logging
from .manual import load_manual, manual_blocks
from .models import Badge
from .profile import Profile, fetch_owned_games, fetch_profile
from .state import (
    append_history,
    history_file,
    load_history,
    load_json,
    save_json,
    state_file,
)
from .steam_client import LOGIN_TOKEN_FILE, SteamBackend
from .tray import TrayIcon
from .updater import (
    check_for_update,
    cleanup_appimage_backup,
    download_update,
    install_appimage,
    install_hint,
    install_type,
    launch_windows_helper,
    restart_appimage,
    self_install_supported,
    update_due,
    write_windows_update_script,
)

MODES = ("multi", "single", "fast")
FARMER_MAX_GAMES = 10
ICON_PATH = str(
    Path(__file__).resolve().parent
    / "data" / "icons" / "hicolor" / "512x512" / "apps" / "steam-game-farmer.png"
)
TECH_ICON_DIR = Path(__file__).resolve().parent / "data" / "icons" / "tech"

log = logging.getLogger(__name__)

_TRAY = None  # one tray icon per process

APP_CSS = b"""
.capsule-card {
    border: 2px solid #e5a50a;
    border-radius: 8px;
    padding: 6px;
}
.capsule-card.boosted {
    border-color: #1c71d8;
}
.capsule-card.farming {
    border-color: #2ec27e;
}
.capsule-card.blacklisted {
    border-color: #e01b24;
}
.blacklist-overlay {
    background-color: rgba(0, 0, 0, 0.72);
    color: #ffffff;
    border-radius: 8px;
}
.activity-dot {
    min-width: 10px;
    min-height: 10px;
    border-radius: 6px;
    background-color: #2ec27e;
}
.activity-dot.reading {
    background-color: #e5a50a;
}
.activity-dot.stopped {
    background-color: #e01b24;
}
.activity-dot.idle {
    background-color: #1c71d8;
}
.avatar-frame.activity-idling {
    border-color: #2ec27e;
}
.avatar-frame.activity-reading {
    border-color: #e5a50a;
}
.avatar-frame.activity-stopped {
    border-color: #e01b24;
}
.avatar-frame.activity-idle {
    border-color: #1c71d8;
}
.spaced-switcher button {
    margin-left: 4px;
    margin-right: 4px;
}
.capsule-cover-missing {
    background-color: rgba(128, 128, 128, 0.18);
    border-radius: 4px;
}
.avatar-frame {
    border: 3px solid #1c71d8;
    border-radius: 12px;
    margin: 3px;
}
"""


# Smooth breathing pulse: cosine-eased opacity ramp, one class per step.
BLINK_STEPS = 30
BLINK_INTERVAL_MS = 60
BLINK_LEVELS = tuple(
    round(
        1 - 0.7 * (0.5 - 0.5 * math.cos(2 * math.pi * index / BLINK_STEPS)), 3
    )
    for index in range(BLINK_STEPS)
)
APP_CSS += "".join(
    f".blink-level-{index} {{ opacity: {value}; }}\n"
    for index, value in enumerate(BLINK_LEVELS)
    if index
).encode()


def enable_visible_scrollbars() -> None:
    """Always show scrollbars so scrollable areas are discoverable."""
    settings = Gtk.Settings.get_default()
    if settings is not None and settings.find_property("gtk-overlay-scrolling"):
        settings.set_property("gtk-overlay-scrolling", False)


def install_css() -> None:
    enable_visible_scrollbars()
    provider = Gtk.CssProvider()
    provider.load_from_data(APP_CSS)
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def icon_theme_search_path() -> str:
    return str(Path(__file__).resolve().parent / "data" / "icons")


def install_icons() -> None:
    """Make the bundled application icon available to the icon theme."""
    display = Gdk.Display.get_default()
    if display is None:
        return
    theme = Gtk.IconTheme.get_for_display(display)
    theme.add_search_path(icon_theme_search_path())


def drops_text(badge: Badge) -> str:
    if badge.drops_remaining == 0:
        return _("done")
    if badge.drops_remaining < 0:
        return _("? drops")
    if badge.drops_remaining == 1:
        return _("1 drop")
    return _("{count} drops").format(count=badge.drops_remaining)


@dataclass
class _CapsuleCard:
    badge: Badge
    frame: Gtk.Box
    drops_label: Gtk.Label
    cover_box: Gtk.Box


class GameEntry(GObject.Object):
    """A row in the virtualized game boost list."""

    __gtype_name__ = "SGFGameEntry"

    def __init__(self, app_id: int, name: str, drops: int = -1) -> None:
        super().__init__()
        self.app_id = app_id
        self.name = name
        self.drops = drops
        self.selected = False


class _TextureImage(Gtk.Widget):
    """Fixed-size widget that renders a GdkTexture, optionally rounded."""

    def __init__(self, texture, width: int, height: int, radius: int = 0) -> None:
        super().__init__()
        self._texture = texture
        self._radius = radius
        self.set_size_request(width, height)
        # Never stretch: draw at the requested size, centred in the allocation.
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)

    def do_snapshot(self, snapshot) -> None:
        bounds = Graphene.Rect()
        bounds.init(0, 0, self.get_width(), self.get_height())
        if self._radius:
            rounded = Gsk.RoundedRect()
            rounded.init_from_rect(bounds, self._radius)
            snapshot.push_rounded_clip(rounded)
            snapshot.append_texture(self._texture, bounds)
            snapshot.pop()
        else:
            snapshot.append_texture(self._texture, bounds)


class ImageLoader:
    """Downloads images in the background and caches decoded textures."""

    def __init__(self, on_ready: Callable[[str, object | None], None]) -> None:
        self._on_ready = on_ready
        self._executor = ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="image"
        )
        self._cache: dict[str, object | None] = {}
        self._pending: set[str] = set()

    def request(self, url: str) -> None:
        if not url:
            return
        if url in self._cache:
            self._on_ready(url, self._cache[url])
            return
        if url in self._pending:
            return
        self._pending.add(url)
        self._executor.submit(self._download, url)

    def _download(self, url: str) -> None:
        texture = None
        try:
            response = requests.get(
                url,
                timeout=20,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) steam-game-farmer"},
            )
            if response.status_code == 200 and response.content:
                texture = Gdk.Texture.new_from_bytes(
                    GLib.Bytes.new(response.content)
                )
        except (requests.RequestException, GLib.Error):
            texture = None
        self._cache[url] = texture
        self._pending.discard(url)
        GLib.idle_add(self._on_ready, url, texture)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


class GuiConsole(Console):
    """Console whose output is forwarded to the GTK log view."""

    def __init__(self, appender: Callable[[str], None]) -> None:
        super().__init__(color=False)
        self._appender = appender

    def line(self, text: str = "") -> None:
        GLib.idle_add(self._appender, text)


class SteamWorker:
    """Runs every Steam call on a single, long-lived thread."""

    def __init__(self, console: GuiConsole) -> None:
        self.console = console
        self.backend: SteamBackend | None = None
        self._queue: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def submit(self, job: Callable[[], None]) -> None:
        self._queue.put(job)

    def _run(self) -> None:
        while True:
            if self.backend is not None:
                # Keep the Steam connection's message loop alive between jobs.
                self.backend.pump(0.5)
            else:
                time.sleep(0.5)
            while True:
                try:
                    job = self._queue.get_nowait()
                except queue.Empty:
                    break
                if job is None:
                    return
                try:
                    job()
                except Exception as exc:
                    log.exception("Steam worker job failed")
                    self.console.line(_("error: {message}").format(message=exc))


class IdleMasterWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application, config: Config) -> None:
        super().__init__(application=application, title="Steam Game Farmer")
        self._state = load_json(state_file())
        self.set_default_size(
            int(self._state.get("width") or 980), int(self._state.get("height") or 720)
        )
        self.set_icon_name("steam-game-farmer")
        self._tray = None
        # Only restore when the state file has an entry - on the first run
        # the games must keep their default (checked) state.
        self._restore_list: set[int] | None = (
            set(self._state["list_checked"]) if "list_checked" in self._state else None
        )
        self._restore_farmer: set[int] | None = (
            set(self._state["farmer_checked"])
            if "farmer_checked" in self._state
            else None
        )
        self._close_to_tray = bool(self._state.get("close_to_tray", True))
        self._last_username = str(
            self._state.get("username") or config.username or ""
        )
        self._save_login = bool(self._state.get("save_login", True))
        self._auto_start = bool(self._state.get("auto_start", False))
        self._notifications = bool(self._state.get("notifications", False))
        self._online_mode = bool(self._state.get("online_mode", False))
        self._update_interval = str(self._state.get("update_interval", "daily"))
        self._last_update_check = float(self._state.get("last_update_check") or 0)
        self._update_check_running = False
        self._boost_cards: list[tuple[int, Gtk.Box]] = []
        self._boost_signature: tuple[int, ...] | None = None
        self._boost_source = 0
        self._active_badges: list[Badge] = []
        self._border_animator = BorderAnimator()

        self._config = config
        self._source: CommunityBadgeSource | None = None
        self._badges: list[Badge] = []
        self._rows: list[tuple[Badge, Gtk.CheckButton]] = []
        self._busy = False
        self._running = False
        self._stop_event = threading.Event()
        self._check_now_event = threading.Event()

        self._guard_event = threading.Event()
        self._guard_code: str | None = None
        self._guard_cancelled = False
        self._worker: SteamWorker | None = None
        self._capsule_cards: list[_CapsuleCard] = []
        self._cover_boxes: dict[str, list[Gtk.Box]] = {}
        self.log_buffer = Gtk.TextBuffer()
        self._avatar_url: str | None = None
        self._single_target: int | None = None
        self._now_url: str | None = None
        self._profile: Profile | None = None
        self._farmer_entries: dict[int, GameEntry] = {}
        self._farmer_check_handlers: dict = {}
        self._farmer_check_entries: dict = {}
        self._farmer_games: dict[int, str] = {}
        self._owned_games: dict[int, str] = {}
        self._activity_kind: str | None = None
        self._activity_base: str | None = "idle"
        self._blink_source = 0
        self._blink_step = 0
        self._farmer_search_text = ""
        self._farmer_active = False
        self._blacklist: set[int] = load_blacklist(blacklist_file())
        self._blacklist |= set(config.blacklist)

        enable_visible_scrollbars()
        self._build_ui()
        self._console = GuiConsole(self._append_log)
        self._worker = SteamWorker(self._console)
        self._image_loader = ImageLoader(self._on_image_ready)
        GLib.timeout_add_seconds(1, self._sync_capsules)
        saved_mode = self._state.get("mode")
        if saved_mode in MODES:
            self.mode_dropdown.set_selected(MODES.index(saved_mode))
        self._update_buttons()
        self._set_activity("idle")
        if install_type() == "appimage" and os.environ.get("APPIMAGE"):
            cleanup_appimage_backup(Path(os.environ["APPIMAGE"]))
        self.connect("close-request", self._on_close_request)
        GLib.idle_add(self._try_saved_login)
        GLib.idle_add(self._maybe_check_updates)
        self._append_log(
            _("Steam Game Farmer {version} ready.").format(version=__version__)
        )
        self._append_log(
            _("Log file: {path}").format(path=log_file_path())
        )

    # -- UI construction ----------------------------------------------

    def _build_ui(self) -> None:
        header = Gtk.HeaderBar()
        self.set_titlebar(header)

        self.start_button = Gtk.Button(label=_("Start farming"))
        self.start_button.add_css_class("suggested-action")
        self.start_button.connect("clicked", self._on_start_clicked)
        self.start_button.set_sensitive(False)
        header.pack_start(self.start_button)

        self.stop_button = Gtk.Button(label=_("Stop"))
        self.stop_button.connect("clicked", self._on_stop_clicked)
        self.stop_button.set_sensitive(False)
        header.pack_start(self.stop_button)

        self.reload_button = Gtk.Button(label=_("Reload games"))
        self.reload_button.connect("clicked", self._on_reload_clicked)
        self.reload_button.set_sensitive(False)
        header.pack_start(self.reload_button)

        mode_label = Gtk.Label(label=_("Mode"))
        self.mode_dropdown = Gtk.DropDown.new_from_strings(list(MODES))
        if self._config.mode in MODES:
            self.mode_dropdown.set_selected(MODES.index(self._config.mode))
        header.pack_end(self.mode_dropdown)
        header.pack_end(mode_label)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_margin_top(8)
        root.set_margin_bottom(8)
        root.set_margin_start(8)
        root.set_margin_end(8)
        self.set_child(root)

        root.append(self._build_account_frame())
        root.append(self._build_games_frame())
        root.append(self._build_log_frame())

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.activity_dot = Gtk.Box()
        self.activity_dot.add_css_class("activity-dot")
        self.activity_dot.set_valign(Gtk.Align.CENTER)
        self.activity_dot.set_visible(False)
        status_row.append(self.activity_dot)
        self.status_label = Gtk.Label(label=_("Ready."), xalign=0, hexpand=True)
        self.status_label.add_css_class("dim-label")
        self.check_now_button = Gtk.Button(label=_("Check now"))
        self.check_now_button.add_css_class("flat")
        self.check_now_button.connect("clicked", self._on_check_now_clicked)
        self.countdown_label = Gtk.Label(label="", xalign=1)
        self.countdown_label.add_css_class("dim-label")
        self.countdown_label.set_width_chars(24)
        status_row.append(self.status_label)
        status_row.append(self.check_now_button)
        status_row.append(self.countdown_label)
        root.append(status_row)

        self._update_buttons()

    def _build_account_frame(self) -> Gtk.Widget:
        frame = Gtk.Frame()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.set_margin_top(8)
        outer.set_margin_bottom(8)
        outer.set_margin_start(8)
        outer.set_margin_end(8)
        frame.set_child(outer)

        self.login_stack = Gtk.Stack()
        self.login_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.login_stack.set_vhomogeneous(False)
        self.login_switcher = Gtk.StackSwitcher(stack=self.login_stack)
        frame.set_label_widget(self.login_switcher)

        # -- password page -------------------------------------------
        password_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        grid = Gtk.Grid(column_spacing=8, row_spacing=6)

        self.username_entry = Gtk.Entry(placeholder_text=_("Steam username"))
        self.username_entry.set_text(self._config.username)
        self.username_entry.set_hexpand(True)

        self.password_entry = Gtk.Entry(placeholder_text=_("Steam password"))
        self.password_entry.set_visibility(False)
        self.password_entry.set_hexpand(True)
        self.password_entry.connect(
            "activate", lambda _entry: self._on_login_clicked(None)
        )

        self.login_button = Gtk.Button(label=_("Log in"))
        self.login_button.connect("clicked", self._on_login_clicked)

        grid.attach(Gtk.Label(label=_("Username"), xalign=0), 0, 0, 1, 1)
        grid.attach(self.username_entry, 1, 0, 1, 1)
        grid.attach(self.login_button, 2, 0, 1, 2)
        grid.attach(Gtk.Label(label=_("Password"), xalign=0), 0, 1, 1, 1)
        grid.attach(self.password_entry, 1, 1, 1, 1)
        password_page.append(grid)

        self.guard_label = Gtk.Label(label=_("Steam Guard code"), xalign=0)
        self.guard_entry = Gtk.Entry(
            placeholder_text=_("Code from email or mobile app")
        )
        self.guard_entry.set_hexpand(True)
        self.guard_entry.connect("activate", self._on_guard_submit)
        guard_submit = Gtk.Button(label=_("Submit"))
        guard_submit.connect("clicked", self._on_guard_submit)
        guard_cancel = Gtk.Button(label=_("Cancel"))
        guard_cancel.connect("clicked", self._on_guard_cancel)

        self.guard_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.guard_row.append(self.guard_label)
        self.guard_row.append(self.guard_entry)
        self.guard_row.append(guard_submit)
        self.guard_row.append(guard_cancel)
        self.guard_row.set_visible(False)
        password_page.append(self.guard_row)

        # -- cookies page --------------------------------------------
        cookie_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        cookie_grid = Gtk.Grid(column_spacing=8, row_spacing=6)

        self.steam_login_entry = Gtk.Entry(
            placeholder_text=_("steamLoginSecure value"),
            visibility=False,
            hexpand=True,
        )
        self.steam_login_entry.connect(
            "activate", lambda _entry: self._on_cookie_login_clicked(None)
        )
        self.sessionid_entry = Gtk.Entry(
            placeholder_text=_("sessionid value"),
            visibility=False,
            hexpand=True,
        )
        self.sessionid_entry.connect(
            "activate", lambda _entry: self._on_cookie_login_clicked(None)
        )
        self.cookie_login_button = Gtk.Button(label=_("Log in with cookies"))
        self.cookie_login_button.connect("clicked", self._on_cookie_login_clicked)

        cookie_grid.attach(Gtk.Label(label="steamLoginSecure", xalign=0), 0, 0, 1, 1)
        cookie_grid.attach(self.steam_login_entry, 1, 0, 1, 1)
        cookie_grid.attach(Gtk.Label(label="sessionid", xalign=0), 0, 1, 1, 1)
        cookie_grid.attach(self.sessionid_entry, 1, 1, 1, 1)

        hint = Gtk.Label(
            label=_(
                "In your browser: DevTools -> Application -> Cookies -> "
                "steamcommunity.com. Copy both steamLoginSecure and "
                "sessionid. Cookies are login credentials - treat them like "
                "a password."
            ),
            xalign=0,
            wrap=True,
            hexpand=True,
        )
        hint.add_css_class("dim-label")

        hint_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hint_row.append(hint)
        hint_row.append(self.cookie_login_button)
        cookie_page.append(cookie_grid)
        cookie_page.append(hint_row)

        self.login_stack.add_titled(password_page, "password", _("Password"))
        self.login_stack.add_titled(cookie_page, "cookies", _("Browser cookies"))
        outer.append(self.login_stack)

        # Status, show-toggles and settings share one row below the form.
        self.show_password_check = Gtk.CheckButton(label=_("Show password"))
        self.show_password_check.connect(
            "toggled",
            lambda button: self.password_entry.set_visibility(
                button.get_active()
            ),
        )
        self.show_cookies_check = Gtk.CheckButton(
            label=_("Show browser cookies")
        )
        self.show_cookies_check.connect(
            "toggled",
            lambda button: (
                self.steam_login_entry.set_visibility(button.get_active()),
                self.sessionid_entry.set_visibility(button.get_active()),
            ),
        )

        self.login_status_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8
        )
        self.account_status = Gtk.Label(label=_("Not logged in"), xalign=0)
        self.account_status.add_css_class("dim-label")
        self.account_status.set_hexpand(True)
        self.login_cog = self._build_cog_button()
        self.login_status_row.append(self.account_status)
        self.login_status_row.append(self.show_password_check)
        self.login_status_row.append(self.show_cookies_check)
        self.login_status_row.append(self.login_cog)
        outer.append(self.login_status_row)

        self.login_stack.connect(
            "notify::visible-child-name", self._update_login_toggles
        )
        self._update_login_toggles(self.login_stack, None)

        self.profile_box = self._build_profile_box()
        self.profile_box.set_visible(False)
        outer.append(self.profile_box)
        return frame

    def _update_login_toggles(self, stack, _param) -> None:
        on_cookies = stack.get_visible_child_name() == "cookies"
        self.show_password_check.set_visible(not on_cookies)
        self.show_cookies_check.set_visible(on_cookies)

    def _build_profile_box(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_valign(Gtk.Align.CENTER)

        avatar_overlay = Gtk.Overlay()
        avatar_overlay.set_size_request(72, 72)
        avatar_overlay.set_valign(Gtk.Align.CENTER)
        avatar_overlay.set_halign(Gtk.Align.CENTER)
        self.avatar_box = Gtk.CenterBox()
        self.avatar_box.set_size_request(72, 72)
        avatar_overlay.set_child(self.avatar_box)
        # The border is a separate layer so blinking never dims the avatar.
        self.avatar_frame = Gtk.Box()
        self.avatar_frame.add_css_class("avatar-frame")
        self.avatar_frame.set_can_target(False)
        avatar_overlay.add_overlay(self.avatar_frame)
        self._set_avatar(None)
        box.append(avatar_overlay)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.profile_alias = Gtk.Label(xalign=0)
        self.profile_alias.set_ellipsize(Pango.EllipsizeMode.END)
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
        attributes.insert(Pango.attr_scale_new(1.3))
        self.profile_alias.set_attributes(attributes)

        stats = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.profile_drops = Gtk.Label(xalign=0)
        self.profile_games = Gtk.Label(xalign=0)
        for label in (self.profile_drops, self.profile_games):
            label.add_css_class("dim-label")
            stats.append(label)

        info.append(self.profile_alias)
        info.append(stats)
        box.append(info)

        self.now_box = self._build_now_playing()
        self.now_box.set_visible(False)
        box.append(self.now_box)

        # Keep the logout/options block pinned to the right even when the
        # now-playing widget is hidden.
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        box.append(spacer)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.profile_side = side
        self.logout_button = Gtk.Button(label=_("Log out"))
        self.logout_button.connect("clicked", self._on_logout_clicked)
        side.append(self.logout_button)
        side.append(self._build_cog_button())
        box.append(side)
        return box

    def _build_now_playing(self) -> Gtk.Widget:
        wrapper = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        wrapper.set_halign(Gtk.Align.START)
        wrapper.set_valign(Gtk.Align.CENTER)

        self.now_frame = Gtk.Box()
        self.now_frame.add_css_class("capsule-card")
        self.now_frame.add_css_class("farming")
        self.now_cover = Gtk.Box()
        self.now_cover.set_size_request(92, 43)
        self.now_cover.set_valign(Gtk.Align.CENTER)
        self.now_frame.append(self.now_cover)
        wrapper.append(self.now_frame)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info.set_valign(Gtk.Align.CENTER)
        self.now_name = Gtk.Label(xalign=0)
        self.now_name.set_ellipsize(Pango.EllipsizeMode.END)
        self.now_appid = Gtk.Label(xalign=0)
        self.now_appid.add_css_class("dim-label")
        info.append(self.now_name)
        info.append(self.now_appid)
        wrapper.append(info)
        return wrapper

    def _update_now_playing(self, current: list[int]) -> None:
        if not current:
            self.now_box.set_visible(False)
            return

        app_id = current[0]
        badge = next((item for item in self._badges if item.app_id == app_id), None)
        name = (
            badge.display_name
            if badge is not None
            else _("App {app_id}").format(app_id=app_id)
        )
        self.now_name.set_text(name)
        self.now_name.set_tooltip_text(name)
        self.now_appid.set_text(str(app_id))
        self.now_box.set_visible(True)

        url = capsule_url(app_id)
        if url != self._now_url:
            self._now_url = url
            self._clear_box(self.now_cover)
            self._image_loader.request(url)

    def _build_cog_button(self) -> Gtk.Widget:
        popover = Gtk.Popover()
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        menu.set_margin_top(6)
        menu.set_margin_bottom(6)
        menu.set_margin_start(6)
        menu.set_margin_end(6)

        options_button = Gtk.Button(label=_("Options"))
        options_button.add_css_class("flat")
        options_button.connect(
            "clicked", lambda _button: (popover.popdown(), self._show_options())
        )
        manual_button = Gtk.Button(label=_("Manual"))
        manual_button.add_css_class("flat")
        manual_button.connect(
            "clicked", lambda _button: (popover.popdown(), self._show_manual())
        )
        statistics_button = Gtk.Button(label=_("Statistics"))
        statistics_button.add_css_class("flat")
        statistics_button.connect(
            "clicked", lambda _button: (popover.popdown(), self._show_statistics())
        )
        about_button = Gtk.Button(label=_("About"))
        about_button.add_css_class("flat")
        about_button.connect(
            "clicked", lambda _button: (popover.popdown(), self._show_about())
        )
        menu.append(options_button)
        menu.append(manual_button)
        menu.append(statistics_button)
        menu.append(about_button)

        menu.append(Gtk.Separator())
        language_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8
        )
        language_label = Gtk.Label(label=_("Language"), xalign=0, hexpand=True)
        language_row.append(language_label)

        codes = list(dict.fromkeys(["en", *available_languages()]))
        labels = [language_name(code) for code in codes] + [_("More...")]
        self.language_dropdown = Gtk.DropDown.new_from_strings(labels)
        current_index = codes.index(current_language()) if current_language() in codes else 0
        self.language_dropdown.set_selected(current_index)

        changing = {"busy": False}

        def on_language_selected(dropdown, _param):
            selected = dropdown.get_selected()
            if selected == len(codes):
                # "More...": open the browser and keep the current language.
                changing["busy"] = True
                dropdown.set_selected(current_index)
                changing["busy"] = False
                popover.popdown()
                self._show_translation_browser()
                return
            if changing["busy"]:
                return
            popover.popdown()
            GLib.idle_add(self._change_language, codes[selected])

        self.language_dropdown.connect("notify::selected", on_language_selected)
        language_row.append(self.language_dropdown)
        menu.append(language_row)

        popover.set_child(menu)

        button = Gtk.MenuButton()
        button.set_child(Gtk.Image.new_from_icon_name("emblem-system-symbolic"))
        button.set_popover(popover)
        button.set_tooltip_text(_("Settings"))
        return button

    def _change_language(self, language: str, force: bool = False) -> None:
        if language == current_language() and not force:
            return
        setup(language)
        try:
            save_language(language)
        except OSError as exc:
            self._append_log(
                _("warning: could not save the language: {message}").format(
                    message=exc
                )
            )
        self._append_log(
            _("Language changed to {language}.").format(
                language=language_name(language)
            )
        )
        self._rebuild_ui()

    def _rebuild_ui(self) -> None:
        """Recreate all widgets after a language change."""
        selected_mode = self.mode_dropdown.get_selected()
        selected_view = self.games_stack.get_visible_child_name()
        checked = {
            app_id
            for app_id, entry in self._farmer_entries.items()
            if entry.selected
        }
        search = self._farmer_search_text
        status_text = self.status_label.get_text()
        activity_kind = self._activity_kind

        self._rows.clear()
        self._capsule_cards.clear()
        self._cover_boxes.clear()
        self._farmer_entries.clear()
        self._boost_cards.clear()
        self._boost_signature = None
        self._now_url = None

        self.set_child(None)
        self._build_ui()

        self.mode_dropdown.set_selected(selected_mode)
        if selected_view:
            self.games_stack.set_visible_child_name(selected_view)
        # Restore the selection before repopulating - the list consumes it.
        self._restore_farmer = checked
        if search:
            self.farmer_search.set_text(search)
        if self._profile is not None:
            self._show_profile(self._profile)
        if self._badges:
            self._populate_games()
        # The widgets were recreated: restore the status text and light.
        self.status_label.set_text(status_text)
        self._activity_kind = None
        if activity_kind is not None:
            self._set_activity(activity_kind, remember=False)
        self._update_buttons()

    # -- blacklist view ----------------------------------------------

    def _build_blacklist_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        hint = Gtk.Label(
            label=_(
                "Blacklisted games are ignored everywhere. Click a game to "
                "remove it from the blacklist."
            ),
            xalign=0,
            wrap=True,
        )
        hint.add_css_class("dim-label")
        hint.set_margin_start(8)
        hint.set_margin_end(8)
        hint.set_margin_top(8)
        page.append(hint)

        self.blacklist_flow = Gtk.FlowBox()
        self.blacklist_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.blacklist_flow.set_max_children_per_line(20)
        self.blacklist_flow.set_min_children_per_line(1)
        self.blacklist_flow.set_row_spacing(8)
        self.blacklist_flow.set_column_spacing(8)
        self.blacklist_flow.set_margin_top(8)
        self.blacklist_flow.set_margin_bottom(8)
        self.blacklist_flow.set_margin_start(8)
        self.blacklist_flow.set_margin_end(8)
        self.blacklist_flow.set_valign(Gtk.Align.START)

        scroll = Gtk.ScrolledWindow()
        scroll.set_child(self.blacklist_flow)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        page.append(scroll)
        return page

    def _game_name(self, app_id: int) -> str:
        if app_id in self._farmer_games:
            return self._farmer_games[app_id]
        badge = next((item for item in self._badges if item.app_id == app_id), None)
        if badge is not None:
            return badge.display_name
        return _("App {app_id}").format(app_id=app_id)

    def _populate_blacklist(self) -> None:
        while (child := self.blacklist_flow.get_first_child()) is not None:
            self.blacklist_flow.remove(child)

        for app_id in sorted(self._blacklist, key=lambda item: self._game_name(item).lower()):
            overlay = Gtk.Overlay()

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            card.add_css_class("capsule-card")
            card.add_css_class("blacklisted")
            card.set_size_request(200, -1)
            card.set_hexpand(False)
            card.set_valign(Gtk.Align.START)

            cover_box = Gtk.Box()
            cover_box.set_size_request(184, 86)
            cover_box.set_halign(Gtk.Align.CENTER)
            placeholder = Gtk.Label(label=_("No cover"))
            placeholder.add_css_class("dim-label")
            placeholder.add_css_class("capsule-cover-missing")
            placeholder.set_size_request(184, 86)
            cover_box.append(placeholder)
            card.append(cover_box)

            name = Gtk.Label(label=self._game_name(app_id), xalign=0)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_max_width_chars(16)
            card.append(name)

            footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            footer.append(Gtk.Label(label="", xalign=0, hexpand=True))
            app_label = Gtk.Label(label=str(app_id))
            app_label.add_css_class("dim-label")
            footer.append(app_label)
            card.append(footer)

            overlay.set_child(card)

            remove_button = Gtk.Button()
            remove_button.add_css_class("blacklist-overlay")
            remove_button.set_halign(Gtk.Align.FILL)
            remove_button.set_valign(Gtk.Align.FILL)
            remove_button.set_visible(False)
            remove_button.set_tooltip_text(_("Remove from the blacklist"))
            inner = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=4,
                valign=Gtk.Align.CENTER,
            )
            cross = Gtk.Image.new_from_icon_name("window-close-symbolic")
            cross.set_pixel_size(40)
            inner.append(cross)
            inner.append(
                Gtk.Label(
                    label=_("Remove from the blacklist"),
                    wrap=True,
                    justify=Gtk.Justification.CENTER,
                )
            )
            remove_button.set_child(inner)
            remove_button.connect(
                "clicked", lambda _button, app=app_id: self._remove_from_blacklist(app)
            )
            overlay.add_overlay(remove_button)

            motion = Gtk.EventControllerMotion()
            motion.connect(
                "enter",
                lambda *_args, button=remove_button: button.set_visible(True),
            )
            motion.connect(
                "leave",
                lambda *_args, button=remove_button: button.set_visible(False),
            )
            overlay.add_controller(motion)

            flow_child = Gtk.FlowBoxChild()
            flow_child.set_child(overlay)
            flow_child.set_halign(Gtk.Align.START)
            flow_child.set_valign(Gtk.Align.START)
            self.blacklist_flow.append(flow_child)
            self._border_animator.set_state(
                card, "blacklisted", key=("blacklist", app_id)
            )

            cover_url = capsule_url(app_id)
            self._cover_boxes.setdefault(cover_url, []).append(cover_box)
            self._request_cover_when_mapped(cover_box, cover_url)

    def _add_to_blacklist(self, app_id: int) -> None:
        if app_id in self._blacklist:
            return
        self._blacklist.add(app_id)
        self._config.blacklist = sorted(self._blacklist)
        save_blacklist(blacklist_file(), self._blacklist)
        if self._running:
            self._check_now_event.set()
        self._append_log(
            _("Added app {app_id} to the blacklist.").format(app_id=app_id)
        )
        self._refresh_views()

    def _remove_from_blacklist(self, app_id: int) -> None:
        if app_id not in self._blacklist:
            return
        self._blacklist.discard(app_id)
        self._config.blacklist = sorted(self._blacklist)
        save_blacklist(blacklist_file(), self._blacklist)
        if self._running:
            self._check_now_event.set()
            # In single mode, switch to the freed game right away instead of
            # waiting for the current one to finish.
            if MODES[self.mode_dropdown.get_selected()] == "single":
                self._single_target = app_id
            if not self._farmer_active:
                # The engine only knows the games that were selected when
                # idling started - add this one back to the running list.
                badge = next(
                    (
                        item
                        for item in self._badges
                        if item.app_id == app_id and item.drops_remaining != 0
                    ),
                    None,
                )
                if badge is not None and badge not in self._active_badges:
                    self._active_badges.append(badge)
        self._append_log(
            _("Removed app {app_id} from the blacklist.").format(app_id=app_id)
        )
        self._refresh_views()

    def _refresh_views(self) -> None:
        self._populate_games()
        self._populate_blacklist()

    # -- list search ------------------------------------------------

    def _on_list_search_changed(self, entry) -> None:
        needle = entry.get_text().strip().lower()
        for badge, _check, row in self._rows:
            row.set_visible(
                not needle
                or needle in badge.display_name.lower()
                or needle == str(badge.app_id)
            )
        if hasattr(self, "tick_all_button"):
            self._update_tick_all_label()

    def _selectable_checks(self) -> list[Gtk.CheckButton]:
        return [
            check
            for _badge, check, row in self._rows
            if row.get_visible() and check.get_sensitive()
        ]

    def _on_tick_all_clicked(self, _button) -> None:
        checks = self._selectable_checks()
        if not checks:
            return
        target = not all(check.get_active() for check in checks)
        for check in checks:
            check.set_active(target)

    def _update_tick_all_label(self, *_args) -> None:
        checks = self._selectable_checks()
        if checks and all(check.get_active() for check in checks):
            self.tick_all_button.set_label(_("Untick all"))
        else:
            self.tick_all_button.set_label(_("Tick all"))

    # -- capsule context menu ---------------------------------------

    def _show_capsule_menu(self, widget, badge, x: int, y: int) -> None:
        previous = getattr(self, "_capsule_popover", None)
        if previous is not None:
            previous.popdown()
            previous.unparent()

        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.set_margin_start(4)
        box.set_margin_end(4)

        idle_button = Gtk.Button(label=_("Idle now"))
        idle_button.add_css_class("flat")
        idle_button.set_sensitive(
            self._running and MODES[self.mode_dropdown.get_selected()] == "single"
        )
        idle_button.connect(
            "clicked",
            lambda _button: (popover.popdown(), self._on_capsule_clicked(badge)),
        )

        if badge.app_id in self._blacklist:
            blacklist_button = Gtk.Button(label=_("Remove from the blacklist"))

            def blacklist_action() -> None:
                self._remove_from_blacklist(badge.app_id)

        else:
            blacklist_button = Gtk.Button(label=_("Add to blacklist"))

            def blacklist_action() -> None:
                self._add_to_blacklist(badge.app_id)

        blacklist_button.add_css_class("flat")
        blacklist_button.connect(
            "clicked", lambda _button: (popover.popdown(), blacklist_action())
        )

        open_button = Gtk.Button(label=_("Open badge page"))
        open_button.add_css_class("flat")
        open_button.connect(
            "clicked",
            lambda _button: (
                popover.popdown(),
                self._open_badge_page(badge.app_id),
            ),
        )

        box.append(idle_button)
        box.append(blacklist_button)
        box.append(open_button)
        popover.set_child(box)
        popover.set_parent(widget)
        pointing = Gdk.Rectangle()
        pointing.x = int(x)
        pointing.y = int(y)
        pointing.width = 1
        pointing.height = 1
        popover.set_pointing_to(pointing)
        popover.popup()
        self._capsule_popover = popover

    def _open_badge_page(self, app_id: int) -> None:
        url = f"https://steamcommunity.com/my/gamecards/{app_id}"
        Gio.AppInfo.launch_default_for_uri(url, None)

    # -- persistent state -------------------------------------------

    def _save_state(self) -> None:
        state = {
            "mode": MODES[self.mode_dropdown.get_selected()],
            "list_checked": [
                badge.app_id
                for badge, check, _row in self._rows
                if check.get_active()
            ],
            "farmer_checked": [
                app_id
                for app_id, entry in self._farmer_entries.items()
                if entry.selected
            ],
            "width": self.get_width(),
            "height": self.get_height(),
            "close_to_tray": self._close_to_tray,
            "username": self._last_username,
            "save_login": self._save_login,
            "auto_start": self._auto_start,
            "notifications": self._notifications,
            "online_mode": self._online_mode,
            "update_interval": self._update_interval,
            "last_update_check": self._last_update_check,
        }
        try:
            save_json(state_file(), state)
        except OSError as exc:
            self._append_log(
                _("warning: could not save the state: {message}").format(
                    message=exc
                )
            )

    # -- statistics --------------------------------------------------

    def _record_history(self, stats: SessionStats) -> None:
        try:
            append_history(
                {
                    "when": time.strftime("%Y-%m-%d %H:%M"),
                    "mode": MODES[self.mode_dropdown.get_selected()],
                    "cards": stats.cards_dropped,
                    "seconds": round(stats.elapsed),
                }
            )
        except OSError as exc:
            self._append_log(
                _("warning: could not save the session history: {message}").format(
                    message=exc
                )
            )

    def _show_statistics(self) -> None:
        sessions = load_history()
        window = Gtk.Window(transient_for=self, modal=True)
        window.set_title(_("Statistics"))
        window.set_default_size(520, 420)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        total_cards = sum(int(item.get("cards") or 0) for item in sessions)
        total_seconds = sum(int(item.get("seconds") or 0) for item in sessions)
        summary = Gtk.Label(
            label=_(
                "{sessions} session(s), {cards} card(s), {duration} idled in total."
            ).format(
                sessions=len(sessions),
                cards=total_cards,
                duration=format_duration(total_seconds),
            ),
            xalign=0,
        )
        summary.set_attributes(self._bold_attributes())
        box.append(summary)

        list_box = Gtk.ListBox()
        list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        for item in reversed(sessions):
            seconds = int(item.get("seconds") or 0)
            cards = int(item.get("cards") or 0)
            per_hour = (cards * 3600 / seconds) if seconds else 0
            row = Gtk.ListBoxRow()
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row_box.set_margin_top(3)
            row_box.set_margin_bottom(3)
            row_box.append(Gtk.Label(label=str(item.get("when", "?")), xalign=0))
            row_box.append(Gtk.Label(label=str(item.get("mode", "")), xalign=0, hexpand=True))
            row_box.append(
                Gtk.Label(
                    label=_("{cards} card(s), {duration}, {rate} cards/h").format(
                        cards=cards,
                        duration=format_duration(seconds),
                        rate=f"{per_hour:.1f}",
                    )
                )
            )
            row.set_child(row_box)
            list_box.append(row)

        scroll = Gtk.ScrolledWindow()
        scroll.set_child(list_box)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        box.append(scroll)

        if not sessions:
            box.append(Gtk.Label(label=_("No finished sessions yet."), xalign=0))

        window.set_child(box)
        window.present()

    @staticmethod
    def _bold_attributes() -> Pango.AttrList:
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
        return attributes

    # -- tray icon and notifications -----------------------------------

    def setup_tray(self) -> None:
        global _TRAY
        if _TRAY is not None:
            self._tray = _TRAY
            return
        if self._tray is not None or sys.platform == "win32":
            # The tray uses the Linux desktop's D-Bus interface.
            return
        try:
            self._tray = TrayIcon(
                Path(ICON_PATH),
                on_show=self._show_window,
                on_quit=self._quit,
                connection=None,
            )
            _TRAY = self._tray
        except Exception as exc:  # noqa: BLE001 - the tray is optional
            self._append_log(
                _("warning: no tray icon: {message}").format(message=exc)
            )
            self._tray = None

    def _show_window(self) -> None:
        self.show()
        self.present()

    def _quit(self) -> None:
        application = self.get_application()
        if application is not None:
            application.quit()

    def _notify(self, title: str, body: str) -> None:
        if not self._notifications:
            return
        application = self.get_application()
        if application is None:
            return
        notification = Gio.Notification.new(title)
        notification.set_body(body)
        application.send_notification(None, notification)

    # -- settings actions -------------------------------------------

    def _on_delete_login_clicked(self) -> None:
        dialog = Gtk.AlertDialog(
            message=_("Delete the saved Steam login?"),
            detail=_(
                "The stored session token is removed. You will have to log "
                "in with your password or cookies next time."
            ),
            buttons=[_("Cancel"), _("Delete")],
            cancel_button=0,
            default_button=0,
        )
        dialog.choose(self, None, self._on_delete_login_choice)

    def _on_delete_login_choice(self, dialog, result) -> None:
        try:
            choice = dialog.choose_finish(result)
        except GLib.Error:
            return
        if choice != 1:
            return
        if self._worker.backend is not None:
            self._worker.backend.forget_saved_login()
        self._append_log(_("Deleted the saved Steam login."))

    def _show_manual(self) -> None:
        window = Gtk.Window(transient_for=self, modal=True)
        window.set_title(_("Manual"))
        window.set_default_size(640, 560)

        view = Gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_margin_top(12)
        view.set_margin_bottom(12)
        view.set_margin_start(12)
        view.set_margin_end(12)
        buffer = view.get_buffer()
        for block in manual_blocks(load_manual(language=current_language())):
            end = buffer.get_end_iter()
            if block[0] == "text":
                buffer.insert(end, block[1] + "\n")
                continue
            _kind, caption, image_path = block
            try:
                texture = Gdk.Texture.new_from_filename(str(image_path))
            except GLib.Error:
                buffer.insert(end, f"[{caption}]\n")
                continue
            buffer.insert(end, "\n")
            buffer.insert_paintable(buffer.get_end_iter(), texture)
            buffer.insert(buffer.get_end_iter(), f"\n{caption}\n")

        scroll = Gtk.ScrolledWindow()
        scroll.set_child(view)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        window.set_child(scroll)
        window.present()

    # Add names here to credit testers / translators:
    TESTER_CREDITS: tuple[str, ...] = ("Nemasag",)
    TRANSLATOR_CREDITS: ClassVar[dict[str, str]] = {}

    TECHNOLOGIES = (
        ("Python", "PSF-2.0", "python"),
        ("GTK / PyGObject", "LGPL-2.1-or-later", "gtk"),
        ("ValvePython/steam", "MIT", "steam"),
        ("requests", "Apache-2.0", "requests"),
        ("BeautifulSoup", "MIT", "beautifulsoup"),
        ("wsproto", "MIT", "wsproto"),
        ("PyCryptodome", "BSD-2-Clause", "pycryptodome"),
        ("gevent", "MIT", "gevent"),
        ("Visual Studio Code", "MIT", "vscode"),
        ("SubQ Savant", "Subquadratic", "subq"),
    )

    def _show_about(self) -> None:
        window = Gtk.Window(transient_for=self, modal=True)
        window.set_title(_("About"))
        window.set_default_size(560, 540)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)

        try:
            texture = Gdk.Texture.new_from_filename(ICON_PATH)
        except GLib.Error:
            texture = None
        if texture is not None:
            box.append(_TextureImage(texture, 96, 96, radius=18))

        title = Gtk.Label(label=__app_name__)
        title_attributes = Pango.AttrList()
        title_attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
        title_attributes.insert(Pango.attr_scale_new(1.6))
        title.set_attributes(title_attributes)
        box.append(title)

        version = Gtk.Label(
            label=_("Version {version}").format(version=__version__)
        )
        version.add_css_class("dim-label")
        box.append(version)

        comments = Gtk.Label(
            label=_("Farms Steam trading card drops on Linux."), wrap=True
        )
        box.append(comments)

        thanks = Gtk.Label(label=_("Special thanks"))
        thanks.set_attributes(self._bold_attributes())
        box.append(thanks)

        if self.TESTER_CREDITS:
            testers = Gtk.Label(
                label=_("Testers: {names}").format(
                    names=", ".join(self.TESTER_CREDITS)
                )
            )
            testers.add_css_class("dim-label")
            box.append(testers)

        translator = self.TRANSLATOR_CREDITS.get(
            current_language()
        ) or translator_credit(current_language())
        if translator:
            translation_credit = Gtk.Label(
                label=_("Translation ({language}): {names}").format(
                    language=language_name(current_language()), names=translator
                )
            )
            translation_credit.add_css_class("dim-label")
            box.append(translation_credit)

        copyright_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        copyright_row.set_halign(Gtk.Align.CENTER)
        copyright_row.append(
            Gtk.Label(label="Copyright (c) 2026 Krisztian Zs.")
        )
        mail_button = Gtk.LinkButton(uri="mailto:zsetkrisz@gmail.com")
        mail_button.set_child(
            Gtk.Image.new_from_icon_name("mail-unread-symbolic")
        )
        mail_button.set_tooltip_text("zsetkrisz@gmail.com")
        copyright_row.append(mail_button)
        box.append(copyright_row)

        license_label = Gtk.Label(
            label=_("AGPL-3.0-or-later - see the LICENSE file for the full text."),
            wrap=True,
            xalign=0.5,
            justify=Gtk.Justification.CENTER,
        )
        license_label.add_css_class("dim-label")
        box.append(license_label)

        box.append(Gtk.Separator())

        built_with = Gtk.Label(label=_("Built with"), xalign=0)
        built_with_attributes = Pango.AttrList()
        built_with_attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
        built_with.set_attributes(built_with_attributes)
        box.append(built_with)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        # Exactly five tiles per row.
        flow.set_max_children_per_line(5)
        flow.set_min_children_per_line(5)
        flow.set_row_spacing(8)
        flow.set_column_spacing(8)
        flow.set_homogeneous(True)
        flow.set_margin_top(4)
        for name, license_name, icon in self.TECHNOLOGIES:
            flow_child = Gtk.FlowBoxChild(
                child=self._build_tech_tile(name, license_name, icon)
            )
            flow_child.set_focusable(False)
            flow.append(flow_child)

        scroll = Gtk.ScrolledWindow()
        scroll.set_child(flow)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        box.append(scroll)

        window.set_child(box)
        window.present()

    def _build_tech_tile(
        self, name: str, license_name: str, icon: str
    ) -> Gtk.Widget:
        tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        tile.set_size_request(88, -1)
        tile.set_halign(Gtk.Align.CENTER)

        texture = None
        try:
            texture = Gdk.Texture.new_from_filename(
                str(TECH_ICON_DIR / f"{icon}.png")
            )
        except GLib.Error:
            pass
        if texture is not None:
            tile.append(_TextureImage(texture, 32, 32, radius=7))
        else:
            image = Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
            image.set_pixel_size(32)
            tile.append(image)

        name_label = Gtk.Label(label=name)
        name_label.set_ellipsize(Pango.EllipsizeMode.END)
        name_label.set_max_width_chars(13)
        name_label.set_tooltip_text(name)
        tile.append(name_label)

        license_label = Gtk.Label(label=license_name)
        license_label.add_css_class("dim-label")
        license_label.set_ellipsize(Pango.EllipsizeMode.END)
        license_label.set_max_width_chars(13)
        license_label.set_tooltip_text(license_name)
        tile.append(license_label)
        return tile

    def _build_games_frame(self) -> Gtk.Widget:
        frame = Gtk.Frame()
        frame.set_vexpand(True)

        self.games_stack = Gtk.Stack()
        self.games_stack.set_vhomogeneous(False)
        self.games_switcher = Gtk.StackSwitcher(stack=self.games_stack)
        self.games_switcher.add_css_class("spaced-switcher")
        # Same distance above the tabs as between the tabs and the content.
        self.games_switcher.set_margin_top(8)
        frame.set_label_widget(self.games_switcher)

        # -- list view ------------------------------------------------
        self.games_list = Gtk.ListBox()
        self.games_list.set_selection_mode(Gtk.SelectionMode.NONE)
        list_scroll = Gtk.ScrolledWindow()
        list_scroll.set_child(self.games_list)
        list_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scroll.set_min_content_height(240)
        list_scroll.set_vexpand(True)

        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        list_box.set_margin_top(8)
        list_box.set_margin_bottom(8)
        list_box.set_margin_start(8)
        list_box.set_margin_end(8)
        self.list_search = Gtk.SearchEntry(placeholder_text=_("Filter games"))
        self.list_search.connect("search-changed", self._on_list_search_changed)
        list_box.append(self.list_search)
        list_box.append(list_scroll)

        tick_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.tick_all_button = Gtk.Button(label=_("Tick all"))
        self.tick_all_button.add_css_class("suggested-action")
        self.tick_all_button.connect("clicked", self._on_tick_all_clicked)
        tick_row.append(self.tick_all_button)
        list_box.append(tick_row)
        self.games_stack.add_titled(list_box, "list", _("List"))

        # -- capsule view ---------------------------------------------
        self.capsule_flow = Gtk.FlowBox()
        self.capsule_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.capsule_flow.set_max_children_per_line(20)
        self.capsule_flow.set_min_children_per_line(1)
        self.capsule_flow.set_row_spacing(8)
        self.capsule_flow.set_column_spacing(8)
        self.capsule_flow.set_margin_top(8)
        self.capsule_flow.set_margin_bottom(8)
        self.capsule_flow.set_margin_start(8)
        self.capsule_flow.set_margin_end(8)
        self.capsule_flow.set_valign(Gtk.Align.START)

        capsule_scroll = Gtk.ScrolledWindow()
        capsule_scroll.set_child(self.capsule_flow)
        capsule_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        capsule_scroll.set_min_content_height(240)
        capsule_scroll.set_vexpand(True)
        self.games_stack.add_titled(capsule_scroll, "capsules", _("Capsules"))

        # -- farmer view ----------------------------------------------
        self.games_stack.add_titled(
            self._build_farmer_page(), "farmer", _("Game time boost")
        )
        self.games_stack.add_titled(
            self._build_blacklist_page(), "blacklist", _("Blacklist")
        )

        frame.set_child(self.games_stack)
        return frame

    def _build_farmer_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.set_margin_top(8)
        page.set_margin_bottom(8)
        page.set_margin_start(8)
        page.set_margin_end(8)

        search_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.farmer_search = Gtk.SearchEntry(
            placeholder_text=_("Search game name or enter an app id")
        )
        self.farmer_search.set_hexpand(True)
        self.farmer_search.connect("search-changed", self._on_farmer_search_changed)
        self.farmer_search.connect("activate", self._on_farmer_search_activate)
        add_button = Gtk.Button(label=_("Add"))
        add_button.connect("clicked", self._on_farmer_search_activate)
        search_row.append(self.farmer_search)
        search_row.append(add_button)
        page.append(search_row)

        self.boost_flow = Gtk.FlowBox()
        self.boost_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.boost_flow.set_max_children_per_line(20)
        self.boost_flow.set_min_children_per_line(1)
        self.boost_flow.set_row_spacing(8)
        self.boost_flow.set_column_spacing(8)
        self.boost_flow.set_valign(Gtk.Align.START)
        self.boost_scroll = Gtk.ScrolledWindow()
        self.boost_scroll.set_child(self.boost_flow)
        # Vertical scrolling must stay automatic: the height is set from the
        # number of capsule rows in _update_boost_height().
        self.boost_scroll.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC
        )
        self.boost_scroll.set_visible(False)
        page.append(self.boost_scroll)

        self._farmer_store = Gio.ListStore(item_type=GameEntry)
        self._farmer_filter = Gtk.CustomFilter.new(self._farmer_filter_func)
        self._farmer_filter_model = Gtk.FilterListModel(
            model=self._farmer_store, filter=self._farmer_filter
        )
        self._farmer_selection = Gtk.NoSelection(model=self._farmer_filter_model)
        self.farmer_view = Gtk.ListView(
            model=self._farmer_selection,
            factory=self._build_farmer_factory(),
        )
        farmer_scroll = Gtk.ScrolledWindow()
        farmer_scroll.set_child(self.farmer_view)
        farmer_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        farmer_scroll.set_vexpand(True)
        page.append(farmer_scroll)

        options = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.farmer_indefinite = Gtk.CheckButton(
            label=_("Idle indefinitely"), active=True
        )
        self.farmer_indefinite.connect("toggled", self._on_farmer_indefinite_toggled)
        self.farmer_minutes = Gtk.SpinButton.new_with_range(1, 24 * 60, 1)
        self.farmer_minutes.set_value(60)
        self.farmer_minutes.set_sensitive(False)
        self.farmer_start_button = Gtk.Button(label=_("Start idling"))
        self.farmer_start_button.add_css_class("suggested-action")
        self.farmer_start_button.connect("clicked", self._on_farmer_start_clicked)
        options.append(self.farmer_indefinite)
        options.append(Gtk.Label(label=_("Stop after")))
        options.append(self.farmer_minutes)
        options.append(Gtk.Label(label=_("minutes")))
        options.append(self.farmer_start_button)
        options.append(
            Gtk.Label(
                label=_("Up to {count} games").format(count=FARMER_MAX_GAMES)
            )
        )
        page.append(options)
        return page

    def _build_farmer_factory(self) -> Gtk.ListItemFactory:
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_farmer_row_setup)
        factory.connect("bind", self._on_farmer_row_bind)
        factory.connect("unbind", self._on_farmer_row_unbind)
        return factory

    def _on_farmer_row_setup(self, _factory, list_item) -> None:
        check = Gtk.CheckButton()
        name = Gtk.Label(xalign=0, hexpand=True)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        drops = Gtk.Label()
        app_label = Gtk.Label()
        app_label.add_css_class("dim-label")

        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row_box.set_margin_top(4)
        row_box.set_margin_bottom(4)
        row_box.set_margin_start(8)
        row_box.set_margin_end(8)
        row_box.append(check)
        row_box.append(name)
        row_box.append(drops)
        row_box.append(app_label)
        list_item.set_child(row_box)

    def _on_farmer_row_bind(self, _factory, list_item) -> None:
        entry = list_item.get_item()
        row_box = list_item.get_child()
        check = row_box.get_first_child()
        name = check.get_next_sibling()
        drops = name.get_next_sibling()
        app_label = drops.get_next_sibling()

        name.set_text(entry.name)
        drops.set_text(drops_text(Badge(entry.app_id, entry.name, entry.drops)))
        app_label.set_text(str(entry.app_id))

        # Set the state before connecting, then remember which entry this
        # (recycled) row widget currently shows.
        check.set_active(entry.selected)
        handler = check.connect("toggled", self._on_farmer_row_toggled)
        self._farmer_check_handlers[check] = handler
        self._farmer_check_entries[check] = entry

    def _on_farmer_row_unbind(self, _factory, list_item) -> None:
        row_box = list_item.get_child()
        check = row_box.get_first_child()
        handler = self._farmer_check_handlers.pop(check, None)
        if handler is not None:
            check.disconnect(handler)
        self._farmer_check_entries.pop(check, None)

    def _on_farmer_row_toggled(self, check) -> None:
        entry = self._farmer_check_entries.get(check)
        if entry is None:
            return
        active = check.get_active()
        if active == entry.selected:
            return
        if active:
            if self._selected_count() >= FARMER_MAX_GAMES:
                check.set_active(False)
                self._append_log(
                    _(
                        "warning: at most {count} games can be farmed at once."
                    ).format(count=FARMER_MAX_GAMES)
                )
                return
            entry.selected = True
        else:
            entry.selected = False
        self._update_boost_capsules()

    def _selected_count(self) -> int:
        return sum(1 for entry in self._farmer_entries.values() if entry.selected)

    def _farmer_filter_func(self, entry) -> bool:
        needle = self._farmer_search_text.lower()
        return (
            not needle
            or needle in entry.name.lower()
            or needle == str(entry.app_id)
        )

    def _populate_farmer(self) -> None:
        # Prefer the full owned-games list; badge pages miss games without a
        # badge (for example games that were never launched).
        if self._owned_games:
            games = dict(self._owned_games)
            for badge in self._badges:
                games.setdefault(badge.app_id, badge.display_name)
        else:
            games = {badge.app_id: badge.display_name for badge in self._badges}
        self._farmer_games = games
        drops_by_id = {badge.app_id: badge.drops_remaining for badge in self._badges}

        selected = {
            app_id for app_id, entry in self._farmer_entries.items() if entry.selected
        }
        if self._restore_farmer is not None:
            selected |= set(self._restore_farmer)
            self._restore_farmer = None

        self._farmer_store.remove_all()
        self._farmer_entries.clear()
        for app_id, game_name in sorted(
            games.items(), key=lambda item: item[1].lower()
        ):
            if app_id in self._blacklist:
                continue
            entry = GameEntry(app_id, game_name, drops_by_id.get(app_id, -1))
            if app_id in selected and self._selected_count() < FARMER_MAX_GAMES:
                entry.selected = True
            self._farmer_store.append(entry)
            self._farmer_entries[app_id] = entry

        self._apply_farmer_filter()
        self._update_boost_capsules()

    def _update_boost_capsules(self) -> None:
        """Coalesce boost-strip updates into one rebuild per main loop pass."""
        if self._boost_source:
            return
        self._boost_source = GLib.idle_add(self._populate_boost_capsules)

    def _populate_boost_capsules(self) -> bool:
        self._boost_source = 0
        checked = tuple(
            sorted(
                app_id
                for app_id, entry in self._farmer_entries.items()
                if entry.selected
            )
        )
        if (
            checked == self._boost_signature
            and len(self._boost_cards) == len(checked)
        ):
            return False
        self._boost_signature = checked
        while (child := self.boost_flow.get_first_child()) is not None:
            self.boost_flow.remove(child)
        self._boost_cards.clear()
        self.boost_scroll.set_visible(bool(checked))

        for app_id in checked:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            card.add_css_class("capsule-card")
            card.set_size_request(200, -1)

            cover_box = Gtk.Box()
            cover_box.set_size_request(184, 86)
            cover_box.set_halign(Gtk.Align.CENTER)
            card.append(cover_box)

            name = Gtk.Label(label=self._game_name(app_id), xalign=0)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_width_chars(1)
            name.set_max_width_chars(16)
            card.append(name)

            flow_child = Gtk.FlowBoxChild()
            flow_child.set_child(card)
            flow_child.set_halign(Gtk.Align.START)
            flow_child.set_valign(Gtk.Align.START)
            self.boost_flow.append(flow_child)
            self._boost_cards.append((app_id, card))

            cover_url = capsule_url(app_id)
            self._cover_boxes.setdefault(cover_url, []).append(cover_box)
            self._image_loader.request(cover_url)
        self._update_boost_height()
        # The strip was just rebuilt: apply the border states right away so
        # the colour fade continues on the new widgets instead of popping.
        self._sync_capsules()

    def _update_boost_height(self) -> None:
        """Show up to two rows of boost capsules, scrolling beyond that."""
        width = self.boost_scroll.get_width()
        if not width or not self._boost_cards:
            return
        per_row = max(1, int(width // 208))
        rows = min(2, -(-len(self._boost_cards) // per_row))
        self.boost_scroll.set_size_request(-1, rows * 150)

    def _request_cover_when_mapped(self, widget, url: str) -> None:
        """Load a cover only once the widget is actually shown."""
        widget.connect("map", lambda _widget, cover=url: self._image_loader.request(cover))
        if widget.get_mapped():
            self._image_loader.request(url)

    def _apply_farmer_filter(self) -> None:
        if hasattr(self, "_farmer_filter"):
            self._farmer_filter.changed(Gtk.FilterChange.DIFFERENT)

    def _on_farmer_search_changed(self, entry) -> None:
        self._farmer_search_text = entry.get_text().strip()
        self._apply_farmer_filter()

    def _on_farmer_search_activate(self, _widget) -> None:
        text = self.farmer_search.get_text().strip()
        if not text:
            return
        if text.isdigit():
            app_id = int(text)
            entry = self._farmer_entries.get(app_id)
            if entry is None:
                self._append_log(
                    _("warning: app {app_id} is not in your game list.").format(
                        app_id=app_id
                    )
                )
            elif not entry.selected:
                if self._selected_count() >= FARMER_MAX_GAMES:
                    self._append_log(
                        _(
                            "warning: at most {count} games can be farmed at once."
                        ).format(count=FARMER_MAX_GAMES)
                    )
                else:
                    entry.selected = True
                    self._update_boost_capsules()
                    self._apply_farmer_filter()
            self.farmer_search.set_text("")
        else:
            self._farmer_search_text = text
            self._apply_farmer_filter()

    def _on_farmer_indefinite_toggled(self, button) -> None:
        self.farmer_minutes.set_sensitive(not button.get_active())

    def _on_farmer_start_clicked(self, _button) -> None:
        if self._running and self._farmer_active:
            self._stop_event.set()
            self.farmer_start_button.set_sensitive(False)
            self.status_label.set_text(_("Stopping..."))
            return
        if self._worker.backend is None or self._busy or self._running:
            return
        selected = [
            app_id
            for app_id, entry in self._farmer_entries.items()
            if entry.selected
        ]
        if not selected:
            self._append_log(_("warning: no games selected."))
            return

        duration = (
            None
            if self.farmer_indefinite.get_active()
            else int(self.farmer_minutes.get_value()) * 60
        )
        self._stop_event.clear()
        self._farmer_active = True
        self._running = True
        self._update_buttons()
        self.status_label.set_text(_("Farming..."))
        self._set_activity("idling")
        self.countdown_label.set_text("")
        self._worker.submit(lambda: self._farmer_job(selected, duration))

    def _farmer_job(self, app_ids: list[int], duration: int | None) -> None:
        engine = IdleEngine(
            self._worker.backend,
            self._source,
            self._config,
            self._console,
            sleep=self._worker.backend.wait,
            stop=self._stop_event.is_set,
            countdown=self._farmer_countdown_tick,
            paused=self._worker.backend.idle_paused,
        )
        try:
            stats = engine.run_farmer(app_ids, duration)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            GLib.idle_add(self._idle_done, None, str(exc))
        else:
            GLib.idle_add(self._idle_done, stats, None)

    def _farmer_countdown_tick(self, remaining: float) -> None:
        GLib.idle_add(self._set_farmer_countdown, remaining)

    def _set_farmer_countdown(self, remaining: float) -> None:
        if not self._running or not self._farmer_active:
            return
        backend = self._worker.backend if self._worker is not None else None
        if backend is not None and backend.idle_paused():
            self.countdown_label.set_text(
                _("Paused - a game is running in your Steam client")
            )
            return
        self.countdown_label.set_text(
            _("Farming ends in {clock}").format(clock=format_clock(remaining))
        )

    def _build_log_frame(self) -> Gtk.Widget:
        frame = Gtk.Frame(label=_("Log"))
        frame.set_size_request(-1, 180)

        self.log_view = Gtk.TextView(buffer=self.log_buffer)
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_monospace(True)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)

        scroll = Gtk.ScrolledWindow()
        scroll.set_child(self.log_view)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        frame.set_child(scroll)
        return frame

    # -- state helpers -------------------------------------------------

    def _update_buttons(self) -> None:
        logged_in = self._worker is not None and self._worker.backend is not None
        self.login_button.set_sensitive(not self._busy and not self._running)
        self.cookie_login_button.set_sensitive(not self._busy and not self._running)
        self.reload_button.set_sensitive(
            logged_in and not self._busy and not self._running
        )
        self.start_button.set_sensitive(
            logged_in and bool(self._badges) and not self._busy and not self._running
        )
        if self._running and self._farmer_active:
            self.farmer_start_button.set_label(_("Stop"))
            self.farmer_start_button.set_sensitive(True)
            self.stop_button.set_sensitive(False)
        else:
            self.farmer_start_button.set_label(_("Start idling"))
            self.farmer_start_button.set_sensitive(
                logged_in and not self._busy and not self._running
            )
            self.stop_button.set_sensitive(self._running)
        self.check_now_button.set_sensitive(self._running)
        self.mode_dropdown.set_sensitive(not self._running)
        self.logout_button.set_sensitive(not self._busy and not self._running)

    ACTIVITY_CLASSES = ("reading", "stopped", "idle")

    def _set_activity(self, kind: str | None, remember: bool = True) -> None:
        """Show the status dot.
        
        Green pulses while idling, yellow while reading badge pages, red when
        idling stopped or another Steam session plays a game, and blue when the
        program is idle (not started yet or finished)."""
        self._activity_kind = kind
        if remember:
            self._activity_base = kind

        for css_class in self.ACTIVITY_CLASSES:
            self.activity_dot.remove_css_class(css_class)
        for css_class in (
            "activity-idling",
            "activity-reading",
            "activity-stopped",
            "activity-idle",
        ):
            self.avatar_frame.remove_css_class(css_class)

        if kind is None:
            self.activity_dot.set_visible(False)
            self._stop_blink()
            return

        self.activity_dot.set_visible(True)
        css_class = {
            "reading": "reading",
            "stopped": "stopped",
            "blocked": "stopped",
            "idle": "idle",
        }.get(kind)
        if css_class:
            self.activity_dot.add_css_class(css_class)
        avatar_class = {"blocked": "stopped"}.get(kind, kind)
        self.avatar_frame.add_css_class(f"activity-{avatar_class}")
        self._start_blink()

    def _start_blink(self) -> None:
        if self._blink_source:
            return
        self._blink_step = 0
        self._blink_source = GLib.timeout_add(
            BLINK_INTERVAL_MS, self._blink_tick
        )

    def _blink_tick(self) -> bool:
        # GTK4 does not run CSS animations, so fade with stepped opacity.
        previous = self._blink_step
        self._blink_step = (self._blink_step + 1) % BLINK_STEPS
        for widget in (self.activity_dot, self.avatar_frame):
            if previous:
                widget.remove_css_class(f"blink-level-{previous}")
            if self._blink_step:
                widget.add_css_class(f"blink-level-{self._blink_step}")
        return True

    def _stop_blink(self) -> None:
        if self._blink_source:
            GLib.source_remove(self._blink_source)
            self._blink_source = 0
        for widget in (self.activity_dot, self.avatar_frame):
            for index in range(1, BLINK_STEPS):
                widget.remove_css_class(f"blink-level-{index}")
        self._blink_step = 0

    def _append_log(self, text: str) -> None:
        log.info("%s", text)
        end = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end, text + "\n")
        end = self.log_buffer.get_end_iter()
        self.log_view.scroll_to_iter(end, 0.0, False, 0, 0)

    # -- login ---------------------------------------------------------

    def _on_login_clicked(self, _button) -> None:
        if self._busy or self._running:
            return
        username = self.username_entry.get_text().strip()
        if not username:
            self._append_log(_("warning: enter your Steam username first."))
            return

        self._busy = True
        self._update_buttons()
        self.account_status.set_text(_("Logging in..."))
        self._append_log(
            _("Logging in as {username}...").format(username=username)
        )

        password = self.password_entry.get_text()
        self._worker.submit(lambda: self._login_job(username, password))

    def _login_job(self, username: str, password: str) -> None:
        backend = SteamBackend(
            config_dir(),
            self._console,
            code_provider=self._ask_guard_code,
            resume_delay=self._config.resume_delay,
            save_token=self._save_login,
        )
        self._worker.backend = backend
        try:
            backend.login(username, password)
            if self._config.invisible:
                backend.set_invisible()
            profile = self._fetch_profile_safely(backend)
        except Exception as exc:
            log.exception("login failed")
            self._worker.backend = None
            GLib.idle_add(self._login_done, False, str(exc))
        else:
            GLib.idle_add(self._login_done, True, "", profile)

    def _login_done(
        self, ok: bool, message: str, profile: Profile | None = None
    ) -> None:
        self._busy = False
        if ok:
            self.account_status.set_text(_("Logged in"))
            self.password_entry.set_text("")
            self.steam_login_entry.set_text("")
            self.sessionid_entry.set_text("")
            self._append_log(_("Logged in to Steam."))
            backend = self._worker.backend if self._worker is not None else None
            if backend is not None and backend.client.username:
                self._last_username = backend.client.username
            self._show_profile(profile)
        else:
            self.account_status.set_text(_("Login failed"))
            self._append_log(_("error: {message}").format(message=message))
        self._update_buttons()
        if ok:
            # Scan the badge pages right after login instead of making the
            # user press "Reload games".
            self._on_reload_clicked(None)

    def _try_saved_login(self) -> bool:
        """Log in automatically when a saved session token exists."""
        if not self._save_login:
            return False
        if not (config_dir() / LOGIN_TOKEN_FILE).exists():
            return False
        if self._worker is None or self._worker.backend is not None:
            return False

        self._busy = True
        self._update_buttons()
        self.account_status.set_text(_("Logging in..."))
        self._append_log(_("Logging in with the saved session token..."))
        self._worker.submit(self._saved_login_job)
        return False

    def _saved_login_job(self) -> None:
        backend = SteamBackend(
            config_dir(),
            self._console,
            code_provider=self._ask_guard_code,
            resume_delay=self._config.resume_delay,
            save_token=self._save_login,
        )
        self._worker.backend = backend
        if not backend.login_with_saved_token(self._last_username):
            self._worker.backend = None
            GLib.idle_add(self._saved_login_failed)
            return
        try:
            if self._config.invisible:
                backend.set_invisible()
            profile = self._fetch_profile_safely(backend)
        except Exception as exc:
            log.exception("saved login failed")
            self._worker.backend = None
            GLib.idle_add(self._login_done, False, str(exc))
            return
        GLib.idle_add(self._login_done, True, "", profile)

    def _saved_login_failed(self) -> None:
        self._busy = False
        self._update_buttons()
        self.account_status.set_text(_("Not logged in"))
        self._append_log(
            _("The saved session could not be used. Please log in.")
        )

    def _on_cookie_login_clicked(self, _button) -> None:
        if self._busy or self._running:
            return
        try:
            cookie_text = build_cookie_header(
                self.steam_login_entry.get_text(), self.sessionid_entry.get_text()
            )
        except CookieError as exc:
            self._append_log(_("warning: {message}").format(message=exc))
            return

        self._busy = True
        self._update_buttons()
        self.account_status.set_text(_("Logging in with cookies..."))
        self._append_log(_("Logging in with browser cookies..."))
        self._worker.submit(lambda: self._cookie_login_job(cookie_text))

    def _cookie_login_job(self, cookie_text: str) -> None:
        backend = SteamBackend(
            config_dir(),
            self._console,
            code_provider=self._ask_guard_code,
            resume_delay=self._config.resume_delay,
            save_token=self._save_login,
        )
        self._worker.backend = backend
        try:
            backend.login_with_cookies(cookie_text)
            if self._config.invisible:
                backend.set_invisible()
            profile = self._fetch_profile_safely(backend)
        except Exception as exc:
            log.exception("cookie login failed")
            self._worker.backend = None
            GLib.idle_add(self._login_done, False, str(exc))
        else:
            GLib.idle_add(self._login_done, True, "", profile)

    def _fetch_profile_safely(self, backend: SteamBackend) -> Profile:
        steam_id = int(backend.client.steam_id or 0)
        if not steam_id:
            return Profile(alias=backend.client.username or "", avatar_url="")
        try:
            profile = fetch_profile(backend.web_session(), steam_id)
        except Exception as exc:  # noqa: BLE001 - profile info is optional
            self._console.line(
                _("warning: could not load the Steam profile: {message}").format(
                    message=exc
                )
            )
            return Profile(alias=backend.client.username or "", avatar_url="")
        if not profile.avatar_url:
            self._console.line(
                _("warning: no avatar was found on the Steam profile.")
            )
        return profile

    def _show_profile(self, profile: Profile | None) -> None:
        alias = profile.alias if profile else ""
        if not alias and self._worker is not None and self._worker.backend is not None:
            alias = self._worker.backend.client.username or ""
        self._profile = profile
        self.profile_alias.set_text(alias or _("Steam user"))
        self._avatar_url = profile.avatar_url if profile else None
        self._set_avatar(None)
        if self._avatar_url:
            self._image_loader.request(self._avatar_url)
        self.login_stack.set_visible(False)
        self.login_switcher.set_visible(False)
        self.login_status_row.set_visible(False)
        self.account_status.set_visible(False)
        self.profile_box.set_visible(True)
        self._update_profile_stats()

    def _update_profile_stats(self) -> None:
        if not self.profile_box.get_visible():
            return
        drops = sum(max(badge.drops_remaining, 0) for badge in self._badges)
        games = sum(1 for badge in self._badges if badge.drops_remaining > 0)
        self.profile_drops.set_text(_("Cards remaining: {count}").format(count=drops))
        self.profile_games.set_text(_("Games remaining: {count}").format(count=games))

    def _ask_guard_code(self, is_2fa: bool, code_mismatch: bool) -> str:
        """Called on the Steam worker thread; blocks until the GUI answers."""
        self._guard_event.clear()
        self._guard_code = None
        self._guard_cancelled = False
        GLib.idle_add(self._show_guard_prompt, is_2fa, code_mismatch)
        self._guard_event.wait()
        if self._guard_cancelled or self._guard_code is None:
            raise RuntimeError(_("Steam Guard entry cancelled."))
        return self._guard_code

    def _show_guard_prompt(self, is_2fa: bool, code_mismatch: bool) -> None:
        text = _("Steam Guard mobile code") if is_2fa else _("Steam Guard email code")
        if code_mismatch:
            text = _("{prompt} (the previous code was wrong)").format(prompt=text)
        self.guard_label.set_text(text)
        self.guard_row.set_visible(True)
        self.guard_entry.grab_focus()

    def _on_guard_submit(self, _widget) -> None:
        code = self.guard_entry.get_text().strip()
        if not code:
            return
        self.guard_entry.set_text("")
        self.guard_row.set_visible(False)
        self._guard_code = code
        self._guard_event.set()

    def _on_guard_cancel(self, _widget) -> None:
        self.guard_row.set_visible(False)
        self._guard_cancelled = True
        self._guard_event.set()

    # -- loading games ---------------------------------------------------

    def _on_reload_clicked(self, _button) -> None:
        if self._worker.backend is None or self._busy or self._running:
            return
        self._busy = True
        self._update_buttons()
        self.status_label.set_text(_("Reading badge pages..."))
        self._set_activity("reading")
        self._worker.submit(self._load_job)

    def _load_job(self) -> None:
        try:
            source = CommunityBadgeSource(self._worker.backend.web_session())
            badges = source.list_badges()
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            GLib.idle_add(self._load_failed, str(exc))
            return

        owned_games: dict[int, str] = {}
        try:
            steam_id = int(self._worker.backend.client.steam_id or 0)
            if steam_id:
                owned_games = fetch_owned_games(
                    self._worker.backend.web_session(), steam_id
                )
        except Exception as exc:  # noqa: BLE001 - the badge list still works
            self._console.line(
                _("warning: could not load your full game list: {message}").format(
                    message=exc
                )
            )
        GLib.idle_add(self._load_done, source, badges, owned_games)

    def _load_done(
        self,
        source: CommunityBadgeSource,
        badges: list[Badge],
        owned_games: dict[int, str] | None = None,
    ) -> None:
        self._source = source
        self._badges = badges
        self._owned_games = owned_games or {}
        self._busy = False
        self._populate_games()
        self._update_buttons()
        self.status_label.set_text(
            _("{count} game(s) loaded.").format(
                count=len(self._owned_games) or len(badges)
            )
        )
        self._set_activity("idling" if self._running else "idle")
        self._console.inventory(badges)
        if self._auto_start and not self._running and self._rows:
            self._on_start_clicked(None)

    def _load_failed(self, message: str) -> None:
        self._busy = False
        self._update_buttons()
        self.status_label.set_text(_("Could not load games."))
        self._set_activity(self._activity_base or "idle")
        self._append_log(_("error: {message}").format(message=message))

    def _populate_games(self) -> None:
        while (child := self.games_list.get_first_child()) is not None:
            self.games_list.remove(child)
        self._rows.clear()

        ordered = sorted(
            [
                badge
                for badge in self._badges
                if badge.drops_remaining != 0
                and badge.app_id not in self._blacklist
            ],
            key=lambda badge: (-badge.drops_remaining, badge.display_name.lower()),
        )
        for badge in ordered:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_margin_top(4)
            box.set_margin_bottom(4)
            box.set_margin_start(8)
            box.set_margin_end(8)

            check = Gtk.CheckButton(active=badge.drops_remaining > 0)
            check.set_sensitive(badge.drops_remaining != 0)
            check.connect("toggled", self._update_tick_all_label)

            name = Gtk.Label(label=badge.display_name, xalign=0, hexpand=True)
            name.set_ellipsize(Pango.EllipsizeMode.END)

            drops = Gtk.Label(label=drops_text(badge))
            hours = Gtk.Label(label=f"{badge.hours_played:g} h")
            app_id = Gtk.Label(label=str(badge.app_id))
            app_id.add_css_class("dim-label")

            blacklist_button = Gtk.Button(
                icon_name="action-unavailable-symbolic"
            )
            blacklist_button.add_css_class("flat")
            blacklist_button.set_tooltip_text(_("Add to blacklist"))
            blacklist_button.connect(
                "clicked",
                lambda _button, app=badge.app_id: self._add_to_blacklist(app),
            )

            box.append(check)
            box.append(name)
            box.append(drops)
            box.append(hours)
            box.append(app_id)
            box.append(blacklist_button)
            row.set_child(box)
            self.games_list.append(row)
            self._rows.append((badge, check, row))

        if self._restore_list is not None:
            for badge, check, _row in self._rows:
                if check.get_sensitive():
                    check.set_active(badge.app_id in self._restore_list)
            self._restore_list = None
        self._on_list_search_changed(self.list_search)
        self._update_tick_all_label()

        self._populate_capsules()
        self._populate_farmer()
        self._populate_blacklist()

    # -- capsule view ---------------------------------------------------

    def _populate_capsules(self) -> None:
        while (child := self.capsule_flow.get_first_child()) is not None:
            self.capsule_flow.remove(child)
        self._capsule_cards.clear()
        self._cover_boxes.clear()

        games = games_with_card_drops(self._badges)
        games.sort(
            key=lambda badge: (-badge.drops_remaining, badge.display_name.lower())
        )

        for badge in games:
            card_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            card_box.add_css_class("capsule-card")
            card_box.set_size_request(200, -1)
            card_box.set_hexpand(False)
            card_box.set_valign(Gtk.Align.START)
            if badge.app_id in self._blacklist:
                card_box.add_css_class("blacklisted")
                card_box.set_tooltip_text(_("Blacklisted - not farmed"))
            else:
                card_box.set_tooltip_text(_("Click to idle this game (single mode)"))
            gesture = Gtk.GestureClick()
            gesture.connect(
                "released",
                lambda *_args, target=badge: self._on_capsule_clicked(target),
            )
            card_box.add_controller(gesture)
            right_click = Gtk.GestureClick()
            right_click.set_button(3)
            right_click.connect(
                "pressed",
                lambda _gesture, _n, x, y, target=badge, widget=card_box: (
                    self._show_capsule_menu(widget, target, x, y)
                ),
            )
            card_box.add_controller(right_click)

            cover_box = Gtk.Box()
            cover_box.set_size_request(184, 86)
            cover_box.set_halign(Gtk.Align.CENTER)
            placeholder = Gtk.Label(label=_("No cover"))
            placeholder.add_css_class("dim-label")
            placeholder.add_css_class("capsule-cover-missing")
            placeholder.set_size_request(184, 86)
            cover_box.append(placeholder)
            card_box.append(cover_box)

            name = Gtk.Label(label=badge.display_name, xalign=0)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_width_chars(1)
            name.set_max_width_chars(16)
            name.set_tooltip_text(badge.display_name)
            card_box.append(name)

            footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            drops = Gtk.Label(label=drops_text(badge), xalign=0, hexpand=True)
            drops.set_ellipsize(Pango.EllipsizeMode.END)
            app_id = Gtk.Label(label=str(badge.app_id))
            app_id.add_css_class("dim-label")
            footer.append(drops)
            footer.append(app_id)
            card_box.append(footer)

            flow_child = Gtk.FlowBoxChild()
            flow_child.set_child(card_box)
            flow_child.set_halign(Gtk.Align.START)
            flow_child.set_valign(Gtk.Align.START)
            flow_child.set_hexpand(False)
            self.capsule_flow.append(flow_child)

            self._capsule_cards.append(
                _CapsuleCard(badge, card_box, drops, cover_box)
            )
            cover_url = capsule_url(badge.app_id)
            self._cover_boxes.setdefault(cover_url, []).append(cover_box)
            self._request_cover_when_mapped(cover_box, cover_url)

        self._sync_capsules()

    def _sync_capsules(self) -> bool:
        current_list: list[int] = []
        if self._worker is not None and self._worker.backend is not None:
            current_list = self._worker.backend.current_games
        current = set(current_list)

        for card in self._capsule_cards:
            if card.badge.drops_remaining == 0:
                card.frame.set_visible(False)
                continue
            card.drops_label.set_text(drops_text(card.badge))
            if card.badge.app_id in self._blacklist:
                state = "blacklisted"
            elif capsule_state(card.badge.app_id, current) == "farming":
                state = "farming"
            else:
                state = "waiting"
            self._border_animator.set_state(
                card.frame, state, key=("capsule", card.badge.app_id)
            )

        for app_id, card in self._boost_cards:
            if not self._running:
                state = "boosted"
            elif capsule_state(app_id, current) == "farming":
                state = "farming"
            else:
                state = "waiting"
            self._border_animator.set_state(
                card, state, key=("boost", app_id)
            )
        self._update_profile_stats()
        self._update_now_playing(current_list)
        self._update_boost_height()

        backend = self._worker.backend if self._worker is not None else None
        disconnected = (
            backend is not None
            and self._running
            and not backend.client.connected
        )
        if backend is not None and (backend.idle_paused() or disconnected):
            if self._activity_kind != "blocked":
                self._set_activity("blocked", remember=False)
        elif self._activity_kind == "blocked":
            self._set_activity(self._activity_base)

        # Match the settings button to the login button's width. GTK4 has no
        # allocation signal, so this is checked with the periodic sync.
        login_width = self.login_button.get_width()
        if login_width and self.login_cog.get_size_request()[0] != login_width:
            self.login_cog.set_size_request(login_width, -1)
        return True

    def _on_image_ready(self, url: str, texture) -> None:
        if url == self._avatar_url:
            self._set_avatar(texture)
        if url == self._now_url and self.now_box.get_visible():
            self._fill_cover(self.now_cover, texture, 92, 43)
        for cover_box in self._cover_boxes.get(url, ()):
            self._fill_cover(cover_box, texture, 184, 86)

    def _fill_cover(
        self, box: Gtk.Box, texture, width: int, height: int
    ) -> None:
        self._clear_box(box)
        if texture is not None:
            box.append(_TextureImage(texture, width, height))
        else:
            placeholder = Gtk.Label(label=_("No cover"))
            placeholder.add_css_class("dim-label")
            placeholder.add_css_class("capsule-cover-missing")
            placeholder.set_size_request(width, height)
            box.append(placeholder)

    def _set_avatar(self, texture) -> None:
        if texture is not None:
            widget = _TextureImage(texture, 54, 54, radius=8)
        else:
            widget = Gtk.Image.new_from_icon_name("avatar-default-symbolic")
            widget.set_pixel_size(44)
        self.avatar_box.set_center_widget(widget)

    @staticmethod
    def _clear_box(box: Gtk.Box) -> None:
        while (child := box.get_first_child()) is not None:
            box.remove(child)

    # -- idling ----------------------------------------------------------

    def _on_start_clicked(self, _button) -> None:
        if self._worker.backend is None or self._source is None:
            return
        if self._busy or self._running:
            return
        selected = [
            badge for badge, check, _row in self._rows if check.get_active()
        ]
        if not selected:
            self._append_log(_("warning: no games selected."))
            return

        self._config.mode = MODES[self.mode_dropdown.get_selected()]
        # The checkbox list is the selection; keep the blacklist active.
        self._config.blacklist = sorted(self._blacklist)
        self._config.whitelist = []
        self._stop_event.clear()
        self._check_now_event.clear()
        self._single_target = None

        self._running = True
        # Keep a reference: un-blacklisting can add games to the running list.
        self._active_badges = selected
        self._save_state()
        self._update_buttons()
        self.status_label.set_text(_("Idling..."))
        self._set_activity("idling")
        self.countdown_label.set_text("")
        self._worker.submit(lambda: self._idle_job(selected))

    def _idle_job(self, selected: list[Badge]) -> None:
        engine = IdleEngine(
            self._worker.backend,
            self._source,
            self._config,
            self._console,
            sleep=self._worker.backend.wait,
            stop=self._stop_event.is_set,
            countdown=self._countdown_tick,
            check_now=self._consume_check_now,
            single_target=self._consume_single_target,
            paused=self._worker.backend.idle_paused,
        )
        try:
            stats = engine.run(selected)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            GLib.idle_add(self._idle_done, None, str(exc))
        else:
            GLib.idle_add(self._idle_done, stats, None)

    def _countdown_tick(self, remaining: float) -> None:
        """Called from the Steam worker thread once per second."""
        GLib.idle_add(self._set_countdown, remaining)

    def _consume_check_now(self) -> bool:
        """Called from the Steam worker thread; clears the request once used."""
        if self._check_now_event.is_set():
            self._check_now_event.clear()
            return True
        return False

    def _consume_single_target(self) -> int | None:
        """Called from the Steam worker thread; clears the target once used."""
        target = self._single_target
        self._single_target = None
        return target

    def _on_capsule_clicked(self, badge: Badge) -> None:
        if badge.app_id in self._blacklist:
            return
        if not self._running or MODES[self.mode_dropdown.get_selected()] != "single":
            return
        self._single_target = badge.app_id
        self._check_now_event.set()
        self._append_log(
            _("Switching to {name}...").format(name=badge.display_name)
        )

    def _on_check_now_clicked(self, _button) -> None:
        self._check_now_event.set()
        self.countdown_label.set_text(_("Checking in 00:01..."))

    def _set_countdown(self, remaining: float) -> None:
        if not self._running:
            return
        backend = self._worker.backend if self._worker is not None else None
        if backend is not None and backend.idle_paused():
            self.countdown_label.set_text(
                _("Paused - a game is running in your Steam client")
            )
            return
        if remaining <= 0:
            self.countdown_label.set_text(_("Checking badge pages..."))
        else:
            self.countdown_label.set_text(
                _("Next check in {clock}").format(clock=format_clock(remaining))
            )

    def _idle_done(self, stats: SessionStats | None, error: str | None) -> None:
        self._running = False
        self._farmer_active = False
        self._active_badges = []
        if error is not None:
            self._set_activity("stopped")
        else:
            self._set_activity("idle")
        self.countdown_label.set_text("")
        self._update_buttons()
        if error is not None:
            self.status_label.set_text(_("Idling failed."))
            self._append_log(_("error: {message}").format(message=error))
            return
        self.status_label.set_text(
            _("Idling stopped.") if stats.stopped else _("Idling finished.")
        )
        message = _("Session: {cards} card(s) collected in {duration}.").format(
            cards=stats.cards_dropped,
            duration=format_duration(stats.elapsed),
        )
        self._append_log(message)
        self._record_history(stats)
        self._notify(
            _("Idling stopped.") if stats.stopped else _("Idling finished."),
            message,
        )
        self._populate_games()
        self._update_profile_stats()

    def _on_stop_clicked(self, _button) -> None:
        self._stop_event.set()
        self.stop_button.set_sensitive(False)
        self.status_label.set_text(_("Stopping..."))

    def _on_logout_clicked(self, _button) -> None:
        if self._busy or self._running:
            self._append_log(_("warning: stop idling before logging out."))
            return
        self._busy = True
        self._update_buttons()
        self._worker.submit(self._logout_job)

    def _logout_job(self) -> None:
        if self._worker.backend is not None:
            self._worker.backend.close()
            self._worker.backend = None
        GLib.idle_add(self._logout_done)

    def _logout_done(self) -> None:
        self._busy = False
        self._source = None
        self._badges = []
        self._avatar_url = None
        self._rows.clear()
        self._capsule_cards.clear()
        self._cover_boxes.clear()
        while (child := self.games_list.get_first_child()) is not None:
            self.games_list.remove(child)
        while (child := self.capsule_flow.get_first_child()) is not None:
            self.capsule_flow.remove(child)
        self._farmer_store.remove_all()
        self._farmer_entries.clear()
        self.login_stack.set_visible(True)
        self.login_switcher.set_visible(True)
        self.login_status_row.set_visible(True)
        self.account_status.set_visible(True)
        self.account_status.set_text(_("Not logged in"))
        self._set_activity("idle")
        self.profile_box.set_visible(False)
        self.countdown_label.set_text("")
        self.status_label.set_text(_("Ready."))
        self._update_buttons()
        self._append_log(_("Logged out of Steam."))

    def _show_options(self) -> None:
        window = Gtk.Window(transient_for=self, modal=True)
        window.set_title(_("Options"))
        window.set_default_size(440, -1)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        def add_switch(
            label: str, active: bool, handler, hint: str | None = None
        ) -> None:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            switch = Gtk.Switch(active=active, valign=Gtk.Align.CENTER)
            switch.connect(
                "notify::active",
                lambda widget, _param, callback=handler: callback(
                    widget.get_active()
                ),
            )
            row.append(Gtk.Label(label=label, xalign=0, hexpand=True))
            row.append(switch)
            box.append(row)
            if hint:
                hint_label = Gtk.Label(label=hint, xalign=0, wrap=True)
                hint_label.add_css_class("dim-label")
                box.append(hint_label)

        add_switch(_("Close to tray"), self._close_to_tray, self._set_close_to_tray)
        add_switch(
            _("Save login session"),
            self._save_login,
            self._set_save_login,
            hint=_("The login session is only saved for password logins."),
        )
        add_switch(
            _("Auto-start farming"),
            self._auto_start,
            self._set_auto_start,
            hint=_("Starts idling right after your games load."),
        )
        add_switch(
            _("Notifications"),
            self._notifications,
            self._set_notifications,
            hint=_("Desktop notifications when a session ends."),
        )

        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mode_row.append(Gtk.Label(label=_("Default farming mode"), xalign=0, hexpand=True))
        mode_dropdown = Gtk.DropDown.new_from_strings(list(MODES))
        mode_dropdown.set_selected(self.mode_dropdown.get_selected())
        mode_dropdown.connect(
            "notify::selected",
            lambda dropdown, _param: self._set_default_mode(
                MODES[dropdown.get_selected()]
            ),
        )
        mode_row.append(mode_dropdown)
        box.append(mode_row)

        add_switch(
            _("Automatic updates"), self._online_mode, self._set_online_mode
        )

        interval_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        interval_row.append(
            Gtk.Label(label=_("Check for updates"), xalign=0, hexpand=True)
        )
        interval_keys = list(self.UPDATE_INTERVALS)
        interval_dropdown = Gtk.DropDown.new_from_strings(
            [_("Every start"), _("Daily"), _("Weekly")]
        )
        if self._update_interval in interval_keys:
            interval_dropdown.set_selected(interval_keys.index(self._update_interval))
        interval_dropdown.connect(
            "notify::selected",
            lambda dropdown, _param: self._set_update_interval(
                interval_keys[dropdown.get_selected()]
            ),
        )
        interval_row.append(interval_dropdown)
        box.append(interval_row)

        check_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        check_button = Gtk.Button(label=_("Check for updates now"))
        check_button.connect("clicked", lambda _button: self._check_updates())
        check_row.append(check_button)
        box.append(check_row)

        box.append(Gtk.Separator())
        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        delete_button = Gtk.Button(label=_("Delete saved login"))
        delete_button.connect(
            "clicked", lambda _button: self._on_delete_login_clicked()
        )
        clear_button = Gtk.Button(label=_("Clear log"))
        clear_button.connect(
            "clicked", lambda _button: self.log_buffer.set_text("")
        )
        delete_stats_button = Gtk.Button(label=_("Delete statistics"))
        delete_stats_button.connect(
            "clicked", lambda _button: self._on_delete_stats_clicked()
        )
        action_row.append(delete_button)
        action_row.append(delete_stats_button)
        action_row.append(clear_button)
        box.append(action_row)

        box.append(Gtk.Separator())
        translation_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        install_button = Gtk.Button(label=_("Install translation..."))
        install_button.connect(
            "clicked", lambda _button: self._on_install_translation_clicked()
        )
        export_button = Gtk.Button(label=_("Export translation..."))
        export_button.connect(
            "clicked", lambda _button: self._on_export_translation_clicked()
        )
        translation_row.append(install_button)
        translation_row.append(export_button)
        box.append(translation_row)

        remote_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        remote_button = Gtk.Button(label=_("Available translations"))
        remote_button.connect(
            "clicked", lambda _button: self._fetch_translations()
        )
        remote_row.append(remote_button)
        box.append(remote_row)

        self.translation_list = Gtk.ListBox()
        self.translation_list.set_selection_mode(Gtk.SelectionMode.NONE)
        box.append(self.translation_list)

        translation_hint = Gtk.Label(
            label=_(
                "Translation files are stored in {path} and loaded on startup."
            ).format(path=user_translations_dir()),
            xalign=0,
            wrap=True,
        )
        translation_hint.add_css_class("dim-label")
        box.append(translation_hint)

        window.set_child(box)
        window.present()

    def _show_translation_browser(self) -> None:
        window = Gtk.Window(transient_for=self, modal=True)
        window.set_title(_("Available translations"))
        window.set_default_size(480, 420)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        self.translation_list = Gtk.ListBox()
        self.translation_list.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(self.translation_list)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        box.append(scroll)

        hint = Gtk.Label(
            label=_("Translations are downloaded from the project's index."),
            xalign=0,
            wrap=True,
        )
        hint.add_css_class("dim-label")
        box.append(hint)

        window.set_child(box)
        window.present()
        self._fetch_translations()

    def _fetch_translations(self) -> None:
        if not self._config.translation_url:
            self._append_log(
                _(
                    "No translation index URL is configured "
                    "(translation_url in config.toml)."
                )
            )
            return
        self._append_log(_("Loading available translations..."))
        self._worker.submit(self._fetch_translations_job)

    def _fetch_translations_job(self) -> None:
        try:
            entries = fetch_translation_index(self._config.translation_url)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            GLib.idle_add(
                self._append_log,
                _("warning: could not load translations: {message}").format(
                    message=exc
                ),
            )
            return
        GLib.idle_add(self._show_translation_entries, entries)

    def _show_translation_entries(self, entries) -> None:
        while (child := self.translation_list.get_first_child()) is not None:
            self.translation_list.remove(child)

        if not entries:
            self.translation_list.append(
                Gtk.Label(label=_("No translations are available."), xalign=0)
            )
            return

        for entry in entries:
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row_box.set_margin_top(3)
            row_box.set_margin_bottom(3)
            label = f"{entry.name} ({entry.language})"
            if entry.author:
                label += f" \u2013 {entry.author}"
            row_box.append(Gtk.Label(label=label, xalign=0, hexpand=True))
            button = Gtk.Button(label=_("Download"))
            button.connect(
                "clicked",
                lambda _button, item=entry: self._download_translation(item),
            )
            row_box.append(button)
            row = Gtk.ListBoxRow()
            row.set_child(row_box)
            self.translation_list.append(row)

    def _download_translation(self, entry) -> None:
        self._append_log(
            _("Downloading the translation for {language}...").format(
                language=language_name(entry.language)
            )
        )
        self._worker.submit(lambda: self._download_translation_job(entry))

    def _download_translation_job(self, entry) -> None:
        try:
            download_translation(entry)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            GLib.idle_add(
                self._append_log,
                _("warning: could not install the translation: {message}").format(
                    message=exc
                ),
            )
            return
        GLib.idle_add(self._translation_installed, entry)

    def _translation_installed(self, entry) -> None:
        self._append_log(
            _("Installed the translation for {language}.").format(
                language=language_name(entry.language)
            )
        )
        self._change_language(entry.language, force=True)

    def _on_install_translation_clicked(self) -> None:
        dialog = Gtk.FileDialog(title=_("Choose a translation file"))
        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        file_filter = Gtk.FileFilter()
        file_filter.set_name(_("Translation files (*.po, *.mo)"))
        file_filter.add_pattern("*.po")
        file_filter.add_pattern("*.mo")
        filters.append(file_filter)
        dialog.set_filters(filters)
        dialog.open(self, None, self._on_translation_chosen)

    def _on_translation_chosen(self, dialog, result) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        try:
            language = install_translation(Path(gfile.get_path()))
        except (OSError, ValueError) as exc:
            self._append_log(
                _("warning: could not install the translation: {message}").format(
                    message=exc
                )
            )
            return
        self._append_log(
            _("Installed the translation for {language}.").format(
                language=language_name(language)
            )
        )
        self._change_language(language, force=True)

    def _on_export_translation_clicked(self) -> None:
        dialog = Gtk.FileDialog(title=_("Save a translation copy"))
        dialog.set_initial_name(f"{current_language()}.po")
        dialog.save(self, None, self._on_export_location_chosen)

    def _on_export_location_chosen(self, dialog, result) -> None:
        try:
            gfile = dialog.save_finish(result)
        except GLib.Error:
            return
        target = Path(gfile.get_path())
        source = user_translation_file(current_language(), "po")
        if not source.exists():
            source = locale_file(current_language(), "po")
        if not source.exists():
            source = LOCALE_DIR / f"{DOMAIN}.pot"
        try:
            target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError as exc:
            self._append_log(
                _("warning: could not export the translation: {message}").format(
                    message=exc
                )
            )
            return
        self._append_log(
            _("Saved a translation copy to {path}.").format(path=target)
        )

    def _on_delete_stats_clicked(self) -> None:
        try:
            history_file().unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            self._append_log(
                _(
                    "warning: could not delete the statistics: {message}"
                ).format(message=exc)
            )
            return
        self._append_log(_("Deleted the session statistics."))

    UPDATE_INTERVALS: ClassVar[dict[str, int]] = {
        "startup": 0,
        "daily": 86400,
        "weekly": 604800,
    }

    def _set_online_mode(self, value: bool) -> None:
        self._online_mode = value
        self._save_state()

    def _set_update_interval(self, value: str) -> None:
        self._update_interval = value
        self._save_state()

    def _maybe_check_updates(self) -> bool:
        if not self._online_mode:
            return False
        if not self._config.update_url:
            self._append_log(
                _("No update URL is configured (update_url in config.toml).")
            )
            return False
        interval = self.UPDATE_INTERVALS.get(self._update_interval, 86400)
        if update_due(self._last_update_check, interval):
            self._check_updates()
        return False

    def _check_updates(self) -> None:
        if self._update_check_running:
            return
        if not self._config.update_url:
            self._append_log(
                _("No update URL is configured (update_url in config.toml).")
            )
            return
        self._update_check_running = True
        self._append_log(_("Checking for updates..."))
        self._worker.submit(self._update_check_job)

    def _update_check_job(self) -> None:
        try:
            info = check_for_update(self._config.update_url)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            GLib.idle_add(self._update_check_failed, str(exc))
            return
        GLib.idle_add(self._update_check_done, info)

    def _update_check_done(self, info) -> None:
        self._update_check_running = False
        self._last_update_check = time.time()
        if info is None:
            self._append_log(_("Steam Game Farmer is up to date."))
            return

        title = _("Update available: {version}").format(version=info.version)
        self._append_log(title)
        self._notify(title, info.notes or _("A new version can be downloaded."))

        hint = install_hint(install_type())
        detail = "\n".join(part for part in (info.notes, hint) if part)
        dialog = Gtk.AlertDialog(
            message=title,
            detail=detail or _("Download the new version now?"),
            buttons=[_("Later"), _("Download")],
            cancel_button=0,
            default_button=1,
        )
        dialog.choose(
            self, None, lambda alert, result: self._on_update_choice(alert, result, info)
        )

    def _update_check_failed(self, message: str) -> None:
        self._update_check_running = False
        self._append_log(
            _("warning: update check failed: {message}").format(message=message)
        )

    def _on_update_choice(self, dialog, result, info) -> None:
        try:
            choice = dialog.choose_finish(result)
        except GLib.Error:
            return
        if choice != 1:
            return
        self._append_log(
            _("Downloading update {version}...").format(version=info.version)
        )
        self._worker.submit(lambda: self._download_update_job(info))

    def _download_update_job(self, info) -> None:
        try:
            path = download_update(info, config_dir() / "updates")
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            GLib.idle_add(
                self._append_log,
                _("warning: could not download the update: {message}").format(
                    message=exc
                ),
            )
            return
        GLib.idle_add(self._update_downloaded, path, info)

    def _update_downloaded(self, path, info) -> None:
        kind = install_type()
        if self_install_supported(kind, path):
            dialog = Gtk.AlertDialog(
                message=_("Update {version} is ready.").format(version=info.version),
                detail=_("Restart the program now to install it?"),
                buttons=[_("Later"), _("Restart and update")],
                cancel_button=0,
                default_button=1,
            )
            dialog.choose(
                self,
                None,
                lambda alert, result: self._on_self_install(alert, result, path),
            )
            return

        message = _(
            "Update {version} downloaded to {path}. Close the program and install it."
        ).format(version=info.version, path=path)
        self._append_log(message)
        self._notify(_("Update downloaded"), message)

    def _on_self_install(self, dialog, result, path) -> None:
        try:
            choice = dialog.choose_finish(result)
        except GLib.Error:
            return
        if choice != 1:
            return

        kind = install_type()
        try:
            if kind == "appimage":
                current = Path(os.environ["APPIMAGE"])
                install_appimage(Path(path), current)
                restart_appimage(current)
            elif kind == "windows":
                script = write_windows_update_script(
                    Path(path),
                    Path(sys.executable).parent,
                    Path(sys.executable).name,
                )
                launch_windows_helper(script)
                application = self.get_application()
                if application is not None:
                    application.quit()
        except OSError as exc:
            self._append_log(
                _("warning: could not install the update: {message}").format(
                    message=exc
                )
            )

    def _set_close_to_tray(self, value: bool) -> None:
        self._close_to_tray = value
        self._save_state()

    def _set_save_login(self, value: bool) -> None:
        self._save_login = value
        self._save_state()

    def _set_auto_start(self, value: bool) -> None:
        self._auto_start = value
        self._save_state()

    def _set_notifications(self, value: bool) -> None:
        self._notifications = value
        self._save_state()

    def _set_default_mode(self, mode: str) -> None:
        self.mode_dropdown.set_selected(MODES.index(mode))
        self._save_state()

    def _on_close_request(self, _window) -> bool:
        if self._close_to_tray and self._tray is not None:
            self._save_state()
            self.hide()
            self._append_log(
                _("Window hidden - Steam Game Farmer keeps running in the tray.")
            )
            return True
        if self._running:
            self._stop_event.set()
            self.status_label.set_text(
                _("Stopping - close the window again when idling has stopped.")
            )
            return True
        self._save_state()
        self._image_loader.shutdown()
        return False


def main(argv: list[str] | None = None) -> int:
    if (Gtk.get_major_version(), Gtk.get_minor_version()) < (4, 10):
        print(
            "error: the GUI needs GTK 4.10 or newer "
            f"(found {Gtk.get_major_version()}.{Gtk.get_minor_version()}).",
            file=sys.stderr,
        )
        return 1

    parser = argparse.ArgumentParser(
        prog="steam-game-farmer-gui",
        description="GTK4 frontend for Steam Game Farmer.",
    )
    parser.add_argument("--config", type=Path, help="path to config.toml")
    parser.add_argument(
        "--lang",
        help="UI language, e.g. hu or en (default: system locale)",
    )
    args = parser.parse_args(argv)
    setup(args.lang)
    setup_logging()

    try:
        config, _config_path = load_config(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    app = Gtk.Application(application_id="io.github.steamgamefarmer")

    def on_activate(application: Gtk.Application) -> None:
        # A second launch is forwarded here by Gtk.Application - reuse the
        # existing window instead of opening another one.
        windows = application.get_windows()
        if windows:
            windows[0].present()
            return
        install_icons()
        install_css()
        window = IdleMasterWindow(application, config)
        window.setup_tray()
        window.present()

    app.connect("activate", on_activate)
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
