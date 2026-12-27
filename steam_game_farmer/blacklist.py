# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Persistent blacklist of app ids that must never be farmed."""

from __future__ import annotations

from pathlib import Path


def blacklist_file() -> Path:
    """Default location of the saved blacklist."""
    from .config import config_dir

    return config_dir() / "blacklist.txt"


def parse_blacklist(text: str) -> set[int]:
    ids = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            app_id = int(line)
        except ValueError:
            continue
        if app_id > 0:
            ids.add(app_id)
    return ids


def format_blacklist(app_ids) -> str:
    return "".join(f"{app_id}\n" for app_id in sorted(set(app_ids)))


def load_blacklist(path: Path) -> set[int]:
    try:
        return parse_blacklist(Path(path).read_text(encoding="utf-8"))
    except OSError:
        return set()


def save_blacklist(path: Path, app_ids) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(format_blacklist(app_ids), encoding="utf-8")
