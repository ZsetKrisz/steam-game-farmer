# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Steam profile information from the community XML endpoint."""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import unquote

import requests

from . import STEAM_CLIENT_USER_AGENT

PROFILE_XML_URL = "https://steamcommunity.com/profiles/{steam_id}/?xml=1"
OWNED_GAMES_URL = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
USER_AGENT = STEAM_CLIENT_USER_AGENT


class ProfileError(RuntimeError):
    """The Steam profile could not be read."""


@dataclass
class Profile:
    alias: str = ""
    avatar_url: str = ""
    in_game: str = ""
    in_game_app_id: int = 0


def parse_profile_xml(text: str) -> Profile:
    # ElementTree expands entities, so refuse DTDs outright.
    lowered = text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered or len(text) > 1_000_000:
        raise ProfileError("unexpected profile XML")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ProfileError(f"invalid profile XML: {exc}") from exc

    alias = (root.findtext("steamID") or "").strip()
    avatar = (
        root.findtext("avatarMedium") or root.findtext("avatarFull") or ""
    ).strip()

    in_game = ""
    in_game_app_id = 0
    game_info = root.find("inGameInfo")
    if game_info is not None:
        in_game = (game_info.findtext("gameName") or "").strip()
        link = (game_info.findtext("gameLink") or "").strip()
        if "/app/" in link:
            try:
                in_game_app_id = int(link.rsplit("/app/", 1)[1].split("/")[0])
            except ValueError:
                in_game_app_id = 0

    return Profile(
        alias=alias,
        avatar_url=avatar,
        in_game=in_game,
        in_game_app_id=in_game_app_id,
    )


def fetch_profile(
    session: requests.Session,
    steam_id: int,
    timeout: float = 30,
    attempts: int = 3,
    sleep=time.sleep,
) -> Profile:
    url = PROFILE_XML_URL.format(steam_id=int(steam_id))
    for attempt in range(1, attempts + 1):
        response = session.get(
            url, timeout=timeout, headers={"User-Agent": USER_AGENT}
        )
        if response.status_code in (429, 503) and attempt < attempts:
            # Steam Community rate limit - back off and retry.
            retry_after = getattr(response, "headers", {}).get("Retry-After")
            delay = (
                float(retry_after)
                if retry_after and str(retry_after).isdigit()
                else attempt * 5
            )
            sleep(delay)
            continue
        response.raise_for_status()
        return parse_profile_xml(response.text)
    raise ProfileError("the Steam profile could not be loaded")


def access_token_from_session(session: requests.Session) -> str:
    """Extract the access token from the steamLoginSecure cookie."""
    # There can be one cookie per domain - never use jar.get() (it raises).
    best = ""
    for cookie in session.cookies:
        if cookie.name != "steamLoginSecure":
            continue
        value = unquote(cookie.value)
        if "||" not in value:
            continue
        if not best or "steamcommunity" in (cookie.domain or ""):
            best = value
    return best.split("||", 1)[1] if best else ""


def parse_owned_games(payload: dict) -> dict[int, str]:
    games = payload.get("response", {}).get("games", [])
    return {
        int(game["appid"]): game.get("name", "") or f"App {game['appid']}"
        for game in games
    }


def fetch_owned_games(
    session: requests.Session, steam_id: int, timeout: float = 30
) -> dict[int, str]:
    """Return ``{app_id: name}`` for every game on the account."""
    token = access_token_from_session(session)
    if not token:
        raise ProfileError("no access token found in the Steam cookies")

    try:
        response = session.get(
            OWNED_GAMES_URL,
            params={
                "access_token": token,
                "steamid": int(steam_id),
                "include_appinfo": 1,
                "include_played_free_games": 1,
            },
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        # The URL contains the access token - never include it in a message.
        raise ProfileError(
            f"could not load the owned games (HTTP error: "
            f"{getattr(getattr(exc, 'response', None), 'status_code', 'network')})"
        ) from None
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProfileError("Steam returned an invalid game list") from exc
    return parse_owned_games(payload)
