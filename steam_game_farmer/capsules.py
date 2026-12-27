# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Helpers for the capsule (cover art) inventory view."""

from __future__ import annotations

from collections.abc import Iterable

from .models import Badge

CAPSULE_URL_TEMPLATE = (
    "https://cdn.cloudflare.steamstatic.com/steam/apps/{app_id}/header.jpg"
)


def capsule_url(app_id: int) -> str:
    return CAPSULE_URL_TEMPLATE.format(app_id=app_id)


def capsule_state(app_id: int, current_games: Iterable[int]) -> str:
    """Return ``farming`` while the game is idled, ``waiting`` otherwise."""
    return "farming" if app_id in set(current_games) else "waiting"


def games_with_card_drops(badges: Iterable[Badge]) -> list[Badge]:
    return [badge for badge in badges if badge.drops_remaining != 0]
