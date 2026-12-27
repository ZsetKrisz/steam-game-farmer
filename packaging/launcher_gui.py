# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""PyInstaller entry point for the GTK4 GUI."""

from steam_game_farmer.gui import main

raise SystemExit(main())
