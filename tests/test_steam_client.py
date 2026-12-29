# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import io

import gevent
import pytest
import requests
from gevent import Timeout
from steam.enums import EPersonaState, EResult

from steam_game_farmer.console import Console
from steam_game_farmer.cookies import WebLogonInfo
from steam_game_farmer.errors import SteamLoginError
from steam_game_farmer.steam_client import SteamBackend

STEAM_ID = 76561198000000000


@pytest.fixture
def backend(tmp_path) -> SteamBackend:
    return SteamBackend(tmp_path, Console(color=False, stream=io.StringIO()))


class FakeLogonResponse:
    def __init__(self, result: EResult) -> None:
        self.body = type("Body", (), {"eresult": result})()


class FakePlayingState:
    def __init__(self, blocked: bool, app_id: int = 0) -> None:
        self.body = type(
            "Body", (), {"playing_blocked": blocked, "playing_app": app_id}
        )()


def test_initial_playing_state_does_not_delay_idling(backend) -> None:
    backend._on_playing_session_state(FakePlayingState(False, 0))
    assert backend.idle_paused() is False


def test_playing_session_state_pauses_and_resumes(backend, monkeypatch) -> None:
    now = [1000.0]
    sent = []
    monkeypatch.setattr("steam_game_farmer.steam_client.time.monotonic", lambda: now[0])
    monkeypatch.setattr(backend.client, "games_played", sent.append)
    monkeypatch.setattr(backend.client, "sleep", lambda seconds: None)
    monkeypatch.setattr(backend.client, "connected", True)

    backend.set_games([440])
    assert sent == [[440]]

    backend._on_playing_session_state(FakePlayingState(True, 440))
    assert backend.idle_paused() is True
    backend.wait(1)
    assert sent == [[440], []]  # stops reporting games while blocked

    backend.set_games([570])  # remembered, but not sent while paused
    assert sent == [[440], []]

    backend._on_playing_session_state(FakePlayingState(False, 440))
    backend.wait(1)  # still inside the cooldown
    assert sent == [[440], []]

    now[0] += 21
    backend.wait(1)
    assert sent == [[440], [], [570]]


def test_fetch_playing_state_survives_disconnect(backend, monkeypatch) -> None:
    backend._steam_id = 76561198000000000
    backend.client.steam_id = 0  # the library clears this on disconnect
    calls = []

    class FakeProfile:
        in_game = "Portal 2"

    monkeypatch.setattr(backend, "web_session", lambda: None)
    monkeypatch.setattr(
        "steam_game_farmer.steam_client.fetch_profile",
        lambda session, steam_id: calls.append(steam_id) or FakeProfile(),
    )

    assert backend._fetch_playing_state() is True
    assert calls == [76561198000000000]


