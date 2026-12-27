# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""WebSocket transport for Steam CM connections.

The stock steam library only implements the legacy TCP transport, which
current Steam CMs answer with ``ServiceUnavailable``. WebSocket CMs are the
modern default (SteamKit enabled them by default in 3.0), so this module
provides a compatible ``Connection`` implementation using wsproto.
"""

from __future__ import annotations

import logging
import ssl

import gevent
import requests
from gevent import event
from gevent import socket as gsocket
from gevent.lock import RLock
from gevent.select import select as gselect
from steam.core.connection import Connection
from wsproto import WSConnection
from wsproto import events as wsevents
from wsproto.connection import ConnectionState, ConnectionType

log = logging.getLogger("steam_game_farmer.ws")

CM_LIST_URL = "https://api.steampowered.com/ISteamDirectory/GetCMListForConnect/v1/"

WEBSOCKET_PATH = "/cmsocket/"


def parse_server_list(payload: dict) -> list[tuple[str, int]]:
    """Parse the ``GetCMListForConnect`` response into (host, port) tuples."""
    servers = []
    for item in payload["response"]["serverlist"]:
        host, _, port = item["endpoint"].rpartition(":")
        servers.append((host, int(port)))
    return servers


def fetch_websocket_servers(timeout: float = 20) -> list[tuple[str, int]]:
    """Ask Steam for the current WebSocket CM endpoints."""
    response = requests.get(
        CM_LIST_URL,
        params={"cellid": 0, "cmtype": "websockets"},
        timeout=timeout,
    )
    response.raise_for_status()
    servers = parse_server_list(response.json())
    if not servers:
        raise ValueError("Steam returned an empty WebSocket CM server list")
    return servers


class WebsocketConnection(Connection):
    """Steam CM connection over a TLS WebSocket."""

    def __init__(self) -> None:
        super().__init__()
        self.ws = WSConnection(ConnectionType.CLIENT)
        self.ssl_ctx = ssl.create_default_context()
        self._ws_lock = RLock()
        self._ws_buffer = b""
        self.event_wsdisconnected = event.Event()

    # -- lifecycle -----------------------------------------------------

    def connect(self, server_addr) -> bool:
        # A previous attempt may have left greenlets or a socket behind.
        self._cleanup()

        self._new_socket()
        try:
            self._connect(server_addr)
        except OSError as exc:
            log.debug("WebSocket connect to %s failed: %s", server_addr, exc)
            self._cleanup()
            return False

        self.server_addr = server_addr
        self.recv_queue.queue.clear()
        self._reader = gevent.spawn(self._reader_loop)
        self._writer = gevent.spawn(self._writer_loop)

        if not self.event_connected.wait(timeout=10):
            log.debug("WebSocket handshake with %s timed out", server_addr)
            self._cleanup()
            return False
        return True

    def disconnect(self) -> None:
        try:
            if self.socket is not None and self.ws.state == ConnectionState.OPEN:
                with self._ws_lock:
                    self.socket.sendall(
                        self.ws.send(wsevents.CloseConnection(code=1000))
                    )
        except OSError:
            pass
        finally:
            self._cleanup()
            self.recv_queue.put(StopIteration)

    def _cleanup(self) -> None:
        """Stop the greenlets and close the socket, whatever state we are in."""
        for greenlet in (self._reader, self._writer):
            if greenlet is not None:
                greenlet.kill(block=False)
        self._reader = self._writer = None
        self.send_queue.queue.clear()
        if self.socket is not None:
            try:
                self.socket.close()
            except OSError:
                pass
        self.event_connected.clear()

    # -- socket level ----------------------------------------------------

    def _new_socket(self) -> None:
        self.socket = gsocket.socket(gsocket.AF_INET, gsocket.SOCK_STREAM)

    def _connect(self, server_addr) -> None:
        host, port = server_addr
        self.socket.connect((host, port))
        self.socket = self.ssl_ctx.wrap_socket(self.socket, server_hostname=host)
        with self._ws_lock:
            request = wsevents.Request(host=f"{host}:{port}", target=WEBSOCKET_PATH)
            self.socket.sendall(self.ws.send(request))

    # -- greenlets -------------------------------------------------------

    def _reader_loop(self) -> None:
        while True:
            sock = self.socket
            if sock is None or sock.fileno() < 0:
                return
            try:
                rlist, _, _ = gselect([sock], [], [])
            except (OSError, ValueError):
                # The socket was closed under us (disconnect or failed
                # connect) - just end this greenlet quietly.
                return
            if sock not in rlist:
                continue
            try:
                data = sock.recv(16384)
            except OSError:
                data = b""
            if not data:
                log.debug("WebSocket closed by peer")
                self.disconnect()
                return
            with self._ws_lock:
                self.ws.receive_data(data)
                events = list(self.ws.events())
            self._handle_events(events)

    def _handle_events(self, events) -> None:
        for ws_event in events:
            if isinstance(ws_event, wsevents.AcceptConnection):
                log.debug("WebSocket handshake accepted")
                self.event_connected.set()
            elif isinstance(ws_event, wsevents.BytesMessage):
                self._ws_buffer += ws_event.data
                if ws_event.message_finished:
                    self.recv_queue.put(self._ws_buffer)
                    self._ws_buffer = b""
            elif isinstance(ws_event, wsevents.Ping):
                with self._ws_lock:
                    self.socket.sendall(self.ws.send(ws_event.response()))
            elif isinstance(ws_event, wsevents.CloseConnection):
                log.debug("WebSocket close event")
                self.event_wsdisconnected.set()
                self.disconnect()
                return
            else:
                log.debug("Ignoring WebSocket event %s", type(ws_event).__name__)

    def _writer_loop(self) -> None:
        while True:
            message = self.send_queue.get()
            try:
                with self._ws_lock:
                    self.socket.sendall(
                        self.ws.send(wsevents.BytesMessage(data=message))
                    )
            except OSError:
                log.debug("Connection error (WebSocket writer)")
                self.disconnect()
                return
