# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Az alkalmazásba épített kézikönyv.

A kézikönyv angol szövege a ``data/MANUAL.md`` fájlban van, bekezdésenként a
gettext katalógusba kerül, így ugyanazzal a fordításfájllal fordítható, mint a
felület. A nyelvi kézikönyv ebből áll elő:

    python -m steam_game_farmer.i18n manual --language hu --output MANUAL.hu.md
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
DOCS_DIR = DATA_DIR / "docs"
MANUAL_PATH = DATA_DIR / "MANUAL.md"

# ![felirat](fajlnev.png) - a kép a data/docs könyvtárból töltődik.
IMAGE_RE = re.compile(r"^!\[(?P<caption>[^\]]*)\]\((?P<file>[^)]+)\)\s*$")


def is_image_block(block: str) -> bool:
    return bool(IMAGE_RE.match(block.strip()))


def split_blocks(text: str) -> list[str]:
    """A szöveg bekezdésekre bontása (üres sor választja el őket)."""
    blocks = []
    current: list[str] = []
    for line in text.splitlines():
        if line.strip():
            current.append(line)
        elif current:
            blocks.append("\n".join(current))
            current = []
    if current:
        blocks.append("\n".join(current))
    return blocks


def manual_source() -> str:
    try:
        return MANUAL_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


def translatable_blocks() -> list[str]:
    """A katalógusba kerülő bekezdések (a képfeliratok is fordíthatók)."""
    return split_blocks(manual_source())


def render_manual(language: str | None = None) -> str:
    """A kézikönyv előállítása egy adott nyelven a katalógusból."""
    from .i18n import _load_catalog, detect_language

    code = detect_language(language)
    catalog = _load_catalog(code)
    blocks = [catalog.gettext(block) for block in split_blocks(manual_source())]
    return "\n\n".join(blocks) + "\n"


def load_manual(path: Path | None = None, language: str | None = None) -> str:
    """A kézikönyv visszaadása, lehetőleg a ``language`` nyelvű fordítással."""
    if path is not None:
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError:
            return "The manual could not be loaded."
    return render_manual(language)


def manual_blocks(text: str) -> Iterator[tuple]:
    """A kézikönyv blokkjai: ("text", sor) vagy ("image", felirat, útvonal)."""
    for line in text.splitlines():
        match = IMAGE_RE.match(line.strip())
        if match:
            # Csak a fájlnév számít - így nem lehet a könyvtárból kilépni.
            candidate = DOCS_DIR / Path(match.group("file")).name
            if candidate.is_file():
                yield ("image", match.group("caption"), candidate)
                continue
        yield ("text", line)
