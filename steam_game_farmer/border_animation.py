# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Animated border colours for the capsule cards.

GTK4 does not implement CSS transitions, so the colour is interpolated with
a timer and applied through shared CSS classes (one provider for all widgets).
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

BORDER_COLORS = {
    "waiting": (229, 165, 10),
    "farming": (46, 194, 126),
    "blacklisted": (224, 27, 36),
    "boosted": (28, 113, 216),
}

STATE_CLASSES = {
    "waiting": None,
    "farming": "farming",
    "blacklisted": "blacklisted",
    "boosted": "boosted",
}

ALL_STATE_CLASSES = ("farming", "blacklisted", "boosted")


def lerp_color(
    start: tuple[int, int, int], end: tuple[int, int, int], ratio: float
) -> tuple[int, int, int]:
    ratio = min(max(ratio, 0.0), 1.0)
    return tuple(
        round(a + (b - a) * ratio) for a, b in zip(start, end, strict=True)
    )


class BorderAnimator:
    """Fades a widget's border between state colours."""

    DURATION_MS = 1500
    INTERVAL_MS = 75

    def __init__(self) -> None:
        self._provider = Gtk.CssProvider()
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display,
                self._provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
            )
        self._classes: dict[tuple[int, int, int], str] = {}
        self._rules: list[str] = []
        # Keyed by a stable key (e.g. ("capsule", app_id)) so a rebuilt
        # widget continues the animation from the previous colour.
        self._states: dict[object, str] = {}
        self._animations: dict[object, dict] = {}

    # -- css classes -----------------------------------------------------

    def _class_for(self, color: tuple[int, int, int]) -> str:
        name = self._classes.get(color)
        if name is None:
            name = f"border-fade-{len(self._classes)}"
            self._classes[color] = name
            self._rules.append(
                f".{name} {{ border-color: rgb({color[0]}, {color[1]}, {color[2]}); }}"
            )
            self._provider.load_from_data("\n".join(self._rules).encode())
        return name

    @staticmethod
    def _apply_state_class(widget: Gtk.Widget, state: str) -> None:
        state_class = STATE_CLASSES[state]
        for name in ALL_STATE_CLASSES:
            if name != state_class:
                widget.remove_css_class(name)
        if state_class:
            widget.add_css_class(state_class)

    def _cancel(self, key) -> None:
        animation = self._animations.pop(key, None)
        if animation is None:
            return
        if animation["source"]:
            GLib.source_remove(animation["source"])
        if animation["class"]:
            animation["widget"].remove_css_class(animation["class"])

    # -- public ----------------------------------------------------------

    def set_state(
        self, widget: Gtk.Widget, state: str, key=None
    ) -> None:
        key = key if key is not None else widget
        previous = self._states.get(key)
        if previous == state:
            # The widget may have been rebuilt since the state was stored.
            self._apply_state_class(widget, state)
            animation = self._animations.get(key)
            if animation is not None and animation["widget"] is not widget:
                # Move the running fade over to the rebuilt widget.
                if animation["class"]:
                    animation["widget"].remove_css_class(animation["class"])
                    widget.add_css_class(animation["class"])
                animation["widget"] = widget
            return
        self._states[key] = state
        self._cancel(key)

        if previous is None:
            self._apply_state_class(widget, state)
            return

        self._apply_state_class(widget, state)
        start = BORDER_COLORS[previous]
        end = BORDER_COLORS[state]
        steps = max(1, self.DURATION_MS // self.INTERVAL_MS)
        # Start the fade at the old colour right away, otherwise the new
        # state class would flash before the first animation step.
        fade_class = self._class_for(start)
        widget.add_css_class(fade_class)
        animation = {
            "source": 0,
            "class": fade_class,
            "step": 0,
            "widget": widget,
        }

        def tick() -> bool:
            if animation["class"]:
                animation["widget"].remove_css_class(animation["class"])
            animation["step"] += 1
            if animation["step"] >= steps:
                self._animations.pop(key, None)
                return False
            color = lerp_color(start, end, animation["step"] / steps)
            animation["class"] = self._class_for(color)
            animation["widget"].add_css_class(animation["class"])
            return True

        animation["source"] = GLib.timeout_add(self.INTERVAL_MS, tick)
        self._animations[key] = animation

    def state(self, key) -> str | None:
        return self._states.get(key)

    def forget(self, key) -> None:
        """Drop all state for a key that is no longer used."""
        self._cancel(key)
        self._states.pop(key, None)
