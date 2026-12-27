# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import pytest

# These helpers live next to GTK code; skip on systems without PyGObject.
pytest.importorskip("gi.repository.Gtk", reason="GTK4/PyGObject not available")

from steam_game_farmer.border_animation import BORDER_COLORS, lerp_color


def test_lerp_color_ends() -> None:
    start, end = BORDER_COLORS["waiting"], BORDER_COLORS["farming"]
    assert lerp_color(start, end, 0.0) == start
    assert lerp_color(start, end, 1.0) == end


def test_lerp_color_midpoint() -> None:
    assert lerp_color((0, 0, 0), (100, 200, 40), 0.5) == (50, 100, 20)


def test_lerp_color_clamps() -> None:
    assert lerp_color((0, 0, 0), (10, 10, 10), -1) == (0, 0, 0)
    assert lerp_color((0, 0, 0), (10, 10, 10), 5) == (10, 10, 10)


def test_state_class_is_reapplied_to_a_rebuilt_widget() -> None:
    from gi.repository import Gtk

    from steam_game_farmer.border_animation import BorderAnimator

    animator = BorderAnimator()
    first, second = Gtk.Box(), Gtk.Box()

    animator.set_state(first, "farming", key=("boost", 1))
    # The view was rebuilt: same key, new widget, same state.
    animator.set_state(second, "farming", key=("boost", 1))

    assert second.has_css_class("farming")


def test_state_change_swaps_the_class() -> None:
    from gi.repository import Gtk

    from steam_game_farmer.border_animation import BorderAnimator

    animator = BorderAnimator()
    widget = Gtk.Box()

    animator.set_state(widget, "farming", key="k")
    animator.set_state(widget, "boosted", key="k")

    assert widget.has_css_class("boosted")
    assert not widget.has_css_class("farming")
    assert animator.state("k") == "boosted"
