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


def test_manual_source_exists() -> None:
    # Translations live in the gettext catalog, not in extra manual files.
    assert (DATA_DIR / "MANUAL.md").exists()


def test_render_manual_matches_the_catalog() -> None:
    english = load_manual(language="en")
    hungarian = load_manual(language="hu")
    assert english != hungarian
    assert "Bejelentkezés" in hungarian
    # Image lines are translated too, but point at the same files.
    assert "(main-window.png)" in hungarian


def test_manual_blocks_resolves_images() -> None:
    from steam_game_farmer.manual import manual_blocks

    blocks = list(manual_blocks("Hello\n![A caption](main-window.png)\nWorld"))

    assert blocks == [
        ("text", "Hello"),
        ("image", "A caption", DATA_DIR / "docs" / "main-window.png"),
        ("text", "World"),
    ]


def test_manual_blocks_ignores_unknown_and_unsafe_paths() -> None:
    from steam_game_farmer.manual import manual_blocks

    blocks = list(manual_blocks("![x](nope.png)\n![y](../../etc/passwd)"))

    assert blocks == [
        ("text", "![x](nope.png)"),
        ("text", "![y](../../etc/passwd)"),
    ]


def test_manuals_reference_existing_images() -> None:
    from steam_game_farmer.manual import manual_blocks

    for language in ("en", "hu"):
        images = [
            block
            for block in manual_blocks(load_manual(language=language))
            if block[0] == "image"
        ]
        assert len(images) >= 3
        for _kind, _caption, path in images:
            assert path.exists()
