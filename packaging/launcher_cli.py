# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""PyInstaller entry point for the command line interface."""

from steam_game_farmer.cli import main

raise SystemExit(main())
