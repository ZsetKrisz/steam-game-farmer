# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Small JSON files for saved UI state and session history."""

from __future__ import annotations

import json
from pathlib import Path


def load_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_json(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def state_file() -> Path:
    from .config import config_dir

    return config_dir() / "state.json"


def history_file() -> Path:
    from .config import config_dir

    return config_dir() / "history.json"


def load_history(path: Path | None = None) -> list[dict]:
    sessions = load_json(Path(path) if path else history_file()).get("sessions")
    return sessions if isinstance(sessions, list) else []


def append_history(entry: dict, path: Path | None = None, limit: int = 100) -> list[dict]:
    target = Path(path) if path else history_file()
    sessions = load_history(target)
    sessions.append(entry)
    sessions = sessions[-limit:]
    save_json(target, {"sessions": sessions})
    return sessions
