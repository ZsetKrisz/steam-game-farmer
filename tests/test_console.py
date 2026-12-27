# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from steam_game_farmer.console import format_clock, format_duration


def test_format_clock() -> None:
    assert format_clock(0) == "00:00"
    assert format_clock(9.6) == "00:10"
    assert format_clock(65) == "01:05"
    assert format_clock(3725) == "1:02:05"


def test_format_duration() -> None:
    assert format_duration(45) == "45s"
    assert format_duration(90) == "1m 30s"
    assert format_duration(3700) == "1h 01m"
