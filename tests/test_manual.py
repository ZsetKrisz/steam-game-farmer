# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from pathlib import Path

from steam_game_farmer.manual import DATA_DIR, load_manual


def test_load_manual_english() -> None:
    manual = load_manual(language="en")
    assert manual.startswith("# Steam Game Farmer")
    assert "Logging in" in manual


def test_load_manual_hungarian() -> None:
    manual = load_manual(language="hu")
    assert manual.startswith("# Steam Game Farmer")
    assert "Bejelentkezés" in manual


def test_load_manual_unknown_language_falls_back() -> None:
    assert load_manual(language="xx") == load_manual(language="en")


def test_load_manual_missing_file(tmp_path: Path) -> None:
    assert load_manual(path=tmp_path / "nope.md") == "The manual could not be loaded."


def test_translated_manuals_exist_for_bundled_languages() -> None:
    assert (DATA_DIR / "MANUAL.md").exists()
    assert (DATA_DIR / "MANUAL.hu.md").exists()
