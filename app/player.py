"""VLC starten, stoppen en besturen via de lokale HTTP-interface van VLC."""
from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import shlex
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from . import system

log = logging.getLogger("kiosk.player")

_no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))


@dataclass
class PlaySpec:
    """Alles wat nodig is om één wachtrij in VLC te starten."""
    key: str                 # tijdvak/override-sleutel waarvoor dit speelt
    source: str              # schedule | default | manual | idle
    queue_id: str | None
    queue_name: str
    items: list              # [(pad, kind, image_duration|None)]; een webpagina is (url, "web", seconden)
    loop: bool = True
    shuffle: bool = False
    mute: bool = False
    settings: dict = field(default_factory=dict)
    on_top: bool = False     # VLC boven de browser met webpagina's

    @property
    def has_web(self) -> bool:
        return any(kind == "web" for _p, kind, _d in self.items)

    def signature(self) -> tuple:
        s = self.settings
        return (tuple(self.items), self.loop, self.shuffle, self.mute, self.on_top,
                s.get("vlc_command"), s.get("display"), s.get("extra_args"),
                s.get("default_image_duration"))


class Player:
    def __init__(self, log_path: str):
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None
        self.spec: PlaySpec | None = None
        self.sig: tuple | None = None
        self.started_at: float | None = None
        self.cmd: list = []
        self.http_port = 18080
        self.http_password = ""
        self._stopping = False
        self._reported = True
        self.on_exit = None      # wordt aangeroepen als VLC stopt (de regisseur reageert dan meteen)

    # --- omgeving ------------------------------------------------------------
    @staticmethod
    def environment(display: str) -> dict:
        return system.player_environment(display)

    def build_command(self, spec: PlaySpec) -> list:
        s = spec.settings
        cmd = system.vlc_base_command(s.get("vlc_command") or "cvlc")
        cmd += ["--fullscreen", "--no-video-title-show", "--no-osd",
                f"--image-duration={int(s.get('default_image_duration') or 10)}"]
        cmd += ["--loop"] if spec.loop else ["--no-loop", "--play-and-exit"]
        if spec.shuffle:
            cmd.append("--random")
        if spec.mute:
            cmd.append("--no-audio")
        if spec.on_top:
            cmd.append("--video-on-top")
        cmd += ["--extraintf=http", "--http-host=127.0.0.1",
                f"--http-port={self.http_port}", f"--http-password={self.http_password}"]
        if s.get("extra_args"):
            cmd += shlex.split(s["extra_args"])
        for path, kind, duration in spec.items:
            cmd.append(path)
            if kind == "image" and duration:
                cmd.append(f":image-duration={int(duration)}")
        return cmd

    @staticmethod
    def _free_port(preferred: int) -> int:
        """De ingestelde poort, of een vrije als die al bezet is (bijv. door een oude VLC)."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", preferred))
                return preferred
            except OSError:
                pass
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        log.warning("Poort %s is bezet; VLC-bediening gebruikt poort %s", preferred, port)
        return port

    def display_command(self) -> str:
        return shlex.join(self.cmd).replace(self.http_password, "••••") if self.cmd else ""

    # --- proces ---------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, spec: PlaySpec) -> None:
        self.stop()
        s = spec.settings
        if s.get("kill_other_vlc", True):
            system.kill_other_vlc()
        self.http_port = self._free_port(int(s.get("vlc_http_port") or 18080))
        self.http_password = secrets.token_urlsafe(12)
        self.cmd = self.build_command(spec)
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        with open(self.log_path, "wb") as logf:
            logf.write(f"$ {self.display_command()}\n".encode())
            logf.flush()
            self.proc = subprocess.Popen(
                self.cmd, env=self.environment(s.get("display", ":0")),
                stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
                cwd=os.path.expanduser("~"), **system.popen_kwargs())
        self.spec = spec
        self.sig = spec.signature()
        self.started_at = time.time()
        self._reported = False
        log.info("VLC gestart (pid %s) voor %s", self.proc.pid, spec.queue_name)
        threading.Thread(target=self._watch, args=(self.proc,), name="vlc-watch", daemon=True).start()

    def _watch(self, proc: subprocess.Popen) -> None:
        proc.wait()
        callback = self.on_exit
        if callback and proc is self.proc:
            callback()

    def stop(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            self._stopping = True
            try:
                system.terminate(proc)
            finally:
                self._stopping = False
        self.proc = None
        self.spec = None
        self.sig = None
        self.started_at = None
        self.cmd = []
        self._reported = True

    def poll_exit(self):
        """Geeft (returncode, looptijd) één keer terug als VLC uit zichzelf stopte."""
        if self.proc is None or self._reported or self._stopping:
            return None
        rc = self.proc.poll()
        if rc is None:
            return None
        self._reported = True
        return rc, time.time() - (self.started_at or time.time())

    def log_tail(self, lines: int = 15) -> str:
        try:
            with open(self.log_path, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 8000))
                data = f.read().decode("utf-8", "replace")
        except OSError:
            return ""
        return "\n".join(data.splitlines()[-lines:])

    # --- HTTP-besturing ---------------------------------------------------------
    def http(self, command: str | None = None, **params):
        if not self.running:
            return None
        if command:
            params["command"] = command
        url = f"http://127.0.0.1:{self.http_port}/requests/status.json"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        token = base64.b64encode(f":{self.http_password}".encode()).decode()
        req = urllib.request.Request(url, headers={"Authorization": f"Basic {token}"})
        try:
            with _no_proxy.open(req, timeout=1.5) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except (OSError, ValueError):
            return None

    def status(self) -> dict | None:
        data = self.http()
        if not data:
            return None
        meta = ((data.get("information") or {}).get("category") or {}).get("meta") or {}
        return {
            "state": data.get("state"),
            "time": data.get("time"),
            "length": data.get("length"),
            "position": data.get("position"),
            "filename": meta.get("filename"),
            "title": meta.get("title"),
        }
