# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from typing import ClassVar

import pytest
import requests

from steam_game_farmer.profile import (
    ProfileError,
    access_token_from_session,
    fetch_owned_games,
    fetch_profile,
    parse_owned_games,
    parse_profile_xml,
)

PROFILE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<profile>
  <steamID><![CDATA[mrsteeel]]></steamID>
  <avatarMedium><![CDATA[https://avatars.example/medium.jpg]]></avatarMedium>
  <avatarFull><![CDATA[https://avatars.example/full.jpg]]></avatarFull>
</profile>
"""


class FakeResponse:
    text = PROFILE_XML
    status_code = 200
    headers: ClassVar[dict] = {}

    def __init__(self, payload=None) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload=None, cookies=None) -> None:
        self.urls: list[str] = []
        self.params: dict = {}
        self.payload = payload
        self.cookies = cookies if cookies is not None else requests.cookies.RequestsCookieJar()

    def get(self, url, timeout=None, headers=None, params=None):
        self.urls.append(url)
        self.params = params or {}
        return FakeResponse(self.payload)


def test_fetch_profile_uses_the_steam_id() -> None:
    session = FakeSession()

    profile = fetch_profile(session, 76561198040672342)

    assert profile.alias == "mrsteeel"
    assert profile.avatar_url == "https://avatars.example/medium.jpg"
    assert session.urls == [
        "https://steamcommunity.com/profiles/76561198040672342/?xml=1"
    ]


def test_parse_profile_xml() -> None:
    profile = parse_profile_xml(PROFILE_XML)
    assert profile.alias == "mrsteeel"
    assert profile.avatar_url == "https://avatars.example/medium.jpg"


def test_parse_profile_xml_falls_back_to_full_avatar() -> None:
    profile = parse_profile_xml(
        "<profile><steamID>nick</steamID>"
        "<avatarFull>https://x/full.jpg</avatarFull></profile>"
    )
    assert profile.alias == "nick"
    assert profile.avatar_url == "https://x/full.jpg"


def make_cookies(**values):
    jar = requests.cookies.RequestsCookieJar()
    for name, value in values.items():
        jar.set(name, value, domain="steamcommunity.com")
    return jar


def test_access_token_from_session() -> None:
    session = FakeSession(cookies=make_cookies(steamLoginSecure="7656||tok123"))
    assert access_token_from_session(session) == "tok123"
    assert access_token_from_session(FakeSession()) == ""


def test_access_token_handles_percent_encoded_pipes() -> None:
    session = FakeSession(
        cookies=make_cookies(steamLoginSecure="7656%7C%7Ctok123")
    )
    assert access_token_from_session(session) == "tok123"


def test_parse_owned_games() -> None:
    payload = {
        "response": {
            "games": [
                {"appid": 440, "name": "Team Fortress 2"},
                {"appid": 570, "name": "Dota 2"},
                {"appid": 1},
            ]
        }
    }
    assert parse_owned_games(payload) == {
        440: "Team Fortress 2",
        570: "Dota 2",
        1: "App 1",
    }


def test_fetch_owned_games() -> None:
    payload = {"response": {"games": [{"appid": 440, "name": "Team Fortress 2"}]}}
    session = FakeSession(payload=payload, cookies=make_cookies(steamLoginSecure="1||tok"))

    games = fetch_owned_games(session, 123)

    assert games == {440: "Team Fortress 2"}
    assert session.params["access_token"] == "tok"
    assert session.params["steamid"] == 123
    assert session.params["include_appinfo"] == 1


def test_fetch_owned_games_requires_token() -> None:
    with pytest.raises(ProfileError, match="access token"):
        fetch_owned_games(FakeSession(), 123)


def test_parse_profile_xml_in_game_info() -> None:
    profile = parse_profile_xml(
        "<profile><steamID>nick</steamID>"
        "<inGameInfo><gameName>Portal 2</gameName>"
        "<gameLink>https://steamcommunity.com/app/620</gameLink></inGameInfo>"
        "</profile>"
    )
    assert profile.in_game == "Portal 2"
    assert profile.in_game_app_id == 620


def test_parse_profile_xml_not_in_game() -> None:
    profile = parse_profile_xml(PROFILE_XML)
    assert profile.in_game == ""
    assert profile.in_game_app_id == 0


def test_parse_profile_xml_invalid() -> None:
    with pytest.raises(ProfileError):
        parse_profile_xml("<profile>")


def test_parse_profile_xml_rejects_dtds() -> None:
    with pytest.raises(ProfileError):
        parse_profile_xml(
            '<!DOCTYPE profile [<!ENTITY x "y">]><profile><steamID>&x;</steamID></profile>'
        )


def test_fetch_owned_games_does_not_leak_the_token() -> None:
    class FailingSession(FakeSession):
        def get(self, url, timeout=None, headers=None, params=None):
            self.params = params or {}
            raise requests.ConnectionError(f"failed for {url}?access_token=secret")

    session = FailingSession(cookies=make_cookies(steamLoginSecure="1||supersecret"))

    with pytest.raises(ProfileError) as excinfo:
        fetch_owned_games(session, 123)

    assert "supersecret" not in str(excinfo.value)


def test_fetch_profile_retries_on_rate_limit(monkeypatch) -> None:
    calls = []
    sleeps = []

    class LimitedResponse(FakeResponse):
        def __init__(self, status):
            super().__init__()
            self.status_code = status

    class Session:
        def get(self, url, timeout=None, headers=None):
            calls.append(url)
            return LimitedResponse(429 if len(calls) < 3 else 200)

    profile = fetch_profile(Session(), 123, sleep=sleeps.append)

    assert profile.alias == "mrsteeel"
    assert len(calls) == 3
    assert sleeps == [5, 10]
