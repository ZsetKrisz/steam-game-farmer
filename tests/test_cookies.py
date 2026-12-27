# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import pytest
from requests.cookies import RequestsCookieJar

from steam_game_farmer.cookies import (
    build_cookie_header,
    fetch_web_logon_info,
    parse_cookie_header,
)
from steam_game_farmer.errors import CookieError


class FakeResponse:
    def __init__(self, status_code: int = 200, data=None) -> None:
        self.status_code = status_code
        self._data = data

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


class FakeSession:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.cookies = RequestsCookieJar()
        self.urls: list[str] = []

    def get(self, url, timeout=None, headers=None):
        self.urls.append(url)
        return self.response


def test_parse_cookie_header() -> None:
    cookies = parse_cookie_header(
        "Cookie: sessionid=abc; steamLoginSecure=7656%7C%7Ctoken"
    )
    assert cookies == {"sessionid": "abc", "steamLoginSecure": "7656%7C%7Ctoken"}


def test_build_cookie_header() -> None:
    assert (
        build_cookie_header("abc", "xyz") == "sessionid=xyz; steamLoginSecure=abc"
    )
    assert build_cookie_header("abc") == "steamLoginSecure=abc"
    assert (
        build_cookie_header("steamLoginSecure=abc", "sessionid=xyz")
        == "sessionid=xyz; steamLoginSecure=abc"
    )


def test_build_cookie_header_requires_steam_login_secure() -> None:
    with pytest.raises(CookieError, match="steamLoginSecure"):
        build_cookie_header("", "xyz")


def test_parse_cookie_header_requires_steam_login_secure() -> None:
    with pytest.raises(CookieError, match="steamLoginSecure"):
        parse_cookie_header("sessionid=abc")


def test_parse_cookie_header_rejects_empty() -> None:
    with pytest.raises(CookieError):
        parse_cookie_header("   ")


def test_fetch_web_logon_info() -> None:
    data = {
        "logged_in": True,
        "token": "tok",
        "account_name": "alice",
        "steamid": "76561198000000000",
    }
    session = FakeSession(FakeResponse(data=data))

    info = fetch_web_logon_info("steamLoginSecure=abc", session=session)

    assert info.token == "tok"
    assert info.account_name == "alice"
    assert info.steam_id == 76561198000000000
    assert session.cookies.get("steamLoginSecure") == "abc"
    assert session.urls == ["https://steamcommunity.com/chat/clientjstoken"]


@pytest.mark.parametrize(
    "data",
    [
        {"logged_in": False},
        {"logged_in": True},
        {"logged_in": True, "token": "t", "account_name": "a", "steamid": "nope"},
    ],
)
def test_fetch_web_logon_info_rejects_bad_responses(data) -> None:
    session = FakeSession(FakeResponse(data=data))
    with pytest.raises(CookieError):
        fetch_web_logon_info("steamLoginSecure=abc", session=session)


def test_fetch_web_logon_info_reports_http_errors() -> None:
    session = FakeSession(FakeResponse(status_code=500))
    with pytest.raises(CookieError, match="HTTP 500"):
        fetch_web_logon_info("steamLoginSecure=abc", session=session)


def test_fetch_web_logon_info_requires_steam_login_secure() -> None:
    with pytest.raises(CookieError, match="steamLoginSecure"):
        fetch_web_logon_info({"sessionid": "abc"}, session=FakeSession(FakeResponse()))
