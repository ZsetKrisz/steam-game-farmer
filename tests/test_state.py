# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from pathlib import Path

from steam_game_farmer.state import (
    append_history,
    load_history,
    load_json,
    save_json,
)


def test_json_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    save_json(path, {"mode": "single", "width": 800})
    assert load_json(path) == {"mode": "single", "width": 800}


def test_load_json_missing_or_invalid(tmp_path: Path) -> None:
    assert load_json(tmp_path / "nope.json") == {}
    broken = tmp_path / "broken.json"
    broken.write_text("[1, 2]")
    assert load_json(broken) == {}
    broken.write_text("not json")
    assert load_json(broken) == {}


def test_history_roundtrip_and_limit(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    for index in range(5):
        append_history({"cards": index}, path=path, limit=3)

    sessions = load_history(path)
    assert [entry["cards"] for entry in sessions] == [2, 3, 4]
