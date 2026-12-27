# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from steam_game_farmer.capsules import capsule_state, capsule_url, games_with_card_drops
from steam_game_farmer.models import Badge


def test_capsule_url() -> None:
    assert capsule_url(440) == (
        "https://cdn.cloudflare.steamstatic.com/steam/apps/440/header.jpg"
    )


def test_capsule_state() -> None:
    assert capsule_state(440, [440, 570]) == "farming"
    assert capsule_state(730, [440, 570]) == "waiting"
    assert capsule_state(440, []) == "waiting"


def test_games_with_card_drops() -> None:
    badges = [
        Badge(1, "done", drops_remaining=0),
        Badge(2, "two left", drops_remaining=2),
        Badge(3, "unknown", drops_remaining=-1),
    ]

    assert [badge.app_id for badge in games_with_card_drops(badges)] == [2, 3]
