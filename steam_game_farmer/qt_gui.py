# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Qt frontend for Steam Game Farmer.

Runs easily on Windows (official PySide6 wheels) and on Linux. All Steam work
happens on a single worker thread; the UI only reacts to Qt signals.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import (
    Property,
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QObject,
    QPropertyAnimation,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
    QTextImageFormat,
)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSpinBox,
    QSystemTrayIcon,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import STEAM_CLIENT_USER_AGENT, __app_name__, __version__
from .badges import CommunityBadgeSource
from .blacklist import blacklist_file, load_blacklist, save_blacklist
from .capsules import capsule_url
from .config import Config, config_dir, load_config
from .console import Console, format_clock, format_duration
from .cookies import build_cookie_header
from .engine import IdleEngine
from .errors import ConfigError, CookieError
from .i18n import (
    _,
    available_languages,
    current_language,
    download_translation,
    fetch_translation_index,
    install_translation,
    language_name,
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
from .steam_client import SteamBackend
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
UPDATE_INTERVALS = {"startup": 0, "daily": 86400, "weekly": 604800}

DARK_THEME = """
QWidget { background-color: #1e1f22; color: #e6e6e6; }
QMainWindow, QDialog { background-color: #1e1f22; }
QGroupBox {
    border: 1px solid #3a3d42; border-radius: 8px;
    margin-top: 10px; padding-top: 6px;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QPushButton {
    background-color: #303236; border: 1px solid #43464b;
    border-radius: 6px; padding: 5px 12px;
}
QPushButton:hover { background-color: #3a3d42; }
QPushButton:pressed { background-color: #26282b; }
QPushButton:disabled { color: #777777; background-color: #2a2c2f; }
QPushButton:default { background-color: #2b5da8; border-color: #3a72c6; }
QPushButton:default:hover { background-color: #3568b8; }
QLineEdit, QSpinBox, QComboBox {
    background-color: #2a2c30; border: 1px solid #43464b;
    border-radius: 6px; padding: 4px 6px; selection-background-color: #2b5da8;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #3a72c6; }
QComboBox QAbstractItemView {
    background-color: #2a2c30; border: 1px solid #43464b;
    selection-background-color: #2b5da8;
}
QTabWidget::pane { border: 1px solid #3a3d42; border-radius: 8px; top: -1px; }
QTabBar::tab {
    background: #26282b; padding: 6px 14px;
    border-radius: 6px 6px 0 0; margin-right: 5px; margin-left: 5px;
}
QTabBar::tab:selected { background: #3a3d42; }
QTabBar::tab:hover { background: #33363a; }
QListWidget, QTextEdit, QTextBrowser {
    background-color: #26282b; border: 1px solid #3a3d42;
    border-radius: 6px; selection-background-color: #2b5da8;
}
QListWidget::item { padding: 3px; }
QListWidget::item:selected { background-color: #2b5da8; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #6a6d72; background-color: #2a2c30;
}
QCheckBox::indicator:checked { background-color: #2b5da8; border-color: #3a72c6; }
QMenu { background-color: #2a2c30; border: 1px solid #43464b; border-radius: 6px; }
QMenu::item { padding: 5px 18px; }
QMenu::item:selected { background-color: #2b5da8; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #4a4d52; border-radius: 5px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #5a5d62; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QSplitter::handle { background-color: #3a3d42; }
QToolTip { background-color: #2a2c30; color: #e6e6e6; border: 1px solid #43464b; }
QWidget#titleBar { background-color: #26282b; border-bottom: 1px solid #3a3d42; }
QPushButton#titleButton {
    background: transparent; border: none; border-radius: 4px;
    color: #c8c8c8; padding: 0;
}
QPushButton#titleButton:hover { background-color: #3a3d42; }
QPushButton#titleButton#closeButton:hover { background-color: #c01c28; color: white; }
"""

TECH_ICON_DIR = Path(__file__).resolve().parent / "data" / "icons" / "tech"

ICON_PATH = (
    Path(__file__).resolve().parent
    / "data"
    / "icons"
    / "hicolor"
    / "512x512"
    / "apps"
    / "steam-game-farmer.png"
)


class CoverDownloader(QObject):
    """Downloads cover images with Qt's network stack and caches them."""

    ready = Signal(str, QPixmap)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._manager = QNetworkAccessManager(self)
        self._cache: dict[str, QPixmap] = {}
        self._pending: set[str] = set()

    def request(self, url: str) -> QPixmap | None:
        if not url:
            return None
        if url in self._cache:
            return self._cache[url]
        if url not in self._pending:
            self._pending.add(url)
            reply = self._manager.get(QNetworkRequest(QUrl(url)))
            reply.setProperty("cover_url", url)
            reply.finished.connect(lambda reply=reply: self._on_finished(reply))
        return None

    def _on_finished(self, reply) -> None:
        url = reply.property("cover_url")
        self._pending.discard(url)
        if reply.error() == QNetworkReply.NetworkError.NoError:
            pixmap = QPixmap()
            if pixmap.loadFromData(bytes(reply.readAll())):
                self._cache[url] = pixmap
                self.ready.emit(url, pixmap)
        reply.deleteLater()


class CapsuleCard(QWidget):
    """A game capsule with an animated border colour."""

    clicked = Signal(int)

    COLORS: ClassVar[dict[str, QColor]] = {
        "waiting": QColor("#e5a50a"),
        "farming": QColor("#2ec27e"),
        "blacklisted": QColor("#e01b24"),
        "boosted": QColor("#1c71d8"),
    }

    def __init__(self, badge: Badge) -> None:
        super().__init__()
        self.badge = badge
        self._state = "waiting"
        self._color = QColor(self.COLORS["waiting"])
        self._animation = None
        self.setFixedWidth(200)
        self.setToolTip(badge.display_name)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 9, 9, 9)
        layout.setSpacing(4)

        self.cover = QLabel(_("No cover"))
        self.cover.setFixedSize(184, 86)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.cover)

        name = QLabel(badge.display_name)
        metrics = name.fontMetrics()
        name.setText(
            metrics.elidedText(
                badge.display_name, Qt.TextElideMode.ElideRight, 184
            )
        )
        layout.addWidget(name)

        footer = QHBoxLayout()
        self.drops = QLabel(_drops_text(badge))
        app_label = QLabel(str(badge.app_id))
        footer.addWidget(self.drops)
        footer.addStretch(1)
        footer.addWidget(app_label)
        layout.addLayout(footer)

    def set_cover(self, pixmap: QPixmap) -> None:
        self.cover.setPixmap(
            pixmap.scaled(
                184,
                86,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def update_badge(self, badge: Badge) -> None:
        self.drops.setText(_drops_text(badge))

    def get_border_color(self) -> QColor:
        return self._color

    def set_border_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.update()

    borderColor = Property(QColor, get_border_color, set_border_color)

    def set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        animation = QPropertyAnimation(self, b"borderColor", self)
        animation.setDuration(1500)
        animation.setStartValue(self._color)
        animation.setEndValue(self.COLORS[state])
        animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        self._animation = animation

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.badge.app_id)
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self._color, 2))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)


def _drops_text(badge: Badge) -> str:
    if badge.drops_remaining == 0:
        return _("done")
    if badge.drops_remaining < 0:
        return _("? drops")
    if badge.drops_remaining == 1:
        return _("1 drop")
    return _("{count} drops").format(count=badge.drops_remaining)


