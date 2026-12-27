# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""System tray icon via StatusNotifierItem (KDE/GNOME appindicator hosts).

GTK4 has no tray widget and libappindicator is GTK3, so the item is
implemented directly with Gio D-Bus: a ``org.kde.StatusNotifierItem`` object
plus a minimal ``com.canonical.dbusmenu`` menu.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib

log = logging.getLogger(__name__)

WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

ITEM_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="u" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <signal name="NewIcon"/>
    <signal name="NewTitle"/>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated"/>
    <signal name="LayoutUpdated"/>
    <signal name="ItemActivationRequested"/>
  </interface>
</node>
"""

MENU_ITEMS = {1: "Show window", 2: "Quit"}


def icon_pixmaps(icon_path: Path, sizes=(22, 32, 48)) -> list[tuple[int, int, bytes]]:
    """Load the icon as SNI IconPixmap data (network byte order ARGB)."""
    pixmaps = []
    for size in sizes:
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(icon_path), size, size, True
            )
        except GLib.Error:
            continue
        width, height = pixbuf.get_width(), pixbuf.get_height()
        channels = pixbuf.get_n_channels()
        rowstride = pixbuf.get_rowstride()
        pixels = pixbuf.get_pixels()

        data = bytearray()
        for y in range(height):
            row = y * rowstride
            for x in range(width):
                offset = row + x * channels
                red, green, blue = pixels[offset : offset + 3]
                alpha = pixels[offset + 3] if channels == 4 else 255
                data += bytes((alpha, red, green, blue))
        pixmaps.append((width, height, bytes(data)))
    return pixmaps


class TrayIcon:
    """A StatusNotifierItem with a two-entry menu."""

    def __init__(
        self,
        icon_path: Path,
        on_show: Callable[[], None],
        on_quit: Callable[[], None],
        title: str = "Steam Game Farmer",
        connection: Gio.DBusConnection | None = None,
    ) -> None:
        self._on_show = on_show
        self._on_quit = on_quit
        self._title = title
        self._pixmaps = icon_pixmaps(icon_path)
        self._revision = 1
        self._connection = connection or Gio.bus_get_sync(Gio.BusType.SESSION)
        self._name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._registration_id = 0
        self._menu_registration_id = 0
        self._register()

    def _register(self) -> None:
        Gio.bus_own_name_on_connection(
            self._connection, self._name, Gio.BusNameOwnerFlags.NONE, None, None
        )

        self._registration_id = self._connection.register_object(
            ITEM_PATH,
            Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0],
            self._on_item_call,
            self._on_item_property,
            None,
        )
        self._menu_registration_id = self._connection.register_object(
            MENU_PATH,
            Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0],
            self._on_menu_call,
            self._on_menu_property,
            None,
        )

        try:
            self._connection.call_sync(
                WATCHER_NAME,
                WATCHER_PATH,
                WATCHER_NAME,
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (self._name,)),
                None,
                Gio.DBusCallFlags.NONE,
                5000,
                None,
            )
        except GLib.Error as exc:
            log.debug("StatusNotifierWatcher not available: %s", exc)

    def close(self) -> None:
        for registration_id in (self._registration_id, self._menu_registration_id):
            if registration_id:
                self._connection.unregister_object(registration_id)
        self._registration_id = self._menu_registration_id = 0

    # -- StatusNotifierItem ------------------------------------------------

    def _on_item_call(
        self, _connection, _sender, _path, _interface, method, _params, invocation
    ) -> None:
        if method in ("Activate", "SecondaryActivate"):
            self._on_show()
        invocation.return_value(None)

    def _on_item_property(
        self, _connection, _sender, _path, _interface, name
    ) -> GLib.Variant | None:
        values = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "steam-game-farmer"),
            "Title": GLib.Variant("s", self._title),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("u", 0),
            "IconName": GLib.Variant("s", ""),
            "IconPixmap": GLib.Variant(
                "a(iiay)",
                [(width, height, data) for width, height, data in self._pixmaps],
            ),
            "Menu": GLib.Variant("o", MENU_PATH),
            "ItemIsMenu": GLib.Variant("b", True),
        }
        return values.get(name)

    # -- com.canonical.dbusmenu -------------------------------------------

    @staticmethod
    def _item(item_id: int):
        properties = {}
        if item_id in MENU_ITEMS:
            properties["label"] = GLib.Variant("s", MENU_ITEMS[item_id])
        children = []
        if item_id == 0:
            children = [
                GLib.Variant("(ia{sv}av)", TrayIcon._item(child))
                for child in sorted(MENU_ITEMS)
            ]
        return item_id, properties, children

    def _on_menu_call(
        self, _connection, _sender, _path, _interface, method, params, invocation
    ) -> None:
        if method == "GetLayout":
            layout = GLib.Variant("(ia{sv}av)", self._item(0))
            invocation.return_value(
                GLib.Variant.new_tuple(
                    GLib.Variant("u", self._revision), layout
                )
            )
        elif method == "GetGroupProperties":
            invocation.return_value(
                GLib.Variant(
                    "(a(ia{sv}))",
                    ([GLib.Variant("(ia{sv})", self._item(item_id)[:2]) for item_id in params[0]],),
                )
            )
        elif method == "GetProperty":
            _item_id, properties, _children = self._item(params[0])
            invocation.return_value(
                GLib.Variant.new_tuple(
                    properties.get(params[1], GLib.Variant("s", ""))
                )
            )
        elif method == "Event":
            self._handle_menu_event(int(params[0]), str(params[1]))
            invocation.return_value(None)
        elif method == "EventGroup":
            for item_id, event_id, _data, _timestamp in params[0]:
                self._handle_menu_event(int(item_id), str(event_id))
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(
                GLib.Variant("(aiai)", ([], []))
            )
        else:
            invocation.return_value(None)

    def _handle_menu_event(self, item_id: int, event_id: str) -> None:
        if event_id != "clicked":
            return
        if item_id == 1:
            self._on_show()
        elif item_id == 2:
            self._on_quit()

    def _on_menu_property(
        self, _connection, _sender, _path, _interface, name
    ) -> GLib.Variant | None:
        values = {
            "Version": GLib.Variant("u", 4),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "Normal"),
            "IconThemePath": GLib.Variant("as", []),
        }
        return values.get(name)
