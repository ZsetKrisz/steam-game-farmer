# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import gevent
import pytest

from steam_game_farmer.ws_connection import (
    WebsocketConnection,
    fetch_websocket_servers,
    parse_server_list,
)


class FakeResponse:
    def __init__(self, payload) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self):
        return self.payload


def test_parse_server_list() -> None:
    payload = {
        "response": {
            "serverlist": [
                {"endpoint": "ext1-par1.steamserver.net:27033"},
                {"endpoint": "ext2-par1.steamserver.net:27036"},
            ]
        }
    }
    assert parse_server_list(payload) == [
        ("ext1-par1.steamserver.net", 27033),
        ("ext2-par1.steamserver.net", 27036),
    ]


def test_fetch_websocket_servers(monkeypatch) -> None:
    calls = {}

    def fake_get(url, params=None, timeout=None):
        calls.update(url=url, params=params, timeout=timeout)
        return FakeResponse(
            {"response": {"serverlist": [{"endpoint": "cm.example.net:443"}]}}
        )

    monkeypatch.setattr("steam_game_farmer.ws_connection.requests.get", fake_get)

    assert fetch_websocket_servers() == [("cm.example.net", 443)]
    assert calls["params"]["cmtype"] == "websockets"
    assert calls["timeout"] == 20


def test_fetch_websocket_servers_rejects_empty_list(monkeypatch) -> None:
    monkeypatch.setattr(
        "steam_game_farmer.ws_connection.requests.get",
        lambda *args, **kwargs: FakeResponse({"response": {"serverlist": []}}),
    )

    with pytest.raises(ValueError, match="empty"):
        fetch_websocket_servers()


def test_reader_loop_exits_quietly_on_closed_socket() -> None:
    connection = WebsocketConnection()
    connection._new_socket()
    connection.socket.close()

    # Must return instead of raising ValueError from select().
    gevent.with_timeout(5, connection._reader_loop)


def test_cleanup_stops_greenlets_and_closes_socket() -> None:
    connection = WebsocketConnection()
    connection._new_socket()
    connection._reader = gevent.spawn(gevent.sleep, 60)
    connection._writer = gevent.spawn(gevent.sleep, 60)
    connection.event_connected.set()

    connection._cleanup()

    assert connection._reader is None
    assert connection._writer is None
    assert connection.socket.fileno() == -1
    assert not connection.event_connected.is_set()
