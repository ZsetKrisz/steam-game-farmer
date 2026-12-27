# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import os
from pathlib import Path

import pytest

# Keep tests deterministic: always run in English regardless of the
# developer's saved language or locale.
os.environ["SGF_LANG"] = "en"

from steam_game_farmer.console import Console
from steam_game_farmer.i18n import setup

setup("en")


@pytest.fixture
def fixtures_dir() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def quiet_console() -> Console:
    import io

    return Console(color=False, stream=io.StringIO())
