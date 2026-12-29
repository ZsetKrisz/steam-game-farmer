# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Steam Game Farmer - farms Steam trading card drops on Linux."""

__app_name__ = "Steam Game Farmer"
__version__ = "0.9.5"

# What the official Steam client sends with its web requests. Using the same
# header makes Steam treat our requests exactly like the client's.
STEAM_CLIENT_USER_AGENT = (
    "Mozilla/5.0 (Windows; U; Windows NT 10.0; en-US; "
    "Valve Steam Client/default/0; ) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/85.0.4183.121 Safari/537.36"
)
