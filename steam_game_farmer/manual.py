# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Az alkalmazásba épített kézikönyv (a csomaghoz mellékelt Markdown-fájlok)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
DOCS_DIR = DATA_DIR / "docs"
MANUAL_PATH = DATA_DIR / "MANUAL.md"

# ![felirat](fajlnev.png) - a kép a data/docs könyvtárból töltődik.
IMAGE_RE = re.compile(r"^!\[(?P<caption>[^\]]*)\]\((?P<file>[^)]+)\)\s*$")


def load_manual(path: Path | None = None, language: str | None = None) -> str:
    """A kézikönyv visszaadása, lehetőleg a ``language`` nyelvű fordítással."""
    if path is None and language:
        from .i18n import normalize_language

        code = normalize_language(language)
        translated = DATA_DIR / f"MANUAL.{code}.md"
        if code and translated.exists():
            path = translated
    try:
        return Path(path or MANUAL_PATH).read_text(encoding="utf-8")
    except OSError:
        return "The manual could not be loaded."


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
