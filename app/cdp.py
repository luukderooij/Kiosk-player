"""Minimale client voor het Chrome DevTools Protocol (CDP) over een websocket, alleen standaardbibliotheek.

Alleen voor de browser op de kiosk zelf (127.0.0.1). Eén verbinding per handeling: verbinden,
een paar opdrachten sturen, sluiten. Gebeurtenissen van de browser worden genegeerd.
"""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import time
import urllib.parse


class CDPError(RuntimeError):
    pass


class CDP:
    def __init__(self, ws_url: str, timeout: float = 5):
        url = urllib.parse.urlsplit(ws_url)
        if url.hostname not in ("127.0.0.1", "localhost") or not url.port:
            raise CDPError(f"Onverwacht DevTools-adres: {ws_url}")
        self.timeout = timeout
        self.sock = socket.create_connection((url.hostname, url.port), timeout=timeout)
        self._next_id = 0
        key = base64.b64encode(os.urandom(16)).decode()
        # Bewust zonder Origin-header: dan accepteert de browser de verbinding zonder --remote-allow-origins.
        request = (f"GET {url.path or '/'} HTTP/1.1\r\nHost: {url.hostname}:{url.port}\r\n"
                   "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(request.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                raise CDPError("De browser sloot de verbinding")
            head += chunk
            if len(head) > 8192:
                raise CDPError("Ongeldig antwoord van de browser")
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status:
            raise CDPError(f"De browser weigerde de verbinding: {status.decode(errors='replace')}")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        try:
            self._send(b"", opcode=0x8)
        except OSError:
            pass
        self.sock.close()

    # --- websocket-frames ----------------------------------------------------------
    def _send(self, payload: bytes, opcode: int = 0x1) -> None:
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            header = struct.pack(">BB", 0x80 | opcode, 0x80 | n)
        elif n < 1 << 16:
            header = struct.pack(">BBH", 0x80 | opcode, 0x80 | 126, n)
        else:
            header = struct.pack(">BBQ", 0x80 | opcode, 0x80 | 127, n)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def _recv_exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise CDPError("De browser sloot de verbinding")
            buf += chunk
        return buf

    def _recv(self) -> str:
        message = b""
        while True:
            b1, b2 = self._recv_exact(2)
            fin, opcode, n = b1 & 0x80, b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if b2 & 0x80 else None
            data = self._recv_exact(n)
            if mask:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if opcode == 0x9:        # ping
                self._send(data, opcode=0xA)
                continue
            if opcode == 0x8:        # sluiten
                raise CDPError("De browser sloot de verbinding")
            if opcode in (0x0, 0x1, 0x2):
                message += data
                if fin:
                    return message.decode("utf-8", "replace")

    # --- protocol --------------------------------------------------------------------
    def call(self, method: str, params: dict | None = None, session: str | None = None) -> dict:
        self._next_id += 1
        msg_id = self._next_id
        msg = {"id": msg_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self._send(json.dumps(msg).encode())
        deadline = time.time() + self.timeout * 2
        while time.time() < deadline:
            reply = json.loads(self._recv())
            if reply.get("id") != msg_id:
                continue  # een gebeurtenis of een ander antwoord
            if "error" in reply:
                raise CDPError(f"{method}: {reply['error'].get('message', reply['error'])}")
            return reply.get("result") or {}
        raise CDPError(f"{method}: geen antwoord van de browser")
