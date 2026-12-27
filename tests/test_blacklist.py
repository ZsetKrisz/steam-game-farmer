# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from pathlib import Path

from steam_game_farmer.blacklist import (
    format_blacklist,
    load_blacklist,
    parse_blacklist,
    save_blacklist,
)


def test_parse_blacklist() -> None:
    text = "440\n# comment\n730\nnot-a-number\n\n-5\n570  # inline\n"
    assert parse_blacklist(text) == {440, 730, 570}


def test_format_and_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "blacklist.txt"
    save_blacklist(path, {730, 440})
    assert path.read_text() == "440\n730\n"
    assert load_blacklist(path) == {440, 730}

    assert format_blacklist([3, 1, 3]) == "1\n3\n"


def test_load_blacklist_missing_file(tmp_path: Path) -> None:
    assert load_blacklist(tmp_path / "nope.txt") == set()
