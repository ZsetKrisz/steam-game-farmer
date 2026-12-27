# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from pathlib import Path

import pytest

from steam_game_farmer.badges import (
    MY_PROFILE_URL,
    CommunityBadgeSource,
    extract_total_pages,
    parse_badges_page,
    parse_gamecard_page,
)
from steam_game_farmer.errors import BadgeSourceError
from steam_game_farmer.models import Badge


def read_fixture(fixtures_dir: Path, name: str) -> str:
    return (fixtures_dir / name).read_text(encoding="utf-8")


def badge_row(app_id: int, name: str, drops: int | None, hours: str = "0.0") -> str:
    drops_html = (
        '<div class="badge_title_stats_drops">'
        f'<span class="progress_info_bold">{drops} card drops remaining</span></div>'
        if drops is not None
        else '<div class="badge_title_stats_drops"></div>'
    )
    return f"""
    <div class="badge_row is_link">
        <a class="badge_row_overlay" href="https://steamcommunity.com/id/testuser/gamecards/{app_id}/"></a>
        <div class="badge_row_inner">
            <div class="badge_title_row">
                <div class="badge_title_stats">
                    <div class="badge_title_stats_content">
                        <div class="badge_title_stats_playtime">{hours} hrs on record</div>
                        {drops_html}
                    </div>
                </div>
                <div class="badge_title">{name}&nbsp;<span class="badge_view_details">View details</span></div>
            </div>
        </div>
    </div>
    """


class FakeResponse:
    def __init__(self, url: str, text: str, status_code: int = 200) -> None:
        self.url = url
        self.text = text
        self.status_code = status_code


class FakeSession:
    def __init__(self, pages: dict[str, FakeResponse | str]) -> None:
        self.pages = pages
        self.requested: list[str] = []

    def get(self, url: str, timeout=None, headers=None) -> FakeResponse:
        self.requested.append(url)
        page = self.pages[url]
        if isinstance(page, FakeResponse):
            return page
        return FakeResponse(url, page)


def test_parse_badges_page(fixtures_dir: Path) -> None:
    badges = {badge.app_id: badge for badge in parse_badges_page(read_fixture(fixtures_dir, "badges_page.html"))}

    assert set(badges) == {440, 730, 570, 620}

    tf2 = badges[440]
    assert tf2.name == "Team Fortress 2"
    assert tf2.drops_remaining == 3  # duplicate row with 2 drops must not lower it
    assert tf2.hours_played == 12.5

    assert badges[730].drops_remaining == 0  # "No card drops remaining"
    assert badges[570].drops_remaining == 0  # no drops span at all
    assert badges[620].drops_remaining == 1
    assert badges[620].hours_played == 1234.5


def test_extract_total_pages(fixtures_dir: Path) -> None:
    assert extract_total_pages(read_fixture(fixtures_dir, "badges_page.html")) == 3
    assert extract_total_pages("<html><body>no links</body></html>") == 1


def test_parse_gamecard_page(fixtures_dir: Path) -> None:
    drops, hours = parse_gamecard_page(read_fixture(fixtures_dir, "gamecard.html"))
    assert drops == 1
    assert hours == pytest.approx(42.3)


def test_parse_gamecard_page_without_drops() -> None:
    drops, hours = parse_gamecard_page("<html><body><div>nothing here</div></body></html>")
    assert drops == 0
    assert hours == 0.0


def test_community_source_lists_all_pages(fixtures_dir: Path) -> None:
    page1 = read_fixture(fixtures_dir, "badges_page.html")
    page2 = badge_row(999, "Another Game", 4, "2.0")
    page3 = badge_row(440, "Team Fortress 2", 7, "12.5")

    session = FakeSession(
        {
            f"{MY_PROFILE_URL}/badges/?p=1": page1,
            f"{MY_PROFILE_URL}/badges/?p=2": page2,
            f"{MY_PROFILE_URL}/badges/?p=3": page3,
        }
    )
    source = CommunityBadgeSource(session, delay=0, sleep=lambda seconds: None)

    badges = {badge.app_id: badge for badge in source.list_badges()}

    assert session.requested == [
        f"{MY_PROFILE_URL}/badges/?p=1",
        f"{MY_PROFILE_URL}/badges/?p=2",
        f"{MY_PROFILE_URL}/badges/?p=3",
    ]
    assert set(badges) == {440, 730, 570, 620, 999}
    assert badges[440].drops_remaining == 7  # later page wins when it has more drops
    assert badges[999].drops_remaining == 4


def test_community_source_refreshes_badge(fixtures_dir: Path) -> None:
    session = FakeSession(
        {f"{MY_PROFILE_URL}/gamecards/620": read_fixture(fixtures_dir, "gamecard.html")}
    )
    source = CommunityBadgeSource(session, delay=0, sleep=lambda seconds: None)
    badge = Badge(app_id=620, name="Portal 2", drops_remaining=9)

    source.refresh([badge])

    assert badge.drops_remaining == 1
    assert badge.hours_played == pytest.approx(42.3)


def test_community_source_detects_login_redirect() -> None:
    login_url = "https://steamcommunity.com/login/home/?goto="
    session = FakeSession(
        {
            f"{MY_PROFILE_URL}/badges/?p=1": FakeResponse(login_url, "<html>login</html>")
        }
    )
    source = CommunityBadgeSource(session, delay=0, sleep=lambda seconds: None)

    with pytest.raises(BadgeSourceError, match="not logged in"):
        source.list_badges()


def test_community_source_reports_http_errors() -> None:
    session = FakeSession(
        {
            f"{MY_PROFILE_URL}/badges/?p=1": FakeResponse(
                f"{MY_PROFILE_URL}/badges/?p=1", "nope", status_code=500
            )
        }
    )
    source = CommunityBadgeSource(session, delay=0, sleep=lambda seconds: None)

    with pytest.raises(BadgeSourceError, match="HTTP 500"):
        source.list_badges()