def test_wait_relogs_after_reconnect(backend, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(backend.client, "connected", False)
    monkeypatch.setattr(backend.client, "sleep", lambda seconds: None)
    monkeypatch.setattr(backend, "_fetch_playing_state", lambda: False)
    monkeypatch.setattr(backend, "_reconnect", lambda: calls.append("reconnect"))
    monkeypatch.setattr(backend, "_relogin", lambda: calls.append("relogin"))

    backend.wait(1)

    assert calls == ["reconnect", "relogin"]


def test_wait_gives_up_on_repeated_quick_kicks(backend, monkeypatch) -> None:
    monkeypatch.setattr(backend.client, "connected", False)
    monkeypatch.setattr(backend.client, "sleep", lambda seconds: None)
    monkeypatch.setattr(backend, "_fetch_playing_state", lambda: False)
    monkeypatch.setattr(backend, "_reconnect", lambda: None)
    monkeypatch.setattr(backend, "_relogin", lambda: None)
    monkeypatch.setattr(
        "steam_game_farmer.steam_client.time.monotonic", lambda: 1010.0
    )
    backend._last_logon_at = 1000.0

    with pytest.raises(SteamLoginError, match="keeps disconnecting"):
        for _ in range(6):
            backend.wait(1)



def test_parse_finalize_login() -> None:
    from steam_game_farmer.steam_client import parse_finalize_login

    transfers = [{"url": "https://store.steampowered.com/login/transfer", "params": {"a": "1"}}]
    assert parse_finalize_login({"transfer_info": transfers}) == transfers


def test_parse_finalize_login_errors() -> None:
    from steam_game_farmer.steam_client import parse_finalize_login

    with pytest.raises(SteamLoginError, match="refused"):
        parse_finalize_login({"error": 8})
    with pytest.raises(SteamLoginError, match="malformed"):
        parse_finalize_login({})


def test_web_session_uses_finalize_login(backend, monkeypatch) -> None:
    backend._refresh_token = "tok"
    backend._steam_id = 76561198000000000
    posts = []

    class FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            pass

        def json(self):
            return {
                "steamID": "76561198000000000",
                "transfer_info": [
                    {
                        "url": "https://steamcommunity.com/login/transfer",
                        "params": {"nonce": "n", "auth": "a"},
                    }
                ],
            }

    class FakeSession:
        def __init__(self) -> None:
            self.cookies = requests.cookies.RequestsCookieJar()

        def post(self, url, data=None, timeout=None, headers=None):
            posts.append((url, dict(data or {})))
            return FakeResponse()

    monkeypatch.setattr(
        "steam_game_farmer.steam_client.requests.Session", FakeSession
    )
    monkeypatch.setattr(
        "steam_game_farmer.steam_client.secrets.token_hex", lambda n: "sid"
    )

    session = backend._web_session_from_token()

    assert posts[0][0] == "https://login.steampowered.com/jwt/finalizelogin"
    assert posts[0][1]["nonce"] == "tok"
    assert posts[0][1]["sessionid"] == "sid"
    assert posts[1][1] == {
        "steamID": "76561198000000000",
        "nonce": "n",
        "auth": "a",
    }
    assert session.cookies.get("sessionid", domain="steamcommunity.com") == "sid"


def test_web_session_reports_missing_session(backend, monkeypatch) -> None:
    backend._refresh_token = None
    backend.client.get_web_session = lambda: None

    with pytest.raises(SteamLoginError, match="web session"):
        backend.web_session()


def test_steam_id_from_token() -> None:
    import json
    from base64 import urlsafe_b64encode

    from steam_game_farmer.steam_client import steam_id_from_token

    def token(payload):
        part = urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        return f"header.{part}.signature"

    assert steam_id_from_token(token({"sub": "76561198000000000"})) == 76561198000000000
    assert steam_id_from_token("garbage") == 0
    assert steam_id_from_token(token({})) == 0


def test_login_with_saved_token(backend, monkeypatch, tmp_path) -> None:
    backend._login_token_path = tmp_path / "refresh_token"
    import json
    from base64 import urlsafe_b64encode

    payload = urlsafe_b64encode(json.dumps({"sub": "76561198000000000"}).encode()).decode().rstrip("=")
    backend._login_token_path.write_text(f"header.{payload}.sig")
    logged_in = []
    monkeypatch.setattr(
        backend, "_token_logon", lambda token, steam_id: logged_in.append(steam_id)
    )

    assert backend.login_with_saved_token("alice") is True
    assert logged_in == [76561198000000000]


def test_login_with_saved_token_rejected(backend, monkeypatch, tmp_path) -> None:
    backend._login_token_path = tmp_path / "refresh_token"
    import json
    from base64 import urlsafe_b64encode

    payload = urlsafe_b64encode(json.dumps({"sub": "76561198000000000"}).encode()).decode().rstrip("=")
    backend._login_token_path.write_text(f"header.{payload}.sig")

    def reject(token, steam_id):
        raise SteamLoginError("InvalidPassword")

    monkeypatch.setattr(backend, "_token_logon", reject)

    assert backend.login_with_saved_token("alice") is False
    assert not backend._login_token_path.exists()


def test_login_with_saved_token_without_token(backend, tmp_path) -> None:
    backend._login_token_path = tmp_path / "refresh_token"
    assert backend.login_with_saved_token("alice") is False


def test_relogin_with_refresh_token(backend, monkeypatch) -> None:
    backend._refresh_token = "tok"
    backend._steam_id = 76561198000000000
    relogged = []
    monkeypatch.setattr(
        backend, "_token_logon", lambda token, steam_id: relogged.append((token, steam_id))
    )

    backend._relogin()

    assert relogged == [("tok", 76561198000000000)]


def test_login_uses_saved_token(backend, monkeypatch, tmp_path) -> None:
    import json
    from base64 import urlsafe_b64encode

    payload = urlsafe_b64encode(json.dumps({"sub": "76561198000000000"}).encode()).decode().rstrip("=")
    backend._login_token_path = tmp_path / "refresh_token"
    backend._login_token_path.write_text(f"header.{payload}.sig")
    relogged = []
    monkeypatch.setattr(
        backend, "_token_logon", lambda token, steam_id: relogged.append(steam_id)
    )

    backend.login("alice")

    assert relogged == [76561198000000000]


def _fake_auth_response(backend, begin):
    """Stub _send_um_unauthed with canned responses for the auth flow."""
    from steam.protobufs import steammessages_auth_pb2 as auth

    rsa = auth.CAuthentication_GetPasswordRSAPublicKey_Response()
    rsa.publickey_mod = "ae8690240dd8bc9911af6c6bb4a7101e4c82898063c6bfcef28ee96652455f05094d1d13708126a5f8af5940e9ca55c9de0c6966ff6d649de00bc95bb63750fbfb44d31ba3c04c1d9ce14a88092d9bd800b1b90d0f6d71ebbb48908e61de65d168a711cc04a9d491238f81beacdcf6d127dd71aa2257981b05ec812cd2c62de8cc1998e5919bb326fbcbd2b6afdb7e59cf186063280ab96a90c909e7a587dfe0092cf565bd72011de12789496bfea0726ce586ba50c2f898ea62a9cabb8df72f7b651f2dfc42aa4f0bc54c7a162c353c6b9d2557545cf3f9bcb1550ef71ca67a1c74c3c9661f86175ced2e695e24eda734122532887407aae92aff3a6d5a402d"
    rsa.publickey_exp = "010001"
    rsa.timestamp = 832608800000

    poll = auth.CAuthentication_PollAuthSessionStatus_Response()
    poll.refresh_token = "refresh-token"

    responses = {
        "Authentication.GetPasswordRSAPublicKey#1": rsa,
        "Authentication.BeginAuthSessionViaCredentials#1": begin,
        "Authentication.PollAuthSessionStatus#1": poll,
    }
    calls = []

    def fake(method_name, params, timeout=30):
        calls.append((method_name, params))
        body = responses[method_name]
        header = type("Header", (), {"eresult": 1})()
        return type("Response", (), {"proto": True, "header": header, "body": body})()

    backend._send_um_unauthed = fake
    backend.client._pre_login = lambda: 1  # EResult.OK
    backend._send_client_hello = lambda: None
    backend.client.sleep = lambda seconds: None
    return calls


def _begin_response(guard_types=()):
    from steam.protobufs import steammessages_auth_pb2 as auth

    begin = auth.CAuthentication_BeginAuthSessionViaCredentials_Response()
    begin.client_id = 111
    begin.request_id = b"request-222"
    begin.interval = 0
    begin.steamid = 76561198000000000
    for guard_type in guard_types:
        begin.allowed_confirmations.add().confirmation_type = guard_type
    return begin


def test_modern_auth_polls_for_token(backend, monkeypatch) -> None:
    calls = _fake_auth_response(backend, _begin_response())

    token, steam_id = backend._modern_auth("alice", "secret")

    assert token == "refresh-token"
    assert steam_id == 76561198000000000
    methods = [name for name, _params in calls]
    assert methods == [
        "Authentication.GetPasswordRSAPublicKey#1",
        "Authentication.BeginAuthSessionViaCredentials#1",
        "Authentication.PollAuthSessionStatus#1",
    ]
    begin_params = calls[1][1]
    assert begin_params["account_name"] == "alice"
    assert begin_params["platform_type"] == 1
    assert begin_params["encrypted_password"]


def test_modern_auth_asks_for_guard_code(backend, monkeypatch) -> None:
    from steam.protobufs import steammessages_auth_pb2 as auth

    begin = _begin_response([3])  # device code
    calls = _fake_auth_response(backend, begin)

    def fake(method_name, params, timeout=30):
        calls.append((method_name, params))
        if method_name == "Authentication.UpdateAuthSessionWithSteamGuardCode#1":
            body = auth.CAuthentication_UpdateAuthSessionWithSteamGuardCode_Response()
        elif method_name == "Authentication.GetPasswordRSAPublicKey#1":
            return _real_fake(method_name, params)
        else:
            body = _real_fake(method_name, params).body
        header = type("Header", (), {"eresult": 1})()
        return type("Response", (), {"proto": True, "header": header, "body": body})()

    _real_fake = backend._send_um_unauthed
    backend._send_um_unauthed = fake
    asked = []
    backend._code_provider = lambda is_2fa, mismatch: asked.append(is_2fa) or "12345"

    token, _steam_id = backend._modern_auth("alice", "secret")

    assert token == "refresh-token"
    assert asked == [True]
    update = [params for name, params in calls if name.endswith("UpdateAuthSessionWithSteamGuardCode#1")]
    assert update[0]["code"] == "12345"
    assert update[0]["code_type"] == 3


def test_token_logon_sends_access_token(backend, monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(backend.client, "_pre_login", lambda: EResult.OK)
    monkeypatch.setattr(backend.client, "send", sent.append)
    monkeypatch.setattr(
        backend.client, "wait_msg", lambda *args, **kwargs: FakeLogonResponse(EResult.OK)
    )
    monkeypatch.setattr(backend.client, "sleep", lambda seconds: None)

    backend._token_logon("refresh-token", 76561198000000000)

    message = sent[0]
    assert message.body.access_token == "refresh-token"
    assert message.body.should_remember_password is True
    assert message.header.steamid == 76561198000000000
    assert backend.current_token == "refresh-token"

def test_relogin_with_cookies(backend, monkeypatch) -> None:
    backend._cookie_session = type(
        "Session",
        (),
        {
            "cookies": [
                type("Cookie", (), {"name": "sessionid", "value": "abc"}),
                type("Cookie", (), {"name": "steamLoginSecure", "value": "1||tok"}),
            ]
        },
    )()
    requested = []
    monkeypatch.setattr(
        "steam_game_farmer.steam_client.fetch_web_logon_info",
        lambda cookies, session: requested.append(cookies) or "info",
    )
    relogged = []
    monkeypatch.setattr(backend, "_web_logon", relogged.append)

    backend._relogin()

    assert requested == [{"sessionid": "abc", "steamLoginSecure": "1||tok"}]
    assert relogged == ["info"]








def test_relogin_without_credentials(backend) -> None:
    with pytest.raises(SteamLoginError, match="no saved credentials"):
        backend._relogin()


def test_wait_checks_for_other_session_before_reconnecting(backend, monkeypatch) -> None:
    events = []
    playing = iter([True, True, False])

    monkeypatch.setattr(backend.client, "connected", False)
    monkeypatch.setattr(backend.client, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        backend, "_fetch_playing_state", lambda: next(playing, False)
    )

    def fake_reconnect() -> None:
        events.append("reconnect")

    monkeypatch.setattr(backend, "_reconnect", fake_reconnect)
    monkeypatch.setattr(backend, "_relogin", lambda: None)

    backend.wait(1)

    # Two "still playing" polls happened before the reconnect.
    assert events == ["reconnect"]


def test_wait_reconnects_without_delay_when_not_playing(backend, monkeypatch) -> None:
    sleeps = []
    monkeypatch.setattr(backend.client, "connected", False)
    monkeypatch.setattr(backend.client, "sleep", sleeps.append)
    monkeypatch.setattr(backend, "_fetch_playing_state", lambda: False)
    monkeypatch.setattr(backend, "_reconnect", lambda: None)
    monkeypatch.setattr(backend, "_relogin", lambda: None)

    backend.wait(1)

    # The regular wait chunk plus the post-relogin grace period.
    assert sleeps == [1.0, 3]


def test_wait_event_returns_emitted_args(backend) -> None:
    client = backend.client

    def emit_later() -> None:
        gevent.sleep(0.01)
        client.emit("test_event", "a", "b")

    gevent.spawn(emit_later)

    assert client.wait_event("test_event", timeout=2) == ("a", "b")


def test_wait_event_timeout(backend) -> None:
    assert backend.client.wait_event("never", timeout=0.01) is None
    with pytest.raises(Timeout):
        backend.client.wait_event("never", timeout=0.01, raises=True)


def test_count_listeners(backend) -> None:
    backend.client.on("some_event", lambda: None)
    assert backend.client.count_listeners("some_event") == 1
    assert backend.client.count_listeners("other_event") == 0


def test_friends_emitter_works(backend) -> None:
    received = []
    backend.client.friends.on("ready", lambda: received.append(True))

    backend.client.friends.emit("ready")

    assert received == [True]


def test_protobuf7_label_compatibility(backend) -> None:
    from steam.protobufs.steammessages_clientserver_pb2 import CMsgClientGamesPlayed
    from steam.utils.proto import proto_fill_from_dict

    message = CMsgClientGamesPlayed()
    proto_fill_from_dict(
        message, {"games_played": [{"game_id": 440}, {"game_id": 570}]}
    )

    assert [game.game_id for game in message.games_played] == [440, 570]


def test_set_invisible(backend, monkeypatch) -> None:
    calls = {}
    monkeypatch.setattr(
        backend.client, "change_status", lambda **kwargs: calls.update(kwargs)
    )

    backend.set_invisible()

    assert calls == {"persona_state": EPersonaState.Invisible}


def test_pre_login_waits_for_channel_secured(backend, monkeypatch) -> None:
    client = backend.client

    def fake_connect() -> bool:
        client.connected = True

        def secure_later() -> None:
            gevent.sleep(0.01)
            client.channel_secured = True
            client.emit(client.EVENT_CHANNEL_SECURED)

        gevent.spawn(secure_later)
        return True

    monkeypatch.setattr(client, "connect", fake_connect)

    assert client._pre_login() == EResult.OK


def test_web_logon_builds_cookie_logon_message(backend, monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(backend.client, "_pre_login", lambda: EResult.OK)
    monkeypatch.setattr(backend.client, "send", sent.append)
    monkeypatch.setattr(
        backend.client, "wait_msg", lambda *args, **kwargs: FakeLogonResponse(EResult.OK)
    )
    monkeypatch.setattr(backend.client, "sleep", lambda seconds: None)

    backend._web_logon(
        WebLogonInfo(token="tok", account_name="alice", steam_id=STEAM_ID)
    )

    assert len(sent) == 1
    message = sent[0]
    assert message.body.web_logon_nonce == "tok"
    assert message.body.account_name == "alice"
    assert message.body.ui_mode == 4
    assert message.body.client_os_type == 4294966596
    assert message.body.protocol_version == 65580
    assert message.header.steamid == STEAM_ID


def test_web_logon_reports_rejected_token(backend, monkeypatch) -> None:
    monkeypatch.setattr(backend.client, "_pre_login", lambda: EResult.OK)
    monkeypatch.setattr(backend.client, "send", lambda message: None)
    monkeypatch.setattr(
        backend.client,
        "wait_msg",
        lambda *args, **kwargs: FakeLogonResponse(EResult.InvalidPassword),
    )

    with pytest.raises(SteamLoginError, match="InvalidPassword"):
        backend._web_logon(
            WebLogonInfo(token="tok", account_name="alice", steam_id=STEAM_ID)
        )


def test_web_logon_retries_transient_errors(backend, monkeypatch) -> None:
    sent = []
    responses = [
        FakeLogonResponse(EResult.ServiceUnavailable),
        FakeLogonResponse(EResult.OK),
    ]
    monkeypatch.setattr(backend.client, "_pre_login", lambda: EResult.OK)
    monkeypatch.setattr(backend.client, "send", sent.append)
    monkeypatch.setattr(backend.client, "wait_msg", lambda *args, **kwargs: responses.pop(0))
    monkeypatch.setattr(backend.client, "sleep", lambda seconds: None)

    backend._web_logon(
        WebLogonInfo(token="tok", account_name="alice", steam_id=STEAM_ID)
    )

    assert len(sent) == 2


def test_web_logon_gives_up_after_retries(backend, monkeypatch) -> None:
    monkeypatch.setattr(backend.client, "_pre_login", lambda: EResult.OK)
    monkeypatch.setattr(backend.client, "send", lambda message: None)
    monkeypatch.setattr(
        backend.client,
        "wait_msg",
        lambda *args, **kwargs: FakeLogonResponse(EResult.ServiceUnavailable),
    )
    monkeypatch.setattr(backend.client, "sleep", lambda seconds: None)

    with pytest.raises(SteamLoginError, match="ServiceUnavailable"):
        backend._web_logon(
            WebLogonInfo(token="tok", account_name="alice", steam_id=STEAM_ID),
            attempts=2,
        )


def test_is_steam_url() -> None:
    from steam_game_farmer.steam_client import _is_steam_url

    assert _is_steam_url("https://steamcommunity.com/login/transfer")
    assert _is_steam_url("https://store.steampowered.com/login/transfer")
    assert _is_steam_url("https://login.steampowered.com/jwt/finalizelogin")
    assert not _is_steam_url("http://steamcommunity.com/login/transfer")
    assert not _is_steam_url("https://evil.example.com/steamcommunity.com")
    assert not _is_steam_url("https://steamcommunity.com.evil.example/x")


def test_modern_auth_tolerates_duplicate_request(backend, monkeypatch) -> None:
    from steam.protobufs import steammessages_auth_pb2 as auth

    begin = _begin_response([3])  # device code
    calls = _fake_auth_response(backend, begin)

    def fake(method_name, params, timeout=30):
        calls.append((method_name, params))
        if method_name == "Authentication.UpdateAuthSessionWithSteamGuardCode#1":
            body = auth.CAuthentication_UpdateAuthSessionWithSteamGuardCode_Response()
            header = type("Header", (), {"eresult": 29})()  # DuplicateRequest
            return type("Response", (), {"proto": True, "header": header, "body": body})()
        if method_name == "Authentication.GetPasswordRSAPublicKey#1":
            return _real_fake(method_name, params)
        return _real_fake(method_name, params)

    _real_fake = backend._send_um_unauthed
    backend._send_um_unauthed = fake
    backend._code_provider = lambda is_2fa, mismatch: "12345"

    token, _steam_id = backend._modern_auth("alice", "secret")

    # The duplicate submit is not an error: the session is polled and succeeds.
    assert token == "refresh-token"
