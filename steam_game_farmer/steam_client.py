# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Steam connection backend built on ValvePython's ``steam`` library."""

from __future__ import annotations

import os

# The protobuf modules bundled with the steam library were generated with an
# old protoc. Newer protobuf runtimes refuse to load them unless the pure
# Python implementation is selected. This must happen before protobuf or
# steam is imported.
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import asyncio
import contextlib
import getpass
import json
import secrets
import socket
import sys
import time
import types
from base64 import b64encode, urlsafe_b64decode
from collections.abc import Callable
from pathlib import Path

import requests
from eventemitter import EventEmitter
from google.protobuf.descriptor import FieldDescriptor
from steam.client import SteamClient
from steam.core.crypto import pkcs1v15_encrypt, rsa_publickey
from steam.core.msg import MsgProto
from steam.enums import EOSType, EPersonaState, EResult
from steam.enums.emsg import EMsg
from steam.steamid import SteamID

# protobuf >= 4 removed google.protobuf.service, which steam's bundled auth
# protobufs still import. A minimal shim lets them load.
if "google.protobuf.service" not in sys.modules:
    try:
        import google.protobuf.service  # noqa: F401
    except ImportError:
        _service_shim = types.ModuleType("google.protobuf.service")
        _service_shim.Service = type("Service", (), {})
        sys.modules["google.protobuf.service"] = _service_shim

from . import STEAM_CLIENT_USER_AGENT
from .console import Console
from .cookies import WebLogonInfo, fetch_web_logon_info
from .errors import SteamLoginError
from .i18n import _
from .profile import fetch_profile
from .ws_connection import WebsocketConnection, fetch_websocket_servers

# protobuf >= 7 removed FieldDescriptor.label, which steam's message helpers
# still read. Restore it as a property derived from the modern API.
if not hasattr(FieldDescriptor, "label"):
    FieldDescriptor.label = property(
        lambda self: (
            FieldDescriptor.LABEL_REPEATED
            if self.is_repeated
            else FieldDescriptor.LABEL_OPTIONAL
        )
    )

LOGIN_TOKEN_FILE = "refresh_token"


def machine_name() -> str:
    """The computer name, like the real Steam client reports it."""
    try:
        name = socket.gethostname().strip()
    except OSError:
        name = ""
    return name or "steam-game-farmer"

CodeProvider = Callable[[bool, bool], str]

# Steam auth enums (steammessages_auth.proto)
PLATFORM_STEAM_CLIENT = 1
PERSISTENCE_PERSISTENT = 1
GUARD_EMAIL_CODE = 2
GUARD_DEVICE_CODE = 3
GUARD_DEVICE_CONFIRMATION = 4


def steam_id_from_token(token: str) -> int:
    """Read the SteamID from a Steam refresh token (JWT) without verifying it."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return int(json.loads(urlsafe_b64decode(payload)).get("sub") or 0)
    except (IndexError, ValueError, AttributeError):
        return 0


FINALIZE_LOGIN_URL = "https://login.steampowered.com/jwt/finalizelogin"
WEB_LOGIN_REDIRECT = "https://steamcommunity.com/login/home/?goto="

_STEAM_HOST_SUFFIXES = (
    ".steampowered.com",
    ".steamcommunity.com",
    ".steam.tv",
)


def _is_steam_url(url: str) -> bool:
    """True for https URLs on Steam's own domains."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme == "https"
        and (
            host in ("steampowered.com", "steamcommunity.com", "steam.tv")
            or host.endswith(_STEAM_HOST_SUFFIXES)
        )
    )


def parse_finalize_login(payload: dict) -> list[dict]:
    """Validate a ``jwt/finalizelogin`` response; returns transfer_info."""
    if payload.get("error"):
        raise SteamLoginError(
            _("Steam refused the web login: {error}").format(
                error=payload.get("error")
            )
        )
    transfers = payload.get("transfer_info")
    if not transfers:
        raise SteamLoginError(_("Steam returned a malformed web login response."))
    return transfers


def _emit_now(self, event, *args, **kwargs):
    """Dispatch listeners synchronously.
    
    The installed eventemitter routes listeners through
    ``asyncio.loop.call_soon``. No asyncio loop runs in this application (the
    Steam client uses gevent), so events would silently never fire. The steam
    library expects the old synchronous behaviour."""
    listeners = list(self._listeners.get(event, ())) + list(self._once.get(event, ()))
    self._once[event] = []
    for listener in listeners:
        listener(*args, **kwargs)
    return self


