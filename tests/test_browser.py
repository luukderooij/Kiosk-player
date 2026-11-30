"""Tests voor de browser van webpagina's: het commando en de DevTools-websocket, zonder echte browser."""
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import system  # noqa: E402
from app.browser import CONSENT_JS, Browser  # noqa: E402
from app.cdp import CDP, CDPError  # noqa: E402

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError
        buf += chunk
    return buf


def _read_frame(conn):
    b1, b2 = _recv_exact(conn, 2)
    n = b2 & 0x7F
    if n == 126:
        n = struct.unpack(">H", _recv_exact(conn, 2))[0]
    elif n == 127:
        n = struct.unpack(">Q", _recv_exact(conn, 8))[0]
    assert b2 & 0x80, "een client moet zijn frames maskeren"
    mask = _recv_exact(conn, 4)
    data = bytes(b ^ mask[i & 3] for i, b in enumerate(_recv_exact(conn, n)))
    return b1 & 0x0F, data


def _send_frame(conn, text):
    data = text.encode()
    n = len(data)
    header = struct.pack(">BB", 0x81, n) if n < 126 else struct.pack(">BBH", 0x81, 126, n)
    conn.sendall(header + data)


class FakeDevTools:
    """Een websocket-server zoals de browser: antwoordt op elke opdracht, met eerst een gebeurtenis."""

    def __init__(self, reply):
        self.reply = reply
        self.received = []
        self.headers = b""
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    @property
    def url(self):
        return f"ws://127.0.0.1:{self.port}/devtools/browser/abc"

    def _serve(self):
        conn, _ = self.server.accept()
        with conn:
            while b"\r\n\r\n" not in self.headers:
                self.headers += conn.recv(1024)
            key = [line.split(b":", 1)[1].strip() for line in self.headers.split(b"\r\n")
                   if line.lower().startswith(b"sec-websocket-key")][0]
            accept = base64.b64encode(hashlib.sha1(key + GUID.encode()).digest()).decode()
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
            while True:
                try:
                    opcode, data = _read_frame(conn)
                except ConnectionError:
                    return
                if opcode == 0x8:
                    return
                msg = json.loads(data)
                self.received.append(msg)
                _send_frame(conn, json.dumps({"method": "Target.targetCreated", "params": {}}))
                _send_frame(conn, json.dumps({"id": msg["id"], **self.reply(msg)}))


def test_cdp_call_skips_events_and_returns_result():
    long_title = "x" * 300  # antwoord langer dan 125 bytes: de uitgebreide lengte
    dev = FakeDevTools(lambda msg: {"result": {"targetId": "T1", "title": long_title}})
    with CDP(dev.url) as cdp:
        result = cdp.call("Target.createTarget", {"url": "https://example.com/"})
        assert result == {"targetId": "T1", "title": long_title}
        cdp.call("Runtime.evaluate", {"expression": CONSENT_JS}, session="S1")
    assert dev.received[0]["method"] == "Target.createTarget"
    assert dev.received[1]["sessionId"] == "S1" and len(dev.received[1]["params"]["expression"]) > 1000
    assert b"origin:" not in dev.headers.lower()  # zonder Origin hoeft de browser niets extra toe te staan


def test_cdp_error_is_raised():
    dev = FakeDevTools(lambda msg: {"error": {"code": -32000, "message": "kapot"}})
    with CDP(dev.url) as cdp, pytest.raises(CDPError, match="kapot"):
        cdp.call("Browser.getWindowForTarget", {"targetId": "T1"})


def test_cdp_only_connects_to_this_computer():
    with pytest.raises(CDPError):
        CDP("ws://192.168.1.5:9222/devtools/browser/abc")


@pytest.mark.parametrize("program, edge", [("/snap/bin/chromium", False),
                                            (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", True)])
def test_browser_command(tmp_path, program, edge):
    b = Browser(str(tmp_path / "browser"), str(tmp_path / "browser.log"))
    cmd = b.build_command(program, 9333, mute=True)
    assert cmd[0] == program and "--kiosk" in cmd and "--mute-audio" in cmd
    assert f"--user-data-dir={tmp_path / 'browser'}" in cmd and "--remote-debugging-port=9333" in cmd
    assert ("--edge-kiosk-type=fullscreen" in cmd) == edge
    assert ("--password-store=basic" in cmd) == (not system.IS_WINDOWS)
    assert cmd[-1] == "about:blank"


def test_consent_script_knows_common_buttons():
    for marker in ("#onetrust-accept-btn-handler", "#didomi-notice-agree-button", "alles accepteren", "accept all"):
        assert marker in CONSENT_JS
