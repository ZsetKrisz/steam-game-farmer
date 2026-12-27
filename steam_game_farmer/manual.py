# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""The in-app manual (Markdown files shipped with the package)."""

from __future__ import annotations

from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
MANUAL_PATH = DATA_DIR / "MANUAL.md"


def load_manual(path: Path | None = None, language: str | None = None) -> str:
    """Return the manual, preferring a translation for ``language``."""
    if path is None and language:
        from .i18n import current_language, normalize_language

        code = normalize_language(language or current_language())
        translated = DATA_DIR / f"MANUAL.{code}.md"
        if code and translated.exists():
            path = translated
    try:
        return Path(path or MANUAL_PATH).read_text(encoding="utf-8")
    except OSError:
        return "The manual could not be loaded."
