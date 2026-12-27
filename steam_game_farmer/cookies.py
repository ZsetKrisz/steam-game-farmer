# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Logging in with Steam Community browser cookies.

``steamLoginSecure`` (and optionally ``sessionid``) can be copied from a
logged-in browser.  Steam's ``clientjstoken`` endpoint exchanges them for a
short-lived web logon token, which the Steam client protocol accepts in
``CMsgClientLogon.web_logon_nonce``.  This is the same flow used by
node-steam-user and SteamKit-based tools.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from http.cookies import CookieError as StdCookieError
from http.cookies import SimpleCookie

import requests

from . import STEAM_CLIENT_USER_AGENT
from .errors import CookieError

CLIENT_JS_TOKEN_URL = "https://steamcommunity.com/chat/clientjstoken"
USER_AGENT = STEAM_CLIENT_USER_AGENT


@dataclass(frozen=True)
class WebLogonInfo:
    token: str
    account_name: str
    steam_id: int


def parse_cookie_header(text: str) -> dict[str, str]:
    """Parse ``sessionid=...; steamLoginSecure=...`` into a dict."""
    text = (text or "").strip()
    if text.lower().startswith("cookie:"):
        text = text[len("cookie:") :].strip()
    text = text.replace("\r", "").replace("\n", " ").strip()
    if not text:
        raise CookieError("No cookies were given.")

    jar = SimpleCookie()
    try:
        jar.load(text)
    except StdCookieError as exc:
        raise CookieError(f"Could not parse the cookie string: {exc}") from exc

    cookies = {name: morsel.value for name, morsel in jar.items()}
    if "steamLoginSecure" not in cookies:
        raise CookieError(
            "The steamLoginSecure cookie is required "
            "(sessionid alone is not enough to log in)."
        )
    return cookies


def build_cookie_header(steam_login_secure: str, sessionid: str = "") -> str:
    """Build a cookie header from the two values entered separately.
    
    Each value may be given raw or with its ``name=`` prefix."""
    secure = (steam_login_secure or "").strip()
    sid = (sessionid or "").strip()

    if secure.lower().startswith("steamloginsecure="):
        secure = secure[len("steamLoginSecure=") :].strip()
    if sid.lower().startswith("sessionid="):
        sid = sid[len("sessionid=") :].strip()

    if not secure:
        raise CookieError("The steamLoginSecure cookie is required.")

    parts = []
    if sid:
        parts.append(f"sessionid={sid}")
    parts.append(f"steamLoginSecure={secure}")
    return "; ".join(parts)


def fetch_web_logon_info(
    cookies: str | Mapping[str, str],
    session: requests.Session | None = None,
    timeout: float = 30,
) -> WebLogonInfo:
    """Exchange Steam Community cookies for a web logon token."""
    if isinstance(cookies, str):
        cookies = parse_cookie_header(cookies)
    if "steamLoginSecure" not in cookies:
        raise CookieError("The steamLoginSecure cookie is required.")

    session = session if session is not None else requests.Session()
    for name, value in cookies.items():
        session.cookies.set(name, value, domain="steamcommunity.com")

    try:
        response = session.get(
            CLIENT_JS_TOKEN_URL, timeout=timeout, headers={"User-Agent": USER_AGENT}
        )
    except requests.RequestException as exc:
        raise CookieError(f"Could not reach Steam Community: {exc}") from exc

    if response.status_code != 200:
        raise CookieError(
            f"Steam Community returned HTTP {response.status_code} "
            "during the cookie check."
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise CookieError(
            "Steam Community returned an unexpected response during the cookie check."
        ) from exc

    if not data.get("logged_in"):
        raise CookieError(
            "Steam says those cookies are not logged in (they may have expired)."
        )

    token = data.get("token") or ""
    account_name = data.get("account_name") or ""
    steam_id = data.get("steamid") or ""
    if not token or not account_name or not steam_id:
        raise CookieError("Steam returned an incomplete cookie login response.")

    try:
        steam_id_int = int(steam_id)
    except (TypeError, ValueError) as exc:
        raise CookieError("Steam returned an invalid SteamID.") from exc

    return WebLogonInfo(
        token=token, account_name=account_name, steam_id=steam_id_int
    )