def _remove_all_listeners(self, event=None):
    """Tolerant version of eventemitter's remove_all_listeners.
    
    The installed release raises KeyError when no listener was ever added for
    the event, which the steam library hits while cleaning up jobs."""
    from collections import defaultdict

    if event is None:
        self._listeners = defaultdict(list)
        self._once = defaultdict(list)
    else:
        self._listeners.pop(event, None)
        self._once.pop(event, None)


EventEmitter.remove_all_listeners = _remove_all_listeners


class _CompatSteamClient(SteamClient):
    """SteamClient with EventEmitter initialised for the installed release.
    
    ``CMClient.__init__`` registers event listeners before anything calls
    ``EventEmitter.__init__``. Older eventemitter releases tolerated that,
    current ones keep their state in attributes created by ``__init__``.
    
    The installed steam release also calls ``wait_event`` although the
    eventemitter mixin no longer provides it, so it is implemented here."""

    # The steam library calls count_listeners(); eventemitter only has count().
    count_listeners = EventEmitter.count

    def __init__(self) -> None:
        loop = asyncio.new_event_loop()
        EventEmitter.__init__(self, loop)
        SteamClient.__init__(self)
        # Shadow CMClient.emit (which would delegate to eventemitter's
        # asyncio-based dispatch) with synchronous dispatch.
        self.emit = types.MethodType(_emit_now, self)
        # Sub-objects like the friend list are EventEmitters too, but their
        # __init__ never initialises the emitter state.
        friends = getattr(self, "friends", None)
        if isinstance(friends, EventEmitter):
            EventEmitter.__init__(friends, loop)
            friends.emit = types.MethodType(_emit_now, friends)
        self.connection = WebsocketConnection()
        self._websocket_servers: list[tuple[str, int]] | None = None

    def connect(self, retry=0, delay=0):
        if not self.connected and not self._connecting:
            # The stock library bootstraps the legacy TCP CM list; current
            # Steam CMs reject logons over TCP, so use the WebSocket list.
            self.connection = WebsocketConnection()
            if self._websocket_servers is None:
                try:
                    self._websocket_servers = fetch_websocket_servers()
                except (requests.RequestException, ValueError, KeyError) as exc:
                    raise SteamLoginError(
                        f"Could not fetch the Steam WebSocket server list: {exc}"
                    ) from exc
            self.cm_servers.merge_list(self._websocket_servers)

        ok = super().connect(retry=retry, delay=delay)
        if ok:
            # WebSocket CMs are TLS-secured; there is no ChannelEncrypt exchange.
            self.channel_secured = True
        return ok

    def wait_event(self, event, timeout=None, raises=False):
        """Wait for ``event`` and return its emitted arguments as a tuple.
        
        Returns ``None`` on timeout, or raises :class:`gevent.Timeout` when
        ``raises`` is true. The wait is gevent-based so the connection's
        receive loop keeps running."""
        from gevent import Timeout
        from gevent.event import Event as GeventEvent

        flag = GeventEvent()
        response = []

        def listener(*args):
            response.append(args)
            flag.set()

        self.once(event, listener)
        try:
            if not flag.wait(timeout):
                if raises:
                    raise Timeout(timeout)
                return None
            return response[0]
        finally:
            self.remove_listener(event, listener)


