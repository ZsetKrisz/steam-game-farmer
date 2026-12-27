# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""File logging so crashes and Steam errors can be inspected afterwards."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILE_NAME = "steam-game-farmer.log"
MAX_BYTES = 1_000_000
BACKUP_COUNT = 2


def log_file_path() -> Path:
    from .config import config_dir

    return config_dir() / LOG_FILE_NAME


def setup_logging(
    path: Path | None = None, level: int = logging.WARNING
) -> Path:
    """Write warnings and errors (including gevent greenlet crashes) to a file."""
    log_path = Path(path) if path is not None else log_file_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    for handler in root.handlers:
        if isinstance(handler, RotatingFileHandler) and Path(
            handler.baseFilename
        ) == log_path.resolve():
            return log_path

    handler = RotatingFileHandler(
        log_path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    try:
        log_path.chmod(0o600)
    except OSError:
        pass
    root.addHandler(handler)
    if root.level == logging.NOTSET or root.level > level:
        root.setLevel(level)

    # Keep the application's own messages (the in-app log) in the file too.
    logging.getLogger("steam_game_farmer").setLevel(logging.INFO)

    def log_uncaught(exc_type, exc_value, exc_tb) -> None:
        logging.getLogger("steam_game_farmer").critical(
            "uncaught exception", exc_info=(exc_type, exc_value, exc_tb)
        )
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = log_uncaught
    return log_path