class WrapBox(QWidget):
    """A wrapping grid of fixed-width cards."""

    CARD_WIDTH = 208

    def __init__(self) -> None:
        super().__init__()
        self._grid = QGridLayout(self)
        self._grid.setSpacing(8)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._items: list[QWidget] = []
        self._columns = 0

    def clear(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self._items.clear()
        self._columns = 0

    def add(self, widget: QWidget) -> None:
        self._items.append(widget)
        self._relayout(force=True)

    def remove(self, widget: QWidget) -> None:
        if widget not in self._items:
            return
        self._items.remove(widget)
        self._grid.removeWidget(widget)
        widget.setParent(None)
        self._relayout(force=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self, force: bool = False) -> None:
        columns = max(1, self.width() // self.CARD_WIDTH)
        if columns == self._columns and not force:
            return
        self._columns = columns
        for index, widget in enumerate(self._items):
            self._grid.removeWidget(widget)
            self._grid.addWidget(
                widget,
                index // columns,
                index % columns,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )


class BlinkWidget(QLabel):
    """A widget whose colour fades in and out - Qt supports real animations."""

    def __init__(self, template: str, width: int, height: int) -> None:
        super().__init__()
        self._template = template
        self._color = QColor("#1c71d8")
        self._animation = None
        self.setFixedSize(width, height)
        self._apply()

    def get_color(self) -> QColor:
        return self._color

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self._apply()

    color = Property(QColor, get_color, set_color)

    def _apply(self) -> None:
        color = self._color
        self.setStyleSheet(
            self._template.format(
                r=color.red(), g=color.green(), b=color.blue(), a=color.alpha()
            )
        )

    def set_state(self, color_hex: str) -> None:
        if self._animation is not None:
            self._animation.stop()
        base = QColor(color_hex)
        faded = QColor(base)
        faded.setAlpha(70)

        self.set_color(base)
        animation = QPropertyAnimation(self, b"color", self)
        animation.setDuration(2600)
        animation.setStartValue(base)
        animation.setKeyValueAt(0.5, faded)
        animation.setEndValue(base)
        animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        animation.setLoopCount(-1)
        animation.start()
        self._animation = animation


ACTIVITY_COLORS = {
    "idling": "#2ec27e",
    "reading": "#e5a50a",
    "stopped": "#e01b24",
    "blocked": "#e01b24",
    "idle": "#1c71d8",
}


class EdgeResizeFilter(QObject):
    """Lets a frameless window be resized by dragging its edges."""

    MARGIN = 6

    def __init__(self, window) -> None:
        super().__init__(window)
        self._window = window

    def eventFilter(self, obj, event) -> bool:
        if not isinstance(obj, QWidget) or obj.window() is not self._window:
            return False
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        ):
            position = obj.mapTo(self._window, event.position().toPoint())
            edges = self._edges_at(position)
            handle = self._window.windowHandle()
            if edges and handle is not None:
                handle.startSystemResize(edges)
        return False

    def _edges_at(self, position) -> Qt.Edge:
        edges = Qt.Edge(0)
        if position.x() <= self.MARGIN:
            edges |= Qt.Edge.LeftEdge
        if position.x() >= self._window.width() - self.MARGIN:
            edges |= Qt.Edge.RightEdge
        if position.y() <= self.MARGIN:
            edges |= Qt.Edge.TopEdge
        if position.y() >= self._window.height() - self.MARGIN:
            edges |= Qt.Edge.BottomEdge
        return edges


class TitleBar(QWidget):
    """A frameless window's own title bar with minimise/maximise/close."""

    def __init__(self, window) -> None:
        super().__init__()
        self._window = window
        self.setObjectName("titleBar")
        self.setFixedHeight(34)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 4, 0)
        layout.setSpacing(4)

        icon = QLabel()
        icon.setPixmap(QIcon(str(ICON_PATH)).pixmap(18, 18))
        title = QLabel(__app_name__)
        title.setStyleSheet("font-weight: bold;")
        layout.addWidget(icon)
        layout.addWidget(title)
        layout.addStretch(1)

        for label, slot, name in (
            ("\u2013", self._minimise, "titleButton"),
            ("\u25a1", self._toggle_maximise, "titleButton"),
            ("\u2715", self._close, "closeButton"),
        ):
            button = QPushButton(label)
            button.setObjectName(name)
            button.setProperty("class", "titleButton")
            button.setFixedSize(30, 24)
            button.clicked.connect(slot)
            layout.addWidget(button)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None:
                handle.startSystemMove()

    def mouseDoubleClickEvent(self, _event) -> None:
        self._toggle_maximise()

    def _minimise(self) -> None:
        self._window.showMinimized()

    def _toggle_maximise(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def _close(self) -> None:
        self._window.close()


class Bridge(QObject):
    """Signals from the Steam worker thread to the UI thread."""

    log = Signal(str)
    login_done = Signal(bool, str, object)
    load_done = Signal(object, object, object)
    load_failed = Signal(str)
    countdown = Signal(float)
    idle_done = Signal(object, object)
    avatar = Signal(object)
    guard_code_needed = Signal(bool, bool)
    logout_done = Signal()
    translations = Signal(object)
    translation_installed = Signal(str)
    update_available = Signal(object)
    update_downloaded = Signal(object)


class QtConsole(Console):
    """Console whose output is forwarded to the Qt log view."""

    def __init__(self, bridge: Bridge) -> None:
        super().__init__(color=False)
        self._bridge = bridge

    def line(self, text: str = "") -> None:
        self._bridge.log.emit(text)


class SteamWorker(QThread):
    """Runs every Steam call on a single, long-lived thread."""

    def __init__(self, bridge: Bridge) -> None:
        super().__init__()
        self.bridge = bridge
        self.backend: SteamBackend | None = None
        self._queue: queue.Queue = queue.Queue()

    def submit(self, job) -> None:
        self._queue.put(job)

    def run(self) -> None:
        while True:
            if self.backend is not None:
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
                except Exception as exc:  # noqa: BLE001 - reported in the GUI
                    self.bridge.log.emit(f"error: {exc}")


class MainWindow(QMainWindow):
    def __init__(self, config: Config) -> None:
        super().__init__()
        self._config = config
        self._state = load_json(state_file())
        self._badges: list[Badge] = []
        self._owned_games: dict[int, str] = {}
        self._source: CommunityBadgeSource | None = None
        self._blacklist: set[int] = load_blacklist(blacklist_file()) | set(
            config.blacklist
        )
        self._profile: Profile | None = None
        self._running = False
        self._farmer_active = False
        self._busy = False
        self._stop_event = threading.Event()
        self._check_now_event = threading.Event()
        self._guard_event = threading.Event()
        self._guard_code: str | None = None
        self._guard_cancelled = False
        self._countdown_text = ""
        self._single_target: int | None = None
        self._now_url: str | None = None
        self._activity_current: tuple[str | None, str | None] = (None, None)
        self._activity_base: tuple[str, str] = (_("Ready."), "idle")
        self._active_badges: list[Badge] = []
        self._tray = None
        self._close_to_tray = bool(self._state.get("close_to_tray", False))
        self._auto_start = bool(self._state.get("auto_start", False))
        self._last_update_check = float(self._state.get("last_update_check") or 0)
        self._update_check_running = False
        self._quitting = False
        self._close_when_stopped = False
        self._notifications = bool(self._state.get("notifications", False))

        self._bridge = Bridge()
        self._console = QtConsole(self._bridge)
        self._worker = SteamWorker(self._bridge)
        self._worker.start()
        self._resize_filter = EdgeResizeFilter(self)
        QApplication.instance().installEventFilter(self._resize_filter)

        self.setWindowTitle(__app_name__)
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        )
        self.resize(
            int(self._state.get("width") or 980),
            int(self._state.get("height") or 760),
        )
        self._build_ui()
        self._connect_bridge()
        self._load_state_into_ui()
        self._update_buttons()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(1000)

        QTimer.singleShot(0, self._try_saved_login)
        QTimer.singleShot(0, self._maybe_check_updates)

        self._append_log(
            _("Steam Game Farmer {version} ready.").format(version=__version__)
        )
        self._append_log(_("Log file: {path}").format(path=log_file_path()))

    # -- UI ------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(6, 0, 6, 6)
        root.setSpacing(6)
        self.setCentralWidget(central)
        root.addWidget(TitleBar(self))

        toolbar = QHBoxLayout()
        self.start_button = QPushButton(_("Start farming"))
        self.stop_button = QPushButton(_("Stop"))
        self.reload_button = QPushButton(_("Reload games"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(list(MODES))
        toolbar.addWidget(self.start_button)
        toolbar.addWidget(self.stop_button)
        toolbar.addWidget(self.reload_button)
        toolbar.addStretch(1)
        toolbar.addWidget(QLabel(_("Mode")))
        toolbar.addWidget(self.mode_combo)
        root.addLayout(toolbar)

        self.account_box = QGroupBox()
        account_layout = QVBoxLayout(self.account_box)
        self.login_grid_host = QWidget()
        login_layout = QVBoxLayout(self.login_grid_host)
        login_layout.setContentsMargins(0, 0, 0, 0)

        self.login_tabs = QTabWidget()
        login_layout.addWidget(self.login_tabs)

        password_page = QWidget()
        password_grid = QGridLayout(password_page)
        self.username_entry = QLineEdit()
        self.username_entry.setPlaceholderText(_("Steam username"))
        self.password_entry = QLineEdit()
        self.password_entry.setPlaceholderText(_("Steam password"))
        self.password_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_button = QPushButton(_("Log in"))
        password_grid.addWidget(QLabel(_("Username")), 0, 0)
        password_grid.addWidget(self.username_entry, 0, 1)
        password_grid.addWidget(self.login_button, 0, 2, 2, 1)
        password_grid.addWidget(QLabel(_("Password")), 1, 0)
        password_grid.addWidget(self.password_entry, 1, 1)
        self.login_tabs.addTab(password_page, _("Password"))

        cookie_page = QWidget()
        cookie_grid = QGridLayout(cookie_page)
        self.steam_login_entry = QLineEdit()
        self.steam_login_entry.setPlaceholderText(_("steamLoginSecure value"))
        self.steam_login_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.sessionid_entry = QLineEdit()
        self.sessionid_entry.setPlaceholderText(_("sessionid value"))
        self.sessionid_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.cookie_login_button = QPushButton(_("Log in with cookies"))
        cookie_grid.addWidget(QLabel("steamLoginSecure"), 0, 0)
        cookie_grid.addWidget(self.steam_login_entry, 0, 1)
        cookie_grid.addWidget(QLabel("sessionid"), 1, 0)
        cookie_grid.addWidget(self.sessionid_entry, 1, 1)
        cookie_grid.addWidget(self.cookie_login_button, 2, 1)
        self.login_tabs.addTab(cookie_page, _("Browser cookies"))

        self.status_row = QHBoxLayout()
        self.account_status = QLabel(_("Not logged in"))
        self.show_password_check = QCheckBox(_("Show password"))
        self.show_password_check.toggled.connect(
            lambda checked: self.password_entry.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        self.show_cookies_check = QCheckBox(_("Show browser cookies"))
        self.show_cookies_check.toggled.connect(
            lambda checked: self._set_cookies_visible(checked)
        )
        self.show_cookies_check.setVisible(False)
        self.options_button = QPushButton("⚙")
        self.options_button.setToolTip(_("Settings"))
        self.options_button.setMenu(self._build_options_menu())
        self.status_row.addWidget(self.account_status, 1)
        self.status_row.addWidget(self.show_password_check)
        self.status_row.addWidget(self.show_cookies_check)
        self.status_row.addWidget(self.options_button)
        login_layout.addLayout(self.status_row)
        self.login_tabs.currentChanged.connect(self._on_login_tab_changed)

        account_layout.addWidget(self.login_grid_host)

        self.profile_widget = QWidget()
        profile_layout = QHBoxLayout(self.profile_widget)
        profile_layout.setContentsMargins(0, 0, 0, 0)
        self.avatar_label = BlinkWidget(
            "border: 3px solid rgba({r},{g},{b},{a}); border-radius: 12px;",
            72,
            72,
        )
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        profile_layout.addWidget(self.avatar_label)
        profile_info = QVBoxLayout()
        self.alias_label = QLabel("")
        self.alias_label.setStyleSheet("font-weight: bold; font-size: 16px;")
        self.stats_label = QLabel("")
        profile_info.addWidget(self.alias_label)
        profile_info.addWidget(self.stats_label)
        profile_layout.addLayout(profile_info)

        # The game currently being farmed (between the user info and the
        # logout button), like the Linux GUI.
        self.now_widget = QWidget()
        now_layout = QHBoxLayout(self.now_widget)
        now_layout.setContentsMargins(0, 0, 0, 0)
        self.now_cover = QLabel()
        self.now_cover.setFixedSize(138, 64)
        self.now_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.now_cover.setStyleSheet(
            "border: 2px solid #2ec27e; border-radius: 6px;"
        )
        now_info = QVBoxLayout()
        self.now_name = QLabel("")
        self.now_appid = QLabel("")
        self.now_appid.setStyleSheet("color: #999999;")
        now_info.addWidget(self.now_name)
        now_info.addWidget(self.now_appid)
        now_layout.addWidget(self.now_cover)
        now_layout.addLayout(now_info)
        self.now_widget.setVisible(False)
        profile_layout.addWidget(self.now_widget)
        profile_layout.addStretch(1)

        profile_side = QVBoxLayout()
        self.logout_button = QPushButton(_("Log out"))
        self.profile_options_button = QToolButton()
        self.profile_options_button.setText("\u2699")
        self.profile_options_button.setToolTip(_("Settings"))
        self.profile_options_button.setMenu(self._build_options_menu())
        self.profile_options_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        profile_side.addWidget(self.logout_button)
        profile_side.addWidget(self.profile_options_button)
        profile_layout.addLayout(profile_side)
        self.profile_widget.setVisible(False)
        account_layout.addWidget(self.profile_widget)
        root.addWidget(self.account_box)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # Games tab
        games_page = QWidget()
        games_layout = QVBoxLayout(games_page)
        self.list_search = QLineEdit()
        self.list_search.setPlaceholderText(_("Filter games"))
        self.list_search.setClearButtonEnabled(True)
        games_layout.addWidget(self.list_search)
        self.games_list = QListWidget()
        self.games_list.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )
        self.games_list.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.games_list.customContextMenuRequested.connect(
            self._on_games_menu_requested
        )
        games_layout.addWidget(self.games_list, 1)
        self.tick_all_button = QPushButton(_("Tick all"))
        games_layout.addWidget(self.tick_all_button)
        self.tabs.addTab(games_page, _("List"))

        # Capsule view
        self._covers = CoverDownloader(self)
        self._covers.ready.connect(self._on_cover_ready)
        self._capsule_cards: dict[int, CapsuleCard] = {}
        self._blacklist_cards: dict[int, CapsuleCard] = {}
        self.capsules_box = WrapBox()
        capsules_scroll = QScrollArea()
        capsules_scroll.setWidgetResizable(True)
        capsules_scroll.setWidget(self.capsules_box)
        self.tabs.addTab(capsules_scroll, _("Capsules"))

        # Boost tab
        boost_page = QWidget()
        boost_layout = QVBoxLayout(boost_page)
        self.farmer_search = QLineEdit()
        self.farmer_search.setPlaceholderText(
            _("Search game name or enter an app id")
        )
        boost_layout.addWidget(self.farmer_search)
        self.boost_box = WrapBox()
        self.boost_scroll = QScrollArea()
        self.boost_scroll.setWidgetResizable(True)
        self.boost_scroll.setWidget(self.boost_box)
        self.boost_scroll.setFixedHeight(140)
        self.boost_scroll.setVisible(False)
        boost_layout.addWidget(self.boost_scroll)
        self._boost_cards: dict[int, CapsuleCard] = {}

        self.farmer_list = QListWidget()
        boost_layout.addWidget(self.farmer_list, 1)
        boost_options = QHBoxLayout()
        self.farmer_indefinite = QCheckBox(_("Idle indefinitely"))
        self.farmer_indefinite.setChecked(True)
        self.farmer_minutes = QSpinBox()
        self.farmer_minutes.setRange(1, 24 * 60)
        self.farmer_minutes.setValue(60)
        self.farmer_minutes.setEnabled(False)
        self.farmer_start_button = QPushButton(_("Start idling"))
        boost_options.addWidget(self.farmer_indefinite)
        boost_options.addWidget(QLabel(_("Stop after")))
        boost_options.addWidget(self.farmer_minutes)
        boost_options.addWidget(QLabel(_("minutes")))
        boost_options.addWidget(self.farmer_start_button)
        boost_options.addStretch(1)
        boost_options.addWidget(
            QLabel(_("Up to {count} games").format(count=FARMER_MAX_GAMES))
        )
        boost_layout.addLayout(boost_options)
        self.tabs.addTab(boost_page, _("Game time boost"))

        # Blacklist tab
        blacklist_page = QWidget()
        blacklist_layout = QVBoxLayout(blacklist_page)
        blacklist_layout.addWidget(
            QLabel(
                _(
                    "Blacklisted games are ignored everywhere. "
                    "Right-click a game to remove it from the blacklist."
                )
            )
        )
        self.blacklist_box = WrapBox()
        blacklist_scroll = QScrollArea()
        blacklist_scroll.setWidgetResizable(True)
        blacklist_scroll.setWidget(self.blacklist_box)
        blacklist_layout.addWidget(blacklist_scroll, 1)
        self.tabs.addTab(blacklist_page, _("Blacklist"))

        log_box = QGroupBox(_("Log"))
        log_layout = QVBoxLayout(log_box)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        log_layout.addWidget(self.log_view)
        root.addWidget(log_box)

        bottom = QHBoxLayout()
        self.activity_dot = BlinkWidget(
            "background-color: rgba({r},{g},{b},{a}); border-radius: 6px;",
            12,
            12,
        )
        bottom.addWidget(self.activity_dot)
        self.activity_label = QLabel(_("Ready."))
        self.countdown_label = QLabel("")
        self.check_now_button = QPushButton(_("Check now"))
        bottom.addWidget(self.activity_label, 1)
        bottom.addWidget(self.check_now_button)
        bottom.addWidget(self.countdown_label)
        bottom.addWidget(QSizeGrip(self))
        root.addLayout(bottom)

        # connections
        self.start_button.clicked.connect(self._on_start_clicked)
        self.stop_button.clicked.connect(self._on_stop_clicked)
        self.reload_button.clicked.connect(self._on_reload_clicked)
        self.login_button.clicked.connect(self._on_login_clicked)
        self.cookie_login_button.clicked.connect(self._on_cookie_login_clicked)
        self.logout_button.clicked.connect(self._on_logout_clicked)
        self.check_now_button.clicked.connect(self._on_check_now_clicked)
        self.tick_all_button.clicked.connect(self._on_tick_all_clicked)
        self.farmer_start_button.clicked.connect(self._on_farmer_start_clicked)
        self.farmer_indefinite.toggled.connect(
            lambda checked: self.farmer_minutes.setEnabled(not checked)
        )
        self.list_search.textChanged.connect(self._on_list_search_changed)
        self.farmer_search.textChanged.connect(self._on_farmer_search_changed)
        self.farmer_list.itemChanged.connect(self._on_farmer_item_changed)

    def _build_options_menu(self) -> QMenu:
        menu = QMenu(self)

        language_menu = menu.addMenu(_("Language"))
        self._language_actions = {}
        codes = list(dict.fromkeys(["en", *available_languages()]))
        for code in codes:
            action = QAction(language_name(code), self)
            action.setCheckable(True)
            action.setChecked(code == current_language())
            action.triggered.connect(lambda _checked, lang=code: self._change_language(lang))
            language_menu.addAction(action)
            self._language_actions[code] = action
        language_menu.addSeparator()
        more_action = QAction(_("More..."), self)
        more_action.triggered.connect(self._show_translation_browser)
        language_menu.addAction(more_action)

        menu.addSeparator()
        options_action = QAction(_("Options"), self)
        options_action.triggered.connect(self._show_options)
        menu.addAction(options_action)
        manual_action = QAction(_("Manual"), self)
        manual_action.triggered.connect(self._show_manual)
        menu.addAction(manual_action)
        statistics_action = QAction(_("Statistics"), self)
        statistics_action.triggered.connect(self._show_statistics)
        menu.addAction(statistics_action)
        about_action = QAction(_("About"), self)
        about_action.triggered.connect(self._show_about)
        menu.addAction(about_action)
        return menu

    def _load_state_into_ui(self) -> None:
        self.username_entry.setText(self._config.username)
        mode = self._state.get("mode")
        if mode in MODES:
            self.mode_combo.setCurrentText(mode)

    def _connect_bridge(self) -> None:
        self._bridge.log.connect(self._append_log)
        self._bridge.login_done.connect(self._on_login_done)
        self._bridge.load_done.connect(self._on_load_done)
        self._bridge.load_failed.connect(self._on_load_failed)
        self._bridge.countdown.connect(self._on_countdown)
        self._bridge.idle_done.connect(self._on_idle_done)
        self._bridge.avatar.connect(self._on_avatar)
        self._bridge.guard_code_needed.connect(self._on_guard_code_needed)
        self._bridge.logout_done.connect(self._logout_done)
        self._bridge.translations.connect(self._on_translations_fetched)
        self._bridge.translation_installed.connect(self._on_translation_installed)
        self._bridge.update_available.connect(self._on_update_available)
        self._bridge.update_downloaded.connect(self._on_update_downloaded)

    # -- helpers ---------------------------------------------------------

    def _append_log(self, text: str) -> None:
        self.log_view.append(text)

    def _set_activity(
        self, text: str, kind: str = "idle", remember: bool = True
    ) -> None:
        if remember:
            self._activity_base = (text, kind)
        if (text, kind) == self._activity_current:
            return
        self._activity_current = (text, kind)
        self.activity_label.setText(text)
        color = ACTIVITY_COLORS.get(kind, ACTIVITY_COLORS["idle"])
        self.activity_dot.set_state(color)
        self.avatar_label.set_state(color)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._update_buttons()

    def _update_buttons(self) -> None:
        logged_in = self._worker.backend is not None
        idle_free = not self._busy and not self._running
        self.login_button.setEnabled(idle_free)
        self.cookie_login_button.setEnabled(idle_free)
        self.reload_button.setEnabled(logged_in and idle_free)
        self.start_button.setEnabled(logged_in and bool(self._badges) and idle_free)
        self.stop_button.setEnabled(self._running and not self._farmer_active)
        self.check_now_button.setEnabled(self._running)
        self.mode_combo.setEnabled(not self._running)
        self.logout_button.setEnabled(not self._busy and not self._running)
        if self._running and self._farmer_active:
            self.farmer_start_button.setText(_("Stop"))
            self.farmer_start_button.setEnabled(True)
        else:
            self.farmer_start_button.setText(_("Start idling"))
            self.farmer_start_button.setEnabled(logged_in and idle_free)

    # -- login -----------------------------------------------------------

    def _ask_guard_code(self, is_2fa: bool, mismatch: bool) -> str:
        self._guard_event.clear()
        self._guard_code = None
        self._guard_cancelled = False
        self._bridge.guard_code_needed.emit(is_2fa, mismatch)
        self._guard_event.wait()
        if self._guard_cancelled or self._guard_code is None:
            raise RuntimeError(_("Steam Guard entry cancelled."))
        return self._guard_code

    def _on_guard_code_needed(self, is_2fa: bool, mismatch: bool) -> None:
        title = _("Steam Guard mobile code") if is_2fa else _("Steam Guard email code")
        if mismatch:
            title = _("{prompt} (the previous code was wrong)").format(prompt=title)
        code, ok = QInputDialog.getText(self, title, _("Steam Guard code"))
        if ok and code.strip():
            self._guard_code = code.strip()
        else:
            self._guard_cancelled = True
        self._guard_event.set()

    def _on_login_clicked(self) -> None:
        if self._busy or self._running:
            return
        username = self.username_entry.text().strip()
        if not username:
            self._append_log(_("warning: enter your Steam username first."))
            return
        self._set_busy(True)
        self.account_status.setText(_("Logging in..."))
        self._append_log(
            _("Logging in as {username}...").format(username=username)
        )
        password = self.password_entry.text()
        self._worker.submit(lambda: self._login_job(username, password))

    def _login_job(self, username: str, password: str) -> None:
        backend = SteamBackend(
            config_dir(),
            self._console,
            code_provider=self._ask_guard_code,
            resume_delay=self._config.resume_delay,
            save_token=bool(self._state.get("save_login", False)),
        )
        self._worker.backend = backend
        try:
            backend.login(username, password)
            if self._config.invisible:
                backend.set_invisible()
            profile = self._fetch_profile_safely(backend)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            self._worker.backend = None
            self._bridge.login_done.emit(False, str(exc), None)
        else:
            self._bridge.login_done.emit(True, "", profile)

    def _on_cookie_login_clicked(self) -> None:
        if self._busy or self._running:
            return
        try:
            cookie_text = build_cookie_header(
                self.steam_login_entry.text(), self.sessionid_entry.text()
            )
        except CookieError as exc:
            self._append_log(_("warning: {message}").format(message=exc))
            return
        self._set_busy(True)
        self.account_status.setText(_("Logging in with cookies..."))
        self._append_log(_("Logging in with browser cookies..."))
        self._worker.submit(lambda: self._cookie_login_job(cookie_text))

    def _cookie_login_job(self, cookie_text: str) -> None:
        backend = SteamBackend(
            config_dir(),
            self._console,
            code_provider=self._ask_guard_code,
            resume_delay=self._config.resume_delay,
        )
        self._worker.backend = backend
        try:
            backend.login_with_cookies(cookie_text)
            if self._config.invisible:
                backend.set_invisible()
            profile = self._fetch_profile_safely(backend)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            self._worker.backend = None
            self._bridge.login_done.emit(False, str(exc), None)
        else:
            self._bridge.login_done.emit(True, "", profile)

    def _fetch_profile_safely(self, backend: SteamBackend) -> Profile:
        steam_id = backend.steam_id
        if not steam_id:
            return Profile(alias=backend.client.username or "", avatar_url="")
        try:
            profile = fetch_profile(backend.web_session(), steam_id)
        except Exception as exc:  # noqa: BLE001 - profile info is optional
            cached = self._state.get("profile") or {}
            if cached.get("alias") or cached.get("avatar_url"):
                self._console.line(
                    _(
                        "warning: could not load the Steam profile ({message}), "
                        "using the saved data."
                    ).format(message=exc)
                )
                return Profile(
                    alias=cached.get("alias", ""),
                    avatar_url=cached.get("avatar_url", ""),
                )
            self._console.line(
                _("warning: could not load the Steam profile: {message}").format(
                    message=exc
                )
            )
            return Profile(alias=backend.client.username or "", avatar_url="")
        self._state["profile"] = {
            "alias": profile.alias,
            "avatar_url": profile.avatar_url,
        }
        return profile

    def _on_login_done(self, ok: bool, message: str, profile) -> None:
        self._set_busy(False)
        if not ok:
            self.account_status.setText(_("Login failed"))
            self._append_log(_("error: {message}").format(message=message))
            return

        self.password_entry.setText("")
        self.steam_login_entry.setText("")
        self.sessionid_entry.setText("")
        self._append_log(_("Logged in to Steam."))
        self._show_profile(profile)
        self._on_reload_clicked()

    def _show_profile(self, profile: Profile | None) -> None:
        self._profile = profile
        alias = profile.alias if profile else ""
        if not alias and self._worker.backend is not None:
            alias = self._worker.backend.client.username or ""
        self.alias_label.setText(alias or _("Steam user"))
        self.login_grid_host.setVisible(False)
        self.profile_widget.setVisible(True)
        if profile is not None and profile.avatar_url:
            self._worker.submit(lambda: self._fetch_avatar_job(profile.avatar_url))
        self._update_profile_stats()

    def _fetch_avatar_job(self, url: str) -> None:
        import requests

        try:
            response = requests.get(
                url, timeout=20, headers={"User-Agent": STEAM_CLIENT_USER_AGENT}
            )
        except requests.RequestException as exc:
            self._console.line(
                _("warning: could not load the avatar: {message}").format(
                    message=exc
                )
            )
            return
        if response.status_code == 200 and response.content:
            self._bridge.avatar.emit(response.content)
        else:
            self._console.line(
                _("warning: could not load the avatar (HTTP {status}).").format(
                    status=response.status_code
                )
            )

    def _on_avatar(self, data) -> None:
        pixmap = QPixmap()
        if data and pixmap.loadFromData(data):
            self.avatar_label.setPixmap(
                pixmap.scaled(
                    60,
                    60,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            self._append_log(_("warning: the avatar could not be displayed."))

    def _update_profile_stats(self) -> None:
        drops = sum(max(badge.drops_remaining, 0) for badge in self._badges)
        games = sum(1 for badge in self._badges if badge.drops_remaining > 0)
        self.stats_label.setText(
            _("Cards remaining: {cards}   Games remaining: {games}").format(
                cards=drops, games=games
            )
        )

    # -- loading games -----------------------------------------------------

    def _on_reload_clicked(self) -> None:
        if self._worker.backend is None or self._busy or self._running:
            return
        self._set_busy(True)
        self._set_activity(_("Reading badge pages..."), "reading")
        self._worker.submit(self._load_job)

    def _load_job(self) -> None:
        try:
            source = CommunityBadgeSource(self._worker.backend.web_session())
            badges = source.list_badges()
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            self._bridge.load_failed.emit(str(exc))
            return

        owned: dict[int, str] = {}
        try:
            steam_id = self._worker.backend.steam_id
            if steam_id:
                owned = fetch_owned_games(
                    self._worker.backend.web_session(), steam_id
                )
        except Exception as exc:  # noqa: BLE001 - the badge list still works
            self._console.line(
                _("warning: could not load your full game list: {message}").format(
                    message=exc
                )
            )
        self._bridge.load_done.emit(source, badges, owned)

    def _on_load_done(self, source, badges, owned) -> None:
        self._source = source
        self._badges = badges
        self._owned_games = owned or {}
        self._set_busy(False)
        self._populate_games()
        self._populate_capsules()
        self._populate_farmer()
        self._populate_blacklist()
        self._update_profile_stats()
        self._set_activity(
            _("{count} game(s) loaded.").format(
                count=len(self._owned_games) or len(badges)
            ),
            "idle",
        )
        self._console.inventory(badges)
        if self._auto_start and not self._running:
            self._on_start_clicked()

    def _on_load_failed(self, message: str) -> None:
        self._set_busy(False)
        self._set_activity(_("Could not load games."), "stopped")
        self._append_log(_("error: {message}").format(message=message))

    def _on_games_menu_requested(self, point) -> None:
        item = self.games_list.itemAt(point)
        if item is None:
            return
        app_id = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        if app_id in self._blacklist:
            action = menu.addAction(_("Remove from the blacklist"))
            action.triggered.connect(
                lambda: self._set_blacklist(app_id, False)
            )
        else:
            action = menu.addAction(_("Add to blacklist"))
            action.triggered.connect(lambda: self._set_blacklist(app_id, True))
        menu.popup(self.games_list.viewport().mapToGlobal(point))

    def _set_blacklist(self, app_id: int, blacklisted: bool) -> None:
        if blacklisted:
            self._blacklist.add(app_id)
        else:
            self._blacklist.discard(app_id)
        self._config.blacklist = sorted(self._blacklist)
        save_blacklist(blacklist_file(), self._blacklist)
        if self._running:
            self._check_now_event.set()
        self._populate_games()
        self._populate_capsules()
        self._populate_farmer()
        self._populate_blacklist()

    def _populate_games(self) -> None:
        previous = {
            item.data(Qt.ItemDataRole.UserRole): item.checkState()
            for index in range(self.games_list.count())
            if (item := self.games_list.item(index)) is not None
        }
        self.games_list.clear()
        for badge in sorted(
            (b for b in self._badges if b.drops_remaining != 0),
            key=lambda b: (-b.drops_remaining, b.display_name.lower()),
        ):
            item = QListWidgetItem(
                f"{badge.display_name}  -  {badge.drops_remaining} drop(s)  [{badge.app_id}]"
            )
            item.setData(Qt.ItemDataRole.UserRole, badge.app_id)
            if badge.app_id in self._blacklist:
                item.setForeground(Qt.GlobalColor.gray)
                item.setToolTip(_("Blacklisted - not farmed"))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            if badge.app_id in previous:
                state = previous[badge.app_id]
            elif badge.app_id in self._blacklist:
                state = Qt.CheckState.Unchecked
            else:
                state = Qt.CheckState.Checked
            item.setCheckState(state)
            self.games_list.addItem(item)
        self._on_list_search_changed(self.list_search.text())
        self._update_tick_all_label()

    def _populate_capsules(self) -> None:
        self.capsules_box.clear()
        self._capsule_cards.clear()
        for badge in sorted(
            (b for b in self._badges if b.drops_remaining != 0),
            key=lambda b: (-b.drops_remaining, b.display_name.lower()),
        ):
            card = CapsuleCard(badge)
            card.setContextMenuPolicy(
                Qt.ContextMenuPolicy.CustomContextMenu
            )
            card.customContextMenuRequested.connect(
                lambda point, card=card: self._on_capsule_menu_requested(
                    card, point
                )
            )
            card.setToolTip(_("Click to idle this game (single mode)"))
            card.clicked.connect(self._on_capsule_clicked)
            self.capsules_box.add(card)
            self._capsule_cards[badge.app_id] = card
            pixmap = self._covers.request(capsule_url(badge.app_id))
            if pixmap is not None:
                card.set_cover(pixmap)
        self._sync_capsules()

    def _on_capsule_menu_requested(self, card, point) -> None:
        app_id = card.badge.app_id
        menu = QMenu(self)

        farm = menu.addAction(_("Farm now"))
        farm.setEnabled(
            self._running and self.mode_combo.currentText() == "single"
        )
        farm.triggered.connect(lambda: self._target_game(app_id))

        if app_id in self._blacklist:
            action = menu.addAction(_("Remove from the blacklist"))
            action.triggered.connect(lambda: self._set_blacklist(app_id, False))
        else:
            action = menu.addAction(_("Add to blacklist"))
            action.triggered.connect(lambda: self._set_blacklist(app_id, True))

        open_page = menu.addAction(_("Open badge page"))
        open_page.triggered.connect(
            lambda: QDesktopServices.openUrl(
                QUrl(f"https://steamcommunity.com/my/gamecards/{app_id}")
            )
        )
        menu.popup(card.mapToGlobal(point))

    def _on_capsule_clicked(self, app_id: int) -> None:
        if app_id in self._blacklist:
            return
        if not self._running or self.mode_combo.currentText() != "single":
            return
        self._target_game(app_id)

    def _target_game(self, app_id: int) -> None:
        self._single_target = app_id
        self._check_now_event.set()
        self._append_log(
            _("Switching to {name}...").format(name=self._game_name(app_id))
        )

    def _consume_single_target(self) -> int | None:
        target = self._single_target
        self._single_target = None
        return target

    def _update_now_playing(self, current: list[int]) -> None:
        if not current:
            self.now_widget.setVisible(False)
            return

        app_id = current[0]
        self.now_widget.setVisible(True)
        self.now_name.setText(self._game_name(app_id))
        self.now_appid.setText(str(app_id))

        url = capsule_url(app_id)
        if url != self._now_url:
            self._now_url = url
            self.now_cover.setPixmap(QPixmap())
            pixmap = self._covers.request(url)
            if pixmap is not None:
                self._set_now_cover(pixmap)

    def _set_now_cover(self, pixmap: QPixmap) -> None:
        self.now_cover.setPixmap(
            pixmap.scaled(
                138,
                64,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _on_cover_ready(self, url: str, pixmap: QPixmap) -> None:
        if url == self._now_url:
            self._set_now_cover(pixmap)
        for app_id, card in self._capsule_cards.items():
            if capsule_url(app_id) == url:
                card.set_cover(pixmap)
        for app_id, card in self._boost_cards.items():
            if capsule_url(app_id) == url:
                card.set_cover(pixmap)
        for app_id, card in self._blacklist_cards.items():
            if capsule_url(app_id) == url:
                card.set_cover(pixmap)

    def _sync_capsules(self) -> None:
        current_list: list[int] = []
        if self._worker.backend is not None:
            current_list = self._worker.backend.current_games
        current = set(current_list)
        self._update_now_playing(current_list)
        for app_id, card in self._capsule_cards.items():
            if app_id in self._blacklist:
                state = "blacklisted"
            elif app_id in current:
                state = "farming"
            else:
                state = "waiting"
            card.set_state(state)

        for app_id, card in self._boost_cards.items():
            if not self._running:
                state = "boosted"
            elif app_id in current:
                state = "farming"
            else:
                state = "waiting"
            card.set_state(state)

    def _on_list_search_changed(self, text: str) -> None:
        needle = text.strip().lower()
        for index in range(self.games_list.count()):
            item = self.games_list.item(index)
            app_id = item.data(Qt.ItemDataRole.UserRole)
            name = item.text().lower()
            item.setHidden(bool(needle) and needle not in name and needle != str(app_id))

    def _on_tick_all_clicked(self) -> None:
        items = [
            self.games_list.item(index)
            for index in range(self.games_list.count())
            if not self.games_list.item(index).isHidden()
        ]
        if not items:
            return
        target = not all(
            item.checkState() == Qt.CheckState.Checked for item in items
        )
        for item in items:
            item.setCheckState(
                Qt.CheckState.Checked if target else Qt.CheckState.Unchecked
            )
        self._update_tick_all_label()

    def _update_tick_all_label(self) -> None:
        items = [
            self.games_list.item(index)
            for index in range(self.games_list.count())
            if not self.games_list.item(index).isHidden()
        ]
        ticked = bool(items) and all(
            item.checkState() == Qt.CheckState.Checked for item in items
        )
        self.tick_all_button.setText(_("Untick all") if ticked else _("Tick all"))

    # -- boost -------------------------------------------------------------

    def _populate_farmer(self) -> None:
        games: dict[int, str] = dict(self._owned_games)
        for badge in self._badges:
            games.setdefault(badge.app_id, badge.display_name)

        checked = {
            item.data(Qt.ItemDataRole.UserRole)
            for index in range(self.farmer_list.count())
            if (item := self.farmer_list.item(index)).checkState()
            == Qt.CheckState.Checked
        }
        self.farmer_list.clear()
        for app_id, name in sorted(games.items(), key=lambda entry: entry[1].lower()):
            if app_id in self._blacklist:
                continue
            item = QListWidgetItem(f"{name}  [{app_id}]")
            item.setData(Qt.ItemDataRole.UserRole, app_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if app_id in checked
                else Qt.CheckState.Unchecked
            )
            self.farmer_list.addItem(item)
        self._on_farmer_search_changed(self.farmer_search.text())

    def _on_farmer_search_changed(self, text: str) -> None:
        needle = text.strip().lower()
        for index in range(self.farmer_list.count()):
            item = self.farmer_list.item(index)
            app_id = item.data(Qt.ItemDataRole.UserRole)
            name = item.text().lower()
            item.setHidden(
                bool(needle) and needle not in name and needle != str(app_id)
            )

    def _on_farmer_item_changed(self, item: QListWidgetItem) -> None:
        if item.checkState() != Qt.CheckState.Checked:
            self._schedule_boost_update()
            return
        if len(self._farmer_selection()) > FARMER_MAX_GAMES:
            self.farmer_list.blockSignals(True)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.farmer_list.blockSignals(False)
            self._append_log(
                _("warning: at most {count} games can be farmed at once.").format(
                    count=FARMER_MAX_GAMES
                )
            )
        self._schedule_boost_update()

    def _schedule_boost_update(self) -> None:
        if getattr(self, "_boost_scheduled", False):
            return
        self._boost_scheduled = True
        QTimer.singleShot(0, self._populate_boost_capsules)

    def _populate_boost_capsules(self) -> None:
        self._boost_scheduled = False
        selected = self._farmer_selection()
        self.boost_scroll.setVisible(bool(selected))

        for app_id in list(self._boost_cards):
            if app_id not in selected:
                card = self._boost_cards.pop(app_id)
                self.boost_box.remove(card)
        for app_id in selected:
            if app_id in self._boost_cards:
                continue
            badge = Badge(app_id, self._game_name(app_id), -1)
            card = CapsuleCard(badge)
            self._boost_cards[app_id] = card
            self.boost_box.add(card)
            pixmap = self._covers.request(capsule_url(app_id))
            if pixmap is not None:
                card.set_cover(pixmap)
        self._update_boost_height()
        self._sync_capsules()

    def _update_boost_height(self) -> None:
        """Show up to two rows of boost capsules, scrolling beyond that."""
        if not self._boost_cards:
            return
        width = self.boost_scroll.width()
        if not width:
            return
        per_row = max(1, int(width // 208))
        rows = min(2, -(-len(self._boost_cards) // per_row))
        self.boost_scroll.setFixedHeight(max(140, rows * 150))

    def _farmer_selection(self) -> list[int]:
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for index in range(self.farmer_list.count())
            if (item := self.farmer_list.item(index)).checkState()
            == Qt.CheckState.Checked
        ]

    def _on_farmer_start_clicked(self) -> None:
        if self._running and self._farmer_active:
            self._stop_event.set()
            self.farmer_start_button.setEnabled(False)
            self._set_activity(_("Stopping..."), "stopped")
            return
        if self._worker.backend is None or self._busy or self._running:
            return
        selected = self._farmer_selection()
        if not selected:
            self._append_log(_("warning: no games selected."))
            return
        duration = (
            None
            if self.farmer_indefinite.isChecked()
            else self.farmer_minutes.value() * 60
        )
        self._stop_event.clear()
        self._farmer_active = True
        self._running = True
        self._update_buttons()
        self._set_activity(_("Farming..."), "idling")
        self._worker.submit(lambda: self._farmer_job(selected, duration))

    def _farmer_job(self, app_ids: list[int], duration: int | None) -> None:
        engine = IdleEngine(
            self._worker.backend,
            None,
            self._config,
            self._console,
            sleep=self._worker.backend.wait,
            stop=self._stop_event.is_set,
            countdown=lambda remaining: self._bridge.countdown.emit(remaining),
            paused=self._worker.backend.idle_paused,
        )
        try:
            stats = engine.run_farmer(app_ids, duration)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            self._bridge.idle_done.emit(None, str(exc))
        else:
            self._bridge.idle_done.emit(stats, None)

    # -- blacklist ----------------------------------------------------------

    def _populate_blacklist(self) -> None:
        self.blacklist_box.clear()
        self._blacklist_cards.clear()
        for app_id in sorted(
            self._blacklist, key=lambda item: self._game_name(item).lower()
        ):
            badge = Badge(app_id, self._game_name(app_id), -1)
            card = CapsuleCard(badge)
            card.set_state("blacklisted")
            card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            card.customContextMenuRequested.connect(
                lambda point, card=card: self._on_blacklist_menu(card, point)
            )
            self.blacklist_box.add(card)
            self._blacklist_cards[app_id] = card
            pixmap = self._covers.request(capsule_url(app_id))
            if pixmap is not None:
                card.set_cover(pixmap)

    def _on_blacklist_menu(self, card, point) -> None:
        menu = QMenu(self)
        action = menu.addAction(_("Remove from the blacklist"))
        action.triggered.connect(
            lambda: self._set_blacklist(card.badge.app_id, False)
        )
        menu.popup(card.mapToGlobal(point))

    def _game_name(self, app_id: int) -> str:
        if app_id in self._owned_games:
            return self._owned_games[app_id]
        badge = next((b for b in self._badges if b.app_id == app_id), None)
        return badge.display_name if badge else _("App {app_id}").format(app_id=app_id)

    def _on_unblacklist_clicked(self) -> None:
        item = self.blacklist_list.currentItem()
        if item is None:
            return
        app_id = item.data(Qt.ItemDataRole.UserRole)
        self._set_blacklist(app_id, False)

    # -- idling ---------------------------------------------------------------

    def _on_start_clicked(self) -> None:
        if self._worker.backend is None or self._source is None:
            return
        if self._busy or self._running:
            return
        selected = [
            next(b for b in self._badges if b.app_id == self.games_list.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self.games_list.count())
            if self.games_list.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not selected:
            self._append_log(_("warning: no games selected."))
            return

        self._config.mode = self.mode_combo.currentText()
        self._config.blacklist = sorted(self._blacklist)
        self._config.whitelist = []
        self._stop_event.clear()
        self._check_now_event.clear()
        self._single_target = None
        self._active_badges = selected
        self._running = True
        self._save_state()
        self._update_buttons()
        self._set_activity(_("Idling..."), "idling")
        self._worker.submit(lambda: self._idle_job(selected))

    def _idle_job(self, selected: list[Badge]) -> None:
        engine = IdleEngine(
            self._worker.backend,
            self._source,
            self._config,
            self._console,
            sleep=self._worker.backend.wait,
            stop=self._stop_event.is_set,
            countdown=lambda remaining: self._bridge.countdown.emit(remaining),
            check_now=self._consume_check_now,
            single_target=self._consume_single_target,
        )
        try:
            stats = engine.run(selected)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            self._bridge.idle_done.emit(None, str(exc))
        else:
            self._bridge.idle_done.emit(stats, None)

    def _consume_check_now(self) -> bool:
        if self._check_now_event.is_set():
            self._check_now_event.clear()
            return True
        return False

    def _on_check_now_clicked(self) -> None:
        self._check_now_event.set()
        self.countdown_label.setText(_("Checking in 00:01..."))

    def _on_countdown(self, remaining: float) -> None:
        if not self._running:
            return
        if remaining <= 0:
            self.countdown_label.setText(_("Checking badge pages..."))
        else:
            self.countdown_label.setText(
                _("Next check in {clock}").format(clock=format_clock(remaining))
            )

    def _on_stop_clicked(self) -> None:
        self._stop_event.set()
        self.stop_button.setEnabled(False)
        self._set_activity(_("Stopping..."), "stopped")

    def _on_idle_done(self, stats, error) -> None:
        self._running = False
        self._farmer_active = False
        self.countdown_label.setText("")
        self._update_buttons()
        if error is not None:
            self._set_activity(_("Idling failed."), "stopped")
            self._append_log(_("error: {message}").format(message=error))
            return

        self._set_activity(
            _("Idling stopped.") if stats.stopped else _("Idling finished."),
            "idle",
        )
        message = _("Session: {cards} card(s) collected in {duration}.").format(
            cards=stats.cards_dropped,
            duration=format_duration(stats.elapsed),
        )
        self._append_log(message)
        try:
            append_history(
                {
                    "when": time.strftime("%Y-%m-%d %H:%M"),
                    "mode": self.mode_combo.currentText(),
                    "cards": stats.cards_dropped,
                    "seconds": round(stats.elapsed),
                }
            )
        except OSError:
            pass
        if self._tray is not None and self._notifications:
            self._tray.showMessage(
                __app_name__, message, QSystemTrayIcon.MessageIcon.Information, 5000
            )
        self._populate_games()
        if self._close_when_stopped:
            self._close_when_stopped = False
            self._quitting = True
            self.close()

    def _on_tick(self) -> None:
        self._sync_capsules()
        self._update_boost_height()
        if (
            self._running
            and self._worker.backend is not None
            and self._worker.backend.idle_paused()
        ):
            if self._activity_current[1] != "blocked":
                self._set_activity(
                    _("Paused - a game is running in your Steam client"),
                    "blocked",
                    remember=False,
                )
        elif self._activity_current[1] == "blocked":
            # The other session stopped playing: back to the normal state.
            text, kind = self._activity_base
            if self._running and kind not in ("idling", "reading"):
                text, kind = _("Idling..."), "idling"
            self._set_activity(text, kind)

    # -- logout / tray / state ------------------------------------------------

    def _on_logout_clicked(self) -> None:
        if self._busy or self._running:
            self._append_log(_("warning: stop idling before logging out."))
            return
        self._set_busy(True)
        self._worker.submit(self._logout_job)

    def _logout_job(self) -> None:
        if self._worker.backend is not None:
            self._worker.backend.close()
            self._worker.backend = None
        self._bridge.logout_done.emit()

    def _logout_done(self) -> None:
        self._set_busy(False)
        self._badges = []
        self._source = None
        self.games_list.clear()
        self.farmer_list.clear()
        self.login_grid_host.setVisible(True)
        self.profile_widget.setVisible(False)
        self.account_status.setText(_("Not logged in"))
        self._set_activity(_("Ready."), "idle")
        self._append_log(_("Logged out of Steam."))

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return
        self._tray = QSystemTrayIcon(QIcon(str(ICON_PATH)), self)
        menu = QMenu()
        show_action = menu.addAction(_("Show window"))
        show_action.triggered.connect(self._show_window)
        quit_action = menu.addAction(_("Quit"))
        quit_action.triggered.connect(self._quit)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(
            lambda reason: self._show_window()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        self._tray.show()

    def _show_window(self) -> None:
        self.showNormal()
        self.activateWindow()

    def _quit(self) -> None:
        self._quitting = True
        self.close()
        QApplication.quit()

    def _save_state(self) -> None:
        state = {
            "mode": self.mode_combo.currentText(),
            "list_checked": [
                self.games_list.item(index).data(Qt.ItemDataRole.UserRole)
                for index in range(self.games_list.count())
                if self.games_list.item(index).checkState()
                == Qt.CheckState.Checked
            ],
            "farmer_checked": self._farmer_selection(),
            "width": self.width(),
            "height": self.height(),
            "close_to_tray": self._close_to_tray,
            "profile": self._state.get("profile") or {},
            "notifications": self._notifications,
            "save_login": bool(self._state.get("save_login", False)),
            "auto_start": self._auto_start,
            "online_mode": bool(self._state.get("online_mode", False)),
            "update_interval": self._state.get("update_interval", "daily"),
            "last_update_check": self._last_update_check,
        }
        try:
            save_json(state_file(), state)
        except OSError as exc:
            self._append_log(
                _("warning: could not save the state: {message}").format(message=exc)
            )

    def closeEvent(self, event) -> None:
        if not self._quitting and self._close_to_tray and self._tray is not None:
            self._save_state()
            self.hide()
            event.ignore()
            return
        if self._running:
            # Stop the session first; the window closes when it has ended.
            self._stop_event.set()
            self._close_when_stopped = True
            event.ignore()
            return
        self._save_state()
        self._worker.submit(None)
        self._worker.wait(3000)
        event.accept()

    # -- options / about -------------------------------------------------------

    def _show_options(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(_("Options"))
        layout = QVBoxLayout(dialog)

        close_to_tray = QCheckBox(_("Close to tray"))
        close_to_tray.setChecked(self._close_to_tray)
        close_to_tray.toggled.connect(self._set_close_to_tray)
        layout.addWidget(close_to_tray)

        save_login = QCheckBox(_("Save login session"))
        save_login.setChecked(bool(self._state.get("save_login", False)))
        save_login.toggled.connect(self._set_save_login)
        layout.addWidget(save_login)
        layout.addWidget(
            QLabel(_("The login session is only saved for password logins."))
        )

        auto_start = QCheckBox(_("Auto-start farming"))
        auto_start.setChecked(self._auto_start)
        auto_start.toggled.connect(self._set_auto_start)
        layout.addWidget(auto_start)

        notifications = QCheckBox(_("Notifications"))
        notifications.setChecked(self._notifications)
        notifications.toggled.connect(self._set_notifications)
        layout.addWidget(notifications)

        online = QCheckBox(_("Automatic updates"))
        online.setChecked(bool(self._state.get("online_mode", False)))
        online.toggled.connect(self._set_online_mode)
        layout.addWidget(online)

        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel(_("Check for updates")))
        interval_combo = QComboBox()
        interval_combo.addItems([_("Every start"), _("Daily"), _("Weekly")])
        interval_keys = list(UPDATE_INTERVALS)
        current_interval = str(self._state.get("update_interval") or "daily")
        interval_combo.setCurrentIndex(
            interval_keys.index(current_interval)
            if current_interval in interval_keys
            else 1
        )
        interval_combo.currentIndexChanged.connect(
            lambda index: self._set_update_interval(interval_keys[index])
        )
        interval_row.addWidget(interval_combo)
        interval_row.addStretch(1)
        layout.addLayout(interval_row)

        check_now_button = QPushButton(_("Check for updates now"))
        check_now_button.clicked.connect(self._check_updates)
        layout.addWidget(check_now_button)

        translations_button = QPushButton(_("Available translations"))
        translations_button.clicked.connect(self._on_available_translations)
        layout.addWidget(translations_button)

        translations_hint = QLabel(
            _("Translation files are stored in {path} and loaded on startup.").format(
                path=user_translations_dir()
            )
        )
        translations_hint.setWordWrap(True)
        translations_hint.setStyleSheet("color: #999999;")
        layout.addWidget(translations_hint)

        actions = QHBoxLayout()
        import_button = QPushButton(_("Install translation..."))
        import_button.clicked.connect(self._on_import_translation)
        export_button = QPushButton(_("Export translation..."))
        export_button.clicked.connect(self._on_export_translation)
        clear_log_button = QPushButton(_("Clear log"))
        clear_log_button.clicked.connect(self.log_view.clear)
        clear_login_button = QPushButton(_("Delete saved login"))
        clear_login_button.clicked.connect(self._on_clear_saved_login)
        delete_stats_button = QPushButton(_("Delete statistics"))
        delete_stats_button.clicked.connect(self._on_delete_statistics)
        actions.addWidget(import_button)
        actions.addWidget(export_button)
        actions.addWidget(clear_log_button)
        actions.addWidget(clear_login_button)
        actions.addWidget(delete_stats_button)
        layout.addLayout(actions)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    def _on_import_translation(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            _("Choose a translation file"),
            "",
            _("Translation files (*.po *.mo)"),
        )
        if not path:
            return
        try:
            language = install_translation(Path(path))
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
        setup(language)
        save_language(language)
        QMessageBox.information(
            self,
            _("Language"),
            _(
                "The language changed to {language}. "
                "Restart the program to apply it."
            ).format(
                language=language_name(language)
            ),
        )

    def _on_export_translation(self) -> None:
        path, _selected = QFileDialog.getSaveFileName(
            self,
            _("Save a translation copy"),
            f"{current_language()}.po",
            "*.po",
        )
        if not path:
            return
        source = user_translation_file(current_language(), "po")
        if not source.exists():
            source = Path(
                __import__(
                    "steam_game_farmer.i18n", fromlist=["locale_file"]
                ).locale_file(current_language(), "po")
            )
        if not source.exists():
            source = (
                Path(__file__).resolve().parent
                / "locale"
                / "steam_game_farmer.pot"
            )
        try:
            Path(path).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError as exc:
            self._append_log(
                _("warning: could not export the translation: {message}").format(
                    message=exc
                )
            )
            return
        self._append_log(
            _("Saved a translation copy to {path}.").format(path=path)
        )

    def _on_clear_saved_login(self) -> None:
        if self._worker.backend is not None:
            self._worker.backend.forget_saved_login()
        else:
            for name in ("refresh_token", "login_key"):
                (config_dir() / name).unlink(missing_ok=True)
        self._append_log(_("Deleted the saved Steam login."))

    def _set_notifications(self, value: bool) -> None:
        self._notifications = value
        self._state["notifications"] = value
        self._save_state()

    def _set_update_interval(self, value: str) -> None:
        self._state["update_interval"] = value
        self._save_state()

    def _on_delete_statistics(self) -> None:
        try:
            history_file().unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            self._append_log(
                _("warning: could not delete the statistics: {message}").format(
                    message=exc
                )
            )
            return
        self._append_log(_("Deleted the session statistics."))

    def _on_available_translations(self) -> None:
        self._show_translation_browser()

    def _show_translation_browser(self) -> None:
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
            self._console.line(
                _("warning: could not load translations: {message}").format(
                    message=exc
                )
            )
            return
        self._bridge.translations.emit(entries)

    def _on_translations_fetched(self, entries) -> None:
        if not entries:
            QMessageBox.information(
                self,
                _("Available translations"),
                _("No translations are available."),
            )
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(_("Available translations"))
        dialog.resize(480, 420)
        layout = QVBoxLayout(dialog)

        list_widget = QListWidget()
        for entry in entries:
            label = f"{entry.name} ({entry.language})"
            if entry.author:
                label += f" \u2013 {entry.author}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            list_widget.addItem(item)
        layout.addWidget(list_widget)

        download = QPushButton(_("Download"))
        download.clicked.connect(
            lambda: self._download_chosen_translation(list_widget, dialog)
        )
        layout.addWidget(download)
        dialog.exec()

    def _download_chosen_translation(self, list_widget, dialog) -> None:
        item = list_widget.currentItem()
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        dialog.accept()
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
            self._console.line(
                _("warning: could not install the translation: {message}").format(
                    message=exc
                )
            )
            return
        self._bridge.translation_installed.emit(entry.language)

    def _on_translation_installed(self, language: str) -> None:
        QMessageBox.information(
            self,
            _("Language"),
            _(
                "Installed the translation for {language}. "
                "Restart the program to apply it."
            ).format(language=language_name(language)),
        )

    def _set_close_to_tray(self, value: bool) -> None:
        self._close_to_tray = value
        self._save_state()

    def _set_save_login(self, value: bool) -> None:
        self._state["save_login"] = value
        self._save_state()

    def _set_auto_start(self, value: bool) -> None:
        self._auto_start = value
        self._save_state()

    def _set_online_mode(self, value: bool) -> None:
        self._state["online_mode"] = value
        self._save_state()

    def _show_manual(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(_("Manual"))
        dialog.resize(640, 560)
        layout = QVBoxLayout(dialog)
        view = QTextEdit()
        view.setReadOnly(True)
        cursor = view.textCursor()
        for block in manual_blocks(load_manual(language=current_language())):
            if block[0] == "text":
                cursor.insertText(block[1] + "\n")
                continue
            _kind, caption, image_path = block
            image_format = QTextImageFormat()
            image_format.setName(str(image_path))
            image_format.setWidth(480)
            cursor.insertImage(image_format)
            cursor.insertText(f"\n{caption}\n")
        layout.addWidget(view)
        dialog.exec()

    def _show_statistics(self) -> None:
        sessions = load_history()
        total_cards = sum(int(item.get("cards") or 0) for item in sessions)
        total_seconds = sum(int(item.get("seconds") or 0) for item in sessions)
        lines = [
            _(
                "{sessions} session(s), {cards} card(s), {duration} idled in total."
            ).format(
                sessions=len(sessions),
                cards=total_cards,
                duration=format_duration(total_seconds),
            )
        ]
        for item in reversed(sessions):
            seconds = int(item.get("seconds") or 0)
            cards = int(item.get("cards") or 0)
            rate = (cards * 3600 / seconds) if seconds else 0
            lines.append(
                f"{item.get('when', '?')}  {item.get('mode', '')}  "
                f"{cards} card(s)  {format_duration(seconds)}  ({rate:.1f} cards/h)"
            )
        if not sessions:
            lines = [_("No finished sessions yet.")]

        dialog = QDialog(self)
        dialog.setWindowTitle(_("Statistics"))
        dialog.resize(520, 420)
        layout = QVBoxLayout(dialog)
        view = QTextEdit()
        view.setReadOnly(True)
        view.setPlainText("\n".join(lines))
        layout.addWidget(view)
        dialog.exec()

    TESTER_CREDITS: tuple[str, ...] = ("Nemasag",)
    TRANSLATOR_CREDITS: ClassVar[dict[str, str]] = {}

    TECHNOLOGIES = (
        ("Python", "PSF-2.0", "python"),
        ("Qt / PySide6", "LGPL-3.0", "qt"),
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
        dialog = QDialog(self)
        dialog.setWindowTitle(_("About"))
        dialog.resize(560, 600)
        layout = QVBoxLayout(dialog)

        icon = QLabel()
        icon.setPixmap(QIcon(str(ICON_PATH)).pixmap(96, 96))
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(icon)

        title = QLabel(__app_name__)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: bold;")
        layout.addWidget(title)

        platform = "Windows" if sys.platform == "win32" else "Linux"
        for text in (
            _("Version {version}").format(version=__version__),
            _("Farms Steam trading card drops on {platform}.").format(
                platform=platform
            ),
        ):
            label = QLabel(text)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label)

        thanks = QLabel(_("Special thanks"))
        thanks.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thanks.setStyleSheet("font-weight: bold;")
        layout.addWidget(thanks)
        for credit in self._credit_lines():
            credit_label = QLabel(credit)
            credit_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            credit_label.setStyleSheet("color: #999999;")
            layout.addWidget(credit_label)

        copyright_row = QHBoxLayout()
        copyright_row.addStretch(1)
        copyright_row.addWidget(QLabel("Copyright (c) 2026 Krisztian Zs."))
        mail = QToolButton()
        mail.setText("\u2709")
        mail.setToolTip("zsetkrisz@gmail.com")
        mail.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("mailto:zsetkrisz@gmail.com"))
        )
        copyright_row.addWidget(mail)
        copyright_row.addStretch(1)
        layout.addLayout(copyright_row)

        license_label = QLabel(
            _("AGPL-3.0-or-later - see the LICENSE file for the full text.")
        )
        license_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        license_label.setWordWrap(True)
        layout.addWidget(license_label)

        built_with = QLabel(_("Built with"))
        built_with.setStyleSheet("font-weight: bold;")
        layout.addWidget(built_with)

        grid = QGridLayout()
        grid.setSpacing(8)
        for index, (name, license_name, icon_name) in enumerate(self.TECHNOLOGIES):
            grid.addWidget(
                self._tech_tile(name, license_name, icon_name),
                index // 5,
                index % 5,
            )
        holder = QWidget()
        holder.setLayout(grid)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        layout.addWidget(scroll, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _credit_lines(self) -> list[str]:
        lines = []
        if self.TESTER_CREDITS:
            lines.append(
                _("Testers: {names}").format(names=", ".join(self.TESTER_CREDITS))
            )
        translator = self.TRANSLATOR_CREDITS.get(
            current_language()
        ) or translator_credit(current_language())
        if translator:
            lines.append(
                _("Translation ({language}): {names}").format(
                    language=language_name(current_language()), names=translator
                )
            )
        return lines

    def _tech_tile(self, name: str, license_name: str, icon: str) -> QWidget:
        tile = QWidget()
        box = QVBoxLayout(tile)
        box.setContentsMargins(0, 0, 0, 0)

        image = QLabel()
        image.setPixmap(QIcon(str(TECH_ICON_DIR / f"{icon}.png")).pixmap(32, 32))
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(image)

        name_label = QLabel(name)
        name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(name_label)

        license_label = QLabel(license_name)
        license_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        license_label.setStyleSheet("color: #999999; font-size: 10px;")
        box.addWidget(license_label)
        return tile

    # -- language --------------------------------------------------------------

    def _change_language(self, language: str) -> None:
        if language == current_language():
            return
        setup(language)
        try:
            save_language(language)
        except OSError:
            pass
        QMessageBox.information(
            self,
            _("Language"),
            _(
                "The language changed to {language}. "
                "Restart the program to apply it."
            ).format(
                language=language_name(language)
            ),
        )

    # -- updates ---------------------------------------------------------------

    def _maybe_check_updates(self) -> None:
        if not self._state.get("online_mode"):
            return
        if not self._config.update_url:
            return
        interval = UPDATE_INTERVALS.get(
            str(self._state.get("update_interval") or "daily"), 86400
        )
        if update_due(self._last_update_check, interval):
            self._check_updates()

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
            self._update_check_running = False
            self._console.line(
                _("warning: update check failed: {message}").format(message=exc)
            )
            return
        self._update_check_running = False
        self._last_update_check = time.time()
        if info is None:
            self._console.line(_("Steam Game Farmer is up to date."))
            return
        self._console.line(_("Update available: {version}").format(version=info.version))
        self._console.line(info.url)
        self._console.line(install_hint(install_type()))
        self._bridge.update_available.emit(info)

    def _on_update_available(self, info) -> None:
        answer = QMessageBox.question(
            self,
            _("Update available: {version}").format(version=info.version),
            _("Download the new version now?"),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._append_log(
            _("Downloading update {version}...").format(version=info.version)
        )
        self._worker.submit(lambda: self._download_update_job(info))

    def _download_update_job(self, info) -> None:
        try:
            path = download_update(info, config_dir() / "updates")
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            self._console.line(
                _("warning: could not download the update: {message}").format(
                    message=exc
                )
            )
            return
        self._bridge.update_downloaded.emit(str(path))

    def _on_update_downloaded(self, path) -> None:
        path = Path(path)
        kind = install_type()
        if not self_install_supported(kind, path):
            self._append_log(
                _("Update downloaded to {path}. Close the program and install it.").format(
                    path=path
                )
            )
            return

        answer = QMessageBox.question(
            self,
            _("Update downloaded"),
            _("Restart the program now to install it?"),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            if kind == "appimage":
                current = Path(os.environ["APPIMAGE"])
                install_appimage(path, current)
                restart_appimage(current)
            elif kind == "windows":
                script = write_windows_update_script(
                    path,
                    Path(sys.executable).parent,
                    Path(sys.executable).name,
                )
                launch_windows_helper(script)
                self._quitting = True
                self.close()
                QApplication.quit()
        except OSError as exc:
            self._append_log(
                _("warning: could not install the update: {message}").format(
                    message=exc
                )
            )

    # -- saved login (auto login) ---------------------------------------------

    def _try_saved_login(self) -> None:
        if not self._state.get("save_login", False):
            return
        if not (config_dir() / "refresh_token").exists():
            return
        if self._worker.backend is not None:
            return
        self._set_busy(True)
        self.account_status.setText(_("Logging in..."))
        self._append_log(_("Logging in with the saved session token..."))
        self._worker.submit(self._saved_login_job)

    def _saved_login_job(self) -> None:
        backend = SteamBackend(
            config_dir(),
            self._console,
            code_provider=self._ask_guard_code,
            resume_delay=self._config.resume_delay,
            save_token=bool(self._state.get("save_login", False)),
        )
        self._worker.backend = backend
        username = str(self._state.get("username") or self._config.username or "")
        if not backend.login_with_saved_token(username):
            self._worker.backend = None
            self._bridge.login_done.emit(False, _("The saved session could not be used. Please log in."), None)
            return
        try:
            if self._config.invisible:
                backend.set_invisible()
            profile = self._fetch_profile_safely(backend)
        except Exception as exc:  # noqa: BLE001 - reported in the GUI
            self._worker.backend = None
            self._bridge.login_done.emit(False, str(exc), None)
            return
        self._bridge.login_done.emit(True, "", profile)

    def _on_login_tab_changed(self, index: int) -> None:
        on_cookies = index == 1
        self.show_password_check.setVisible(not on_cookies)
        self.show_cookies_check.setVisible(on_cookies)

    def _set_cookies_visible(self, visible: bool) -> None:
        echo = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.steam_login_entry.setEchoMode(echo)
        self.sessionid_entry.setEchoMode(echo)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="steam-game-farmer-qt", description="Qt frontend for Steam Game Farmer."
    )
    parser.add_argument("--config", type=Path, help="path to config.toml")
    parser.add_argument("--lang", help="UI language, e.g. hu or en")
    args = parser.parse_args(argv)

    setup(args.lang)
    setup_logging()
    try:
        config, _config_path = load_config(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_THEME)
    app.setApplicationName(__app_name__)
    app.setApplicationDisplayName(__app_name__)
    app.setOrganizationName(__app_name__)
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    if sys.platform == "win32":
        # Make the Windows taskbar and dialogs show our name instead of the
        # executable file name.
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "SteamGameFarmer"
            )
        except (AttributeError, OSError):
            pass
    window = MainWindow(config)
    if install_type() == "appimage" and os.environ.get("APPIMAGE"):
        cleanup_appimage_backup(Path(os.environ["APPIMAGE"]))
    window._setup_tray()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
