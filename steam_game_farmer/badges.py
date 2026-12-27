# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Reading card drops from the Steam Community badge pages.

Idle Master determines which games still have trading card drops by
scraping the community badge pages of the logged-in profile. The same
approach is used here, with BeautifulSoup doing the HTML parsing."""

from __future__ import annotations

import re
import time
from collections.abc import Iterable
from typing import Protocol

import requests
from bs4 import BeautifulSoup, Tag

from . import STEAM_CLIENT_USER_AGENT
from .errors import BadgeSourceError
from .models import Badge

COMMUNITY_BASE = "https://steamcommunity.com"
MY_PROFILE_URL = f"{COMMUNITY_BASE}/my"

# Badges that Idle Master has always ignored (SteamVR / Steam hardware).
IGNORED_APP_IDS = frozenset({368020, 335590})

USER_AGENT = STEAM_CLIENT_USER_AGENT

_NUMBER_RE = re.compile(r"[0-9][0-9.,]*")
_CARD_DROPS_RE = re.compile(r"(\d+)")
_GAMECARDS_RE = re.compile(r"gamecards/(\d+)")
_PAGE_RE = re.compile(r"[?&]p=(\d+)")


class BadgeSource(Protocol):
    """Where card drop information comes from."""

    def list_badges(self) -> list[Badge]:
        """Return every game badge of the account."""

    def refresh(self, badges: Iterable[Badge]) -> None:
        """Update ``drops_remaining``/``hours_played`` of the given badges."""


def _first_direct_text(node: Tag | None) -> str:
    if node is None:
        return ""
    for child in node.children:
        if isinstance(child, str):
            text = child.replace("\xa0", " ").strip()
            if text:
                return text
    return node.get_text(" ", strip=True).replace("\xa0", " ").strip()


def _parse_hours(text: str) -> float:
    match = _NUMBER_RE.search(text or "")
    if not match:
        return 0.0
    raw = match.group(0)
    if "," in raw and "." in raw:
        # "1,234.5" - comma is a thousands separator
        raw = raw.replace(",", "")
    elif "," in raw:
        # "12,5" - comma is a decimal separator
        raw = raw.replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return 0.0


def _parse_drops(node: Tag | None) -> int:
    if node is None:
        return 0
    match = _CARD_DROPS_RE.search(node.get_text(" ", strip=True))
    return int(match.group(1)) if match else 0


def _badge_from_row(row: Tag) -> Badge | None:
    overlay = row.select_one("a.badge_row_overlay")
    href = overlay.get("href", "") if overlay else ""

    if "border=1" in href:  # foil badge, idling does not help
        return None

    match = _GAMECARDS_RE.search(href)
    if not match:
        return None

    app_id = int(match.group(1))
    if app_id in IGNORED_APP_IDS:
        return None

    hours_node = row.select_one(".badge_title_stats_playtime")
    hours = _parse_hours(hours_node.get_text(" ", strip=True)) if hours_node else 0.0

    return Badge(
        app_id=app_id,
        name=_first_direct_text(row.select_one(".badge_title")),
        drops_remaining=_parse_drops(row.select_one("span.progress_info_bold")),
        hours_played=hours,
    )


def _merge(existing: Badge, new: Badge) -> None:
    # A game can show up more than once (for example normal + foil badge).
    # Keep the most optimistic values so a game is not skipped too early.
    existing.drops_remaining = max(existing.drops_remaining, new.drops_remaining)
    existing.hours_played = max(existing.hours_played, new.hours_played)
    if not existing.name:
        existing.name = new.name


def parse_badges_page(html: str) -> list[Badge]:
    """Extract game badges from one badge overview page."""
    soup = BeautifulSoup(html, "html.parser")
    badges: dict[int, Badge] = {}

    for row in soup.select("div.badge_row.is_link"):
        badge = _badge_from_row(row)
        if badge is None:
            continue
        existing = badges.get(badge.app_id)
        if existing is None:
            badges[badge.app_id] = badge
        else:
            _merge(existing, badge)

    return list(badges.values())


def extract_total_pages(html: str) -> int:
    """Return the highest badge page number linked on a page."""
    soup = BeautifulSoup(html, "html.parser")
    pages = {1}
    for link in soup.select("a.pagelink"):
        match = _PAGE_RE.search(link.get("href", ""))
        if match:
            pages.add(int(match.group(1)))
    return max(pages)


def parse_gamecard_page(html: str) -> tuple[int, float]:
    """Return ``(drops_remaining, hours_played)`` from a game's badge page."""
    soup = BeautifulSoup(html, "html.parser")

    playtime_node = soup.select_one("div.badge_title_stats_playtime")
    hours = _parse_hours(playtime_node.get_text(" ", strip=True)) if playtime_node else 0.0

    drops_node = None
    if playtime_node is not None:
        parent = playtime_node.find_parent()
        if parent is not None:
            drops_node = parent.select_one("span.progress_info_bold")
    if drops_node is None:
        drops_node = soup.select_one("span.progress_info_bold")

    return _parse_drops(drops_node), hours


class CommunityBadgeSource:
    """BadgeSource backed by steamcommunity.com and a logged-in session."""

    def __init__(
        self,
        session: requests.Session,
        profile_url: str = MY_PROFILE_URL,
        delay: float = 0.75,
        sleep=time.sleep,
    ) -> None:
        self.session = session
        self.profile_url = profile_url.rstrip("/")
        self.delay = delay
        self._sleep = sleep

    def _get(self, url: str) -> str:
        try:
            response = self.session.get(url, timeout=30, headers={"User-Agent": USER_AGENT})
        except requests.RequestException as exc:
            raise BadgeSourceError(f"Could not reach Steam Community: {exc}") from exc

        if response.status_code != 200:
            raise BadgeSourceError(
                f"Steam Community returned HTTP {response.status_code} for {url}"
            )
        if "/login" in response.url or "g_steamID = false" in response.text:
            raise BadgeSourceError(
                "Steam Community reports that the session is not logged in. "
                "Try again - the login may have expired."
            )
        return response.text

    def list_badges(self) -> list[Badge]:
        html = self._get(f"{self.profile_url}/badges/?p=1")
        total_pages = extract_total_pages(html)

        by_id: dict[int, Badge] = {b.app_id: b for b in parse_badges_page(html)}
        for page in range(2, total_pages + 1):
            self._sleep(self.delay)
            for badge in parse_badges_page(
                self._get(f"{self.profile_url}/badges/?p={page}")
            ):
                existing = by_id.get(badge.app_id)
                if existing is None:
                    by_id[badge.app_id] = badge
                else:
                    _merge(existing, badge)

        return list(by_id.values())

    def refresh(self, badges: Iterable[Badge]) -> None:
        for badge in badges:
            self._sleep(self.delay)
            html = self._get(f"{self.profile_url}/gamecards/{badge.app_id}")
            drops, hours = parse_gamecard_page(html)
            badge.drops_remaining = drops
            badge.hours_played = hours