class SteamBackend:
    """Owns the Steam connection and the "games played" state."""

    def __init__(
        self,
        config_dir: Path,
        console: Console,
        code_provider: CodeProvider | None = None,
        resume_delay: float = 20.0,
        save_token: bool = True,
    ) -> None:
        self.console = console
        self.config_dir = Path(config_dir)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self._code_provider = code_provider
        self.resume_delay = float(resume_delay)
        self.save_login_token = save_token

        self.client = _CompatSteamClient()
        self.client.set_credential_location(str(self.config_dir))

        self._current_games: list[int] = []
        self._sent_games: list[int] = []
        self._playing_blocked = False
        self._playing_app = 0
        self._resume_at: float | None = None
        self._cookie_session = None
        self._web_session = None
        self._username = ""
        self._refresh_token: str | None = None
        self._steam_id = 0
        self._last_logon_at = 0.0
        self._quick_kicks = 0
        self._login_token_path = self.config_dir / LOGIN_TOKEN_FILE
        self._register_handlers()

    # -- login ---------------------------------------------------------

    def _register_handlers(self) -> None:
        self.client.on(EMsg.ClientPlayingSessionState, self._on_playing_session_state)

    def _on_playing_session_state(self, message) -> None:
        """Another Steam session started or stopped playing a game."""
        blocked = bool(message.body.playing_blocked)
        app_id = int(message.body.playing_app)
        was_blocked = self._playing_blocked
        self._playing_blocked = blocked
        self._playing_app = app_id

        if blocked and not was_blocked:
            self._clear_games_played()
            if app_id:
                self.console.warn(
                    _(
                        "A game is running in another Steam session "
                        "(app {app_id}); idling pauses."
                    ).format(app_id=app_id)
                )
            else:
                self.console.warn(
                    _("A game is running in another Steam session; idling pauses.")
                )
            self._resume_at = None
        elif not blocked and was_blocked:
            self._resume_at = time.monotonic() + self.resume_delay
            self.console.info(
                _(
                    "The other Steam session stopped playing; "
                    "resuming in {seconds} seconds."
                ).format(seconds=int(self.resume_delay))
            )

    def _read_login_token(self) -> str | None:
        try:
            return self._login_token_path.read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    def _save_login_token(self, token: str) -> None:
        try:
            self._login_token_path.write_text(token, encoding="utf-8")
            self._login_token_path.chmod(0o600)
        except OSError as exc:
            self.console.warn(f"Could not save the Steam session token: {exc}")

    def _forget_login_token(self) -> None:
        try:
            self._login_token_path.unlink()
        except OSError:
            pass

    def has_saved_token(self) -> bool:
        return bool(self._read_login_token())

    def login_with_saved_token(self, username: str) -> bool:
        """Log in with the stored session token.
        
        Returns False when there is no token or Steam rejects it."""
        token = self._read_login_token()
        if not token:
            return False

        steam_id = steam_id_from_token(token)
        if not steam_id:
            self._forget_login_token()
            return False

        self._username = username
        self.console.info("Trying the saved Steam session token...")
        try:
            self._token_logon(token, steam_id)
        except SteamLoginError as exc:
            self.console.warn(f"Saved session token was rejected ({exc}).")
            self._forget_login_token()
            return False
        return True

    def login(self, username: str, password: str | None = None) -> None:
        self._username = username

        if self.login_with_saved_token(username):
            self.console.success(f"Logged in to Steam as {username}.")
            return

        if password is None:
            password = os.environ.get("STEAM_PASSWORD")
        if password is None:
            password = getpass.getpass(f"Steam password for {username}: ")

        token, steam_id = self._modern_auth(username, password)
        if self.save_login_token:
            self._save_login_token(token)
        self._token_logon(token, steam_id)
        self.console.success(f"Logged in to Steam as {username}.")

    @staticmethod
    def _um_result(response) -> EResult:
        if response is None or not getattr(response, "proto", False):
            return EResult.Fail
        result = int(getattr(response.header, "eresult", 0) or 0)
        return EResult(result) if result > 1 else EResult.OK

    # ServiceMethodCallFromClientNonAuthed - missing from the old EMsg enum.
    NONAUTHED_SERVICE_CALL = 9804
    CLIENT_HELLO = 9805

    def _send_client_hello(self) -> None:
        """Announce the protocol version, as current Steam clients do."""
        from steam.protobufs.steammessages_clientserver_login_pb2 import (
            CMsgClientHello,
        )

        EMsg._value2member_map_.setdefault(self.CLIENT_HELLO, self.CLIENT_HELLO)
        message = MsgProto(self.CLIENT_HELLO, parse=False)
        message.body = CMsgClientHello(protocol_version=65580)
        self.client.send(message)

    def _send_um_unauthed(self, method_name: str, params: dict, timeout: float = 30):
        """Call a Steam service method before being logged on."""
        from gevent.event import Event as GeventEvent
        from steam.core.msg import get_um
        from steam.utils.proto import proto_fill_from_dict

        proto = get_um(method_name)
        if proto is None:
            raise SteamLoginError(f"Unknown Steam method: {method_name}")

        EMsg._value2member_map_.setdefault(
            self.NONAUTHED_SERVICE_CALL, self.NONAUTHED_SERVICE_CALL
        )
        message = MsgProto(self.NONAUTHED_SERVICE_CALL, parse=False)
        message.header.target_job_name = method_name
        message.body = proto()
        proto_fill_from_dict(message.body, params)

        # Register before sending: the response can arrive very quickly.
        flag = GeventEvent()
        received = []

        def listener(response):
            received.append(response)
            flag.set()

        self.client.once(method_name, listener)
        try:
            self.client.send_job(message)
            if not flag.wait(timeout):
                return None
            return received[0]
        finally:
            self.client.remove_listener(method_name, listener)

    def _modern_auth(self, username: str, password: str) -> tuple[str, int]:
        """Authenticate with Steam's OAuth flow; returns (refresh token, steam id)."""
        from steam.protobufs import steammessages_auth_pb2  # noqa: F401 - registers UMs

        result = self.client._pre_login()
        if result != EResult.OK:
            name = getattr(result, "name", str(result))
            raise SteamLoginError(
                _("Could not connect to Steam: {result}").format(result=name)
            )
        self._send_client_hello()

        response = self._send_um_unauthed(
            "Authentication.GetPasswordRSAPublicKey#1",
            {"account_name": username},
        )
        if (
            self._um_result(response) != EResult.OK
            or not getattr(response.body, "publickey_mod", "")
        ):
            raise SteamLoginError(
                _("Steam did not return a login key. Wait a minute and try again.")
            )

        key = rsa_publickey(
            int(response.body.publickey_mod, 16),
            int(response.body.publickey_exp, 16),
        )
        encrypted = b64encode(
            pkcs1v15_encrypt(key, password.encode("utf-8"))
        ).decode("ascii")

        response = self._send_um_unauthed(
            "Authentication.BeginAuthSessionViaCredentials#1",
            {
                "account_name": username,
                "encrypted_password": encrypted,
                "encryption_timestamp": response.body.timestamp,
                "remember_login": True,
                "persistence": PERSISTENCE_PERSISTENT,
                "platform_type": PLATFORM_STEAM_CLIENT,
                "website_id": "Unknown",
                "device_details": {
                    "device_friendly_name": machine_name(),
                    "platform_type": PLATFORM_STEAM_CLIENT,
                    "os_type": -1,
                    "gaming_device_type": 1,
                },
            },
        )
        result = self._um_result(response)
        if result != EResult.OK:
            name = getattr(result, "name", str(result))
            raise SteamLoginError(
                _("Steam rejected the username or password ({result}).").format(
                    result=name
                )
            )

        begin = response.body
        client_id = begin.client_id
        request_id = begin.request_id
        steam_id = int(begin.steamid)
        interval = max(int(begin.interval or 5), 1)
        guard_types = {
            confirmation.confirmation_type for confirmation in begin.allowed_confirmations
        }

        mismatch = False
        if GUARD_DEVICE_CONFIRMATION in guard_types:
            self.console.info(
                _(
                    "You can also approve the login in the Steam mobile app "
                    "instead of entering a code."
                )
            )
        while guard_types & {GUARD_EMAIL_CODE, GUARD_DEVICE_CODE}:
            is_2fa = GUARD_DEVICE_CODE in guard_types
            code = self._request_code(is_2fa=is_2fa, mismatch=mismatch)
            response = self._send_um_unauthed(
                "Authentication.UpdateAuthSessionWithSteamGuardCode#1",
                {
                    "client_id": client_id,
                    "steamid": steam_id,
                    "code": code.strip(),
                    "code_type": GUARD_DEVICE_CODE if is_2fa else GUARD_EMAIL_CODE,
                },
            )
            result = self._um_result(response)
            if result == EResult.OK:
                break
            if result == EResult.DuplicateRequest:
                # The code was already accepted for this session (for
                # example after a double submit) - poll for the result.
                break
            if result in (
                EResult.InvalidLoginAuthCode,
                EResult.TwoFactorCodeMismatch,
                EResult.AccountLoginDeniedNeedTwoFactor,
                EResult.AccountLogonDenied,
            ):
                mismatch = True
                continue
            name = getattr(result, "name", str(result))
            raise SteamLoginError(
                _("Steam Guard code was rejected ({result}).").format(result=name)
            )

        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            response = self._send_um_unauthed(
                "Authentication.PollAuthSessionStatus#1",
                {"client_id": client_id, "request_id": request_id},
            )
            if response is not None and response.body is not None:
                if response.body.new_client_id:
                    client_id = response.body.new_client_id
                if response.body.refresh_token:
                    return response.body.refresh_token, steam_id
            self.client.sleep(interval)

        raise SteamLoginError(_("The Steam login timed out. Try again."))

    def _token_logon(self, token: str, steam_id: int) -> None:
        """Log on to the CM with a refresh token (the modern client way)."""
        result = self.client._pre_login()
        if result != EResult.OK:
            name = getattr(result, "name", str(result))
            raise SteamLoginError(
                _("Could not connect to Steam: {result}").format(result=name)
            )

        if self._username:
            self.client.username = self._username

        message = MsgProto(EMsg.ClientLogon)
        message.header.steamid = SteamID(steam_id)
        message.body.protocol_version = 65580
        message.body.client_os_type = int(EOSType.Windows10)
        message.body.client_language = "english"
        message.body.chat_mode = 2
        message.body.machine_name = machine_name()
        message.body.supports_rate_limit_response = True
        message.body.should_remember_password = True
        message.body.access_token = token
        self.client.send(message)

        response = self.client.wait_msg(EMsg.ClientLogOnResponse, timeout=30)
        if response is not None:
            result = EResult(response.body.eresult)
            extended = getattr(response.body, "eresult_extended", 0) or 0
        else:
            result = EResult.Fail
            extended = 0
        if result != EResult.OK:
            name = getattr(result, "name", str(result))
            suffix = f" (extended result: {extended})" if extended else ""
            raise SteamLoginError(
                _("Steam login failed: {result}{suffix}").format(
                    result=name, suffix=suffix
                )
            )

        self.client.sleep(0.5)
        self._refresh_token = token
        self._steam_id = steam_id
        self._last_logon_at = time.monotonic()


    def _request_code(self, is_2fa: bool, mismatch: bool) -> str:
        if self._code_provider is not None:
            return self._code_provider(is_2fa, mismatch)
        if mismatch:
            self.console.warn("That Steam Guard code was not accepted, try again.")
        prompt = "Steam Guard mobile code" if is_2fa else "Steam Guard email code"
        try:
            return input(f"{prompt}: ").strip()
        except EOFError as exc:
            raise SteamLoginError(
                "Steam Guard code required, but stdin is not interactive."
            ) from exc

    def login_with_cookies(self, cookie_text: str) -> None:
        """Log in by exchanging Steam Community browser cookies."""
        session = requests.Session()
        info = fetch_web_logon_info(cookie_text, session=session)
        self._cookie_session = session
        self._web_logon(info)
        self.console.success(f"Logged in to Steam as {info.account_name} (cookies).")

    def _web_logon(self, info: WebLogonInfo, attempts: int = 3) -> None:
        transient = {EResult.ServiceUnavailable, EResult.TryAnotherCM, EResult.Fail}

        for attempt in range(1, attempts + 1):
            result = self.client._pre_login()
            if result != EResult.OK:
                name = getattr(result, "name", str(result))
                raise SteamLoginError(f"Could not connect to Steam: {name}")

            self.client.username = info.account_name
            self.client.steam_id = SteamID(info.steam_id)

            message = MsgProto(EMsg.ClientLogon)
            message.header.steamid = SteamID(info.steam_id)
            message.body.protocol_version = 65580
            message.body.chat_mode = 2
            # Values used by node-steam-user for cookie/web logons.
            message.body.client_os_type = 4294966596
            message.body.ui_mode = 4
            message.body.web_logon_nonce = info.token
            message.body.account_name = info.account_name
            self.client.send(message)

            response = self.client.wait_msg(EMsg.ClientLogOnResponse, timeout=30)
            if response is not None:
                result = EResult(response.body.eresult)
                extended = getattr(response.body, "eresult_extended", 0) or 0
            else:
                result = EResult.Fail
                extended = 0
            if result == EResult.OK:
                self.client.sleep(0.5)
                self._steam_id = int(info.steam_id)
                self._last_logon_at = time.monotonic()
                return

            name = getattr(result, "name", str(result))
            if result not in transient or attempt == attempts:
                suffix = f" (extended result: {extended})" if extended else ""
                raise SteamLoginError(
                    f"Steam login with browser cookies failed: {name}{suffix}"
                )

            self.console.warn(
                f"Steam returned {name}; retrying ({attempt}/{attempts - 1})..."
            )
            if self.client.connected:
                self.client.disconnect()
            self.client.sleep(min(5 * attempt, 15))

    # -- connection ----------------------------------------------------

    @property
    def steam_id(self) -> int:
        """The logged-in SteamID, remembered across disconnects."""
        return self._steam_id or int(self.client.steam_id or 0)

    @property
    def current_token(self) -> str | None:
        """The refresh token of the current session, if any."""
        return self._refresh_token

    @property
    def current_games(self) -> list[int]:
        """App ids currently reported as being played."""
        return list(self._sent_games)

    def set_invisible(self) -> None:
        """Appear offline in chat while the idler is running."""
        self.client.change_status(persona_state=EPersonaState.Invisible)

    def web_session(self):
        """A requests session carrying Steam Community cookies."""
        if self._cookie_session is not None:
            return self._cookie_session
        if self._web_session is None:
            # Cache it: the cookies stay valid for a while, and creating it
            # needs network access.
            if self._refresh_token:
                self._web_session = self._web_session_from_token()
            else:
                self._web_session = self.client.get_web_session()
        if self._web_session is None:
            raise SteamLoginError(
                _("Could not create a Steam web session.")
            )
        return self._web_session

    def _web_session_from_token(self) -> requests.Session:
        """Mint Steam Community cookies from the refresh token.
        
        This is the modern flow (login.steampowered.com/jwt/finalizelogin)
        used by node-steam-session: the legacy CM nonce messages are no
        longer answered by Steam."""
        session = requests.Session()
        session_id = secrets.token_hex(12)
        response = session.post(
            FINALIZE_LOGIN_URL,
            data={
                "nonce": self._refresh_token,
                "sessionid": session_id,
                "redir": WEB_LOGIN_REDIRECT,
            },
            timeout=30,
            headers={"User-Agent": STEAM_CLIENT_USER_AGENT},
        )
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError as exc:
            raise SteamLoginError(
                _("Steam returned a malformed web login response.")
            ) from exc

        transfers = parse_finalize_login(payload)
        steam_id = str(payload.get("steamID") or self._steam_id)

        for transfer in transfers:
            url = str(transfer.get("url") or "")
            if not _is_steam_url(url):
                # Never post to a host outside Steam, whatever the response says.
                self.console.warn(
                    f"Ignoring an unexpected transfer URL: {url}"
                )
                continue
            body = {"steamID": steam_id}
            body.update(transfer.get("params") or {})
            for _attempt in range(3):
                try:
                    result = session.post(url, data=body, timeout=30)
                    if result.status_code < 400:
                        break
                except requests.RequestException:
                    pass
                time.sleep(1)

        for domain in ("steamcommunity.com", "store.steampowered.com", "help.steampowered.com"):
            session.cookies.set("sessionid", session_id, domain=domain)
            session.cookies.set("Steam_Language", "english", domain=domain)
            session.cookies.set("birthtime", "-3333", domain=domain)
        return session

    def idle_paused(self) -> bool:
        """True while another session plays a game (including the cooldown)."""
        if self._playing_blocked:
            return True
        return self._resume_at is not None and time.monotonic() < self._resume_at

    def set_games(self, app_ids) -> None:
        ids = [int(app_id) for app_id in app_ids]
        self._current_games = ids
        if ids and self.idle_paused():
            self._clear_games_played()
            return
        self._send_games(ids)

    def _send_games(self, ids: list[int]) -> None:
        if ids == self._sent_games:
            return
        self.client.games_played(list(ids))
        self._sent_games = list(ids)

    def _clear_games_played(self) -> None:
        if self._sent_games:
            self.client.games_played([])
            self._sent_games = []

    def _resume_games(self) -> None:
        if not self.idle_paused() and self._current_games != self._sent_games:
            self._send_games(list(self._current_games))

    def wait(self, seconds: float) -> None:
        """Sleep without starving the Steam connection's message loop."""
        remaining = float(seconds)
        while remaining > 0:
            chunk = min(remaining, 5.0)
            self.client.sleep(chunk)
            remaining -= chunk
            if not self.client.connected:
                self._handle_disconnect()
            if self.idle_paused():
                self._clear_games_played()
            else:
                self._resume_games()

    def _handle_disconnect(self) -> None:
        """Reconnect and log on again after Steam dropped the session."""
        self.console.warn(_("Lost the connection to Steam, reconnecting..."))
        # Stop idling first: never report games while the session is gone.
        self._clear_games_played()

        # A quick kick right after logging on means something keeps taking
        # the session over; give up instead of reconnecting forever.
        if self._last_logon_at and time.monotonic() - self._last_logon_at < 60:
            self._quick_kicks += 1
        else:
            self._quick_kicks = 1
        if self._quick_kicks > 5:
            raise SteamLoginError(
                _(
                    "Steam keeps disconnecting this session. Stop the Steam "
                    "client or wait a while, then start idling again."
                )
            )

        self._wait_for_other_session_end()
        self._reconnect()
        self._relogin()

        # Give the CM a moment to deliver the playing-session state before
        # reporting games again, then double check.
        self.client.sleep(3)
        if self._fetch_playing_state():
            self._playing_blocked = True
            self._resume_at = None
        self._sent_games = []

    def _relogin(self) -> None:
        """Authenticate again after a reconnect with the original credentials."""
        if self._cookie_session is not None:
            cookies = {
                cookie.name: cookie.value for cookie in self._cookie_session.cookies
            }
            info = fetch_web_logon_info(cookies, session=self._cookie_session)
            self._web_logon(info)
            return

        if self._refresh_token:
            steam_id = self._steam_id or steam_id_from_token(self._refresh_token)
            self._token_logon(self._refresh_token, steam_id)
            return

        raise SteamLoginError(
            _("Cannot reconnect: no saved credentials. Log in again.")
        )

    def _fetch_playing_state(self) -> bool | None:
        """Is the account running a game elsewhere? None if unknown."""
        # client.steam_id is cleared by the library on every disconnect, so
        # use the id remembered at login time.
        steam_id = self._steam_id or int(self.client.steam_id or 0)
        if not steam_id:
            return None
        try:
            profile = fetch_profile(self.web_session(), steam_id)
        except Exception:  # noqa: BLE001 - best effort check
            return None
        return bool(profile.in_game)

    def _wait_for_other_session_end(self) -> None:
        """Wait while the Steam client plays a game before reconnecting."""
        announced = False
        while True:
            playing = self._fetch_playing_state()
            if playing is None or not playing:
                break
            if not announced:
                self.console.warn(
                    _(
                        "A game is running in another Steam session; "
                        "waiting before reconnecting."
                    )
                )
                announced = True
            self.client.sleep(10)

        if announced:
            self.console.info(
                _("Waiting {seconds} seconds before reconnecting.").format(
                    seconds=int(self.resume_delay)
                )
            )
            self.client.sleep(self.resume_delay)

    def pump(self, seconds: float = 0.5) -> None:
        """Run the Steam connection's event loop for a moment (worker thread only)."""
        self.client.sleep(seconds)

    def _reconnect(self) -> None:
        for attempt in range(1, 6):
            try:
                self.client.reconnect()
            except Exception as exc:  # noqa: BLE001 - library raises broadly
                self.console.warn(f"Reconnect attempt {attempt} failed: {exc}")
            if self.client.connected:
                self.console.success(_("Reconnected to Steam."))
                return
            self.client.sleep(5)
        raise SteamLoginError("Lost the Steam connection and could not reconnect.")

    def forget_saved_login(self) -> None:
        """Delete the stored session token so the next start needs a login."""
        self._forget_login_token()

    # -- shutdown ------------------------------------------------------

    def close(self) -> None:
        with contextlib.suppress(Exception):
            if self.client.logged_on:
                self.client.games_played([])
        with contextlib.suppress(Exception):
            self.client.logout()
