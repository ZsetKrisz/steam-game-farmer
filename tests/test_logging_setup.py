# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import logging
from pathlib import Path

from steam_game_farmer.logging_setup import LOG_FILE_NAME, setup_logging


def test_setup_logging_writes_errors(tmp_path: Path) -> None:
    path = setup_logging(tmp_path / LOG_FILE_NAME)
    try:
        logging.getLogger("steam_game_farmer.test").error("boom %s", 42)
        for handler in logging.getLogger().handlers:
            handler.flush()
    finally:
        for handler in list(logging.getLogger().handlers):
            if getattr(handler, "baseFilename", None) == str(path.resolve()):
                logging.getLogger().removeHandler(handler)
                handler.close()

    content = path.read_text(encoding="utf-8")
    assert "boom 42" in content
    assert "ERROR" in content


def test_application_info_messages_are_logged(tmp_path: Path) -> None:
    path = setup_logging(tmp_path / LOG_FILE_NAME)
    try:
        logging.getLogger("steam_game_farmer.gui").info("Now idling (2): A, B")
        for handler in logging.getLogger().handlers:
            handler.flush()
    finally:
        for handler in list(logging.getLogger().handlers):
            if getattr(handler, "baseFilename", None) == str(path.resolve()):
                logging.getLogger().removeHandler(handler)
                handler.close()

    assert "Now idling (2): A, B" in path.read_text(encoding="utf-8")


def test_setup_logging_is_idempotent(tmp_path: Path) -> None:
    path = setup_logging(tmp_path / LOG_FILE_NAME)
    handlers = [
        handler
        for handler in logging.getLogger().handlers
        if getattr(handler, "baseFilename", None) == str(path.resolve())
    ]
    setup_logging(tmp_path / LOG_FILE_NAME)
    handlers_after = [
        handler
        for handler in logging.getLogger().handlers
        if getattr(handler, "baseFilename", None) == str(path.resolve())
    ]

    for handler in handlers_after:
        logging.getLogger().removeHandler(handler)
        handler.close()

    assert len(handlers) == 1
    assert len(handlers_after) == 1
