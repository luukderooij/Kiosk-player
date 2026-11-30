"""Webpagina's tonen in een browser in kioskmodus (Edge op Windows, Chromium op Ubuntu).

De browser blijft schermvullend open zolang de wachtrij webpagina's bevat. Elke pagina staat in
een eigen tabblad, zodat hij geladen en live blijft; tonen is alleen dat tabblad naar voren halen.
VLC speelt video's en afbeeldingen erboven (--video-on-top). Stopt VLC, dan is de pagina meteen
te zien. Bediening via DevTools op 127.0.0.1: de HTTP-interface (/json/...) voor de lijst, wisselen
en sluiten, en het protocol over een websocket (cdp.py) voor nieuwe tabbladen, volledig scherm en
het wegklikken van cookiemeldingen (consent.js).

Bij elke keer tonen zet Kiosk Player het venster op volledig scherm, ook als de browser de
kioskmodus niet (goed) oppakt: Edge opende nieuwe pagina's anders soms als half venster met adresbalk.

Het profiel staat in de gegevensmap (browser/). Log je daar één keer in op een pagina, dan blijft
dat bewaard, net als in een gewone browser.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import time
import urllib.parse
import urllib.request

from . import system
from .cdp import CDP, CDPError

log = logging.getLogger("kiosk.browser")

_no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "consent.js"), encoding="utf-8") as _f:
    CONSENT_JS = _f.read()

KIOSK_FLAGS = [
    "--kiosk", "--start-fullscreen", "--start-maximized",
    "--no-first-run", "--no-default-browser-check", "--noerrdialogs", "--disable-infobars",
    "--disable-session-crashed-bubble", "--hide-crash-restore-bubble", "--disable-features=Translate",
    "--autoplay-policy=no-user-gesture-required", "--disable-pinch", "--overscroll-history-navigation=0",
    "--check-for-update-interval=31536000",
]


class BrowserError(RuntimeError):
    pass


class Browser:
    START_TIMEOUT = 25  # seconden; de eerste start met een nieuw profiel duurt het langst

    def __init__(self, profile_dir: str, log_path: str):
        self.profile_dir = profile_dir
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None
        self.port: int | None = None
        self.sig: tuple | None = None
        self.cmd: list = []
        self.tabs: dict[str, str] = {}   # url -> id van het tabblad
        self.current: str | None = None  # url die nu vooraan staat

    # --- programma ----------------------------------------------------------------
    @staticmethod
    def program() -> str | None:
        return system.find_browser()

    def available(self) -> bool:
        return self.program() is not None

    def build_command(self, program: str, port: int, mute: bool) -> list:
        cmd = [program, f"--user-data-dir={self.profile_dir}", f"--remote-debugging-port={port}", *KIOSK_FLAGS]
        if program.replace("\\", "/").rsplit("/", 1)[-1].lower() == "msedge.exe":
            cmd.append("--edge-kiosk-type=fullscreen")
        if not system.IS_WINDOWS:
            cmd.append("--password-store=basic")  # geen vraag om de sleutelbos te ontgrendelen na automatisch inloggen
        if mute:
            cmd.append("--mute-audio")
        cmd.append("about:blank")
        return cmd

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def ensure(self, settings: dict, mute: bool) -> None:
        """Start de browser, of laat hem draaien als hij al goed staat."""
        program = self.program()
        if not program:
            raise BrowserError(self.missing_message())
        sig = (program, mute, settings.get("display"))
        if self.running and self.sig == sig:
            return
        self.start(program, sig, settings, mute)

    def start(self, program: str, sig: tuple, settings: dict, mute: bool) -> None:
        self.stop()
        os.makedirs(self.profile_dir, exist_ok=True)
        system.kill_browser(self.profile_dir)
        self.port = self._free_port()
        self.cmd = self.build_command(program, self.port, mute)
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        with open(self.log_path, "wb") as logf:
            logf.write(("$ " + " ".join(self.cmd) + "\n").encode())
            logf.flush()
            self.proc = subprocess.Popen(
                self.cmd, env=system.player_environment(settings.get("display", ":0")),
                stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
                cwd=os.path.expanduser("~"), **system.popen_kwargs())
        self.sig, self.tabs, self.current = sig, {}, None
        deadline = time.time() + self.START_TIMEOUT
        while time.time() < deadline:
            if self.proc.poll() is not None:
                rc = self.proc.returncode
                self.proc = None
                raise BrowserError(f"De browser stopte direct (code {rc})")
            if self._call("/json/version") is not None:
                log.info("Browser gestart (pid %s, poort %s)", self.proc.pid, self.port)
                return
            time.sleep(0.25)
        self.stop()
        raise BrowserError("De browser reageert niet")

    def stop(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            system.terminate(proc)
        self.proc = None
        self.sig = None
        self.cmd = []
        self.tabs = {}
        self.current = None

    @staticmethod
    def missing_message() -> str:
        if system.IS_WINDOWS:
            return "Geen browser gevonden voor webpagina's. Installeer Microsoft Edge of Google Chrome."
        return "Geen browser gevonden voor webpagina's. Installeer Chromium op de kiosk: sudo snap install chromium"

    @staticmethod
    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    # --- tabbladen ----------------------------------------------------------------
    def _call(self, path: str, method: str = "GET"):
        if not self.port:
            return None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method)
        try:
            with _no_proxy.open(req, timeout=3) as resp:
                data = resp.read().decode("utf-8", "replace")
        except OSError:
            return None
        try:
            return json.loads(data)
        except ValueError:
            return data

    def pages(self) -> list:
        data = self._call("/json/list")
        return [t for t in data if t.get("type") == "page"] if isinstance(data, list) else []

    def _cdp(self) -> CDP:
        info = self._call("/json/version")
        ws = info.get("webSocketDebuggerUrl") if isinstance(info, dict) else None
        if not ws:
            raise BrowserError("De browser reageert niet")
        return CDP(ws)

    def _open(self, url: str) -> str:
        """Elke pagina in een eigen venster, meteen op volledig scherm.

        Een eigen venster met opzet: staat een venster op volledig scherm, dan laadt de browser een
        "nieuw tabblad" in het bestaande tabblad, en dan raakt de vorige pagina kwijt.
        """
        try:
            with self._cdp() as cdp:
                tab_id = cdp.call("Target.createTarget", {"url": url, "newWindow": True})["targetId"]
                self._fullscreen(cdp, tab_id)
        except (OSError, CDPError, KeyError) as exc:
            log.warning("Openen via DevTools lukte niet (%s); terugval op /json/new", exc)
            tab = self._call("/json/new?" + urllib.parse.quote(url, safe=""), method="PUT")
            if not isinstance(tab, dict) or not tab.get("id"):
                raise BrowserError(f"Kon {url} niet openen in de browser")
            tab_id = tab["id"]
        self.tabs[url] = tab_id
        return tab_id

    @staticmethod
    def _fullscreen(cdp: CDP, tab_id: str) -> None:
        """Zet het venster van dit tabblad op volledig scherm (zoals F11): geen adresbalk, geen rand."""
        win = cdp.call("Browser.getWindowForTarget", {"targetId": tab_id})
        state = (win.get("bounds") or {}).get("windowState")
        if state == "fullscreen":
            return
        if state == "minimized":
            cdp.call("Browser.setWindowBounds", {"windowId": win["windowId"], "bounds": {"windowState": "normal"}})
        cdp.call("Browser.setWindowBounds", {"windowId": win["windowId"], "bounds": {"windowState": "fullscreen"}})

    def _accept_cookies(self, cdp: CDP, tab_id: str) -> None:
        session = cdp.call("Target.attachToTarget", {"targetId": tab_id, "flatten": True})["sessionId"]
        try:
            cdp.call("Runtime.evaluate", {"expression": CONSENT_JS, "returnByValue": True}, session=session)
        finally:
            cdp.call("Target.detachFromTarget", {"sessionId": session})

    def prepare(self, urls: list) -> None:
        """Eén tabblad per pagina, zodat ze al geladen zijn; andere tabbladen sluiten."""
        wanted = list(dict.fromkeys(urls))
        open_ids = {t["id"] for t in self.pages()}
        for url in wanted:
            if self.tabs.get(url) not in open_ids:
                self._open(url)
        keep = {self.tabs[u] for u in wanted}
        self.tabs = {u: self.tabs[u] for u in wanted}
        for tab in self.pages():
            if tab["id"] not in keep:
                self._call(f"/json/close/{tab['id']}")

    def show(self, url: str, accept_cookies: bool = True) -> None:
        """Haal het tabblad van deze pagina naar voren (en open het als het er niet meer is).

        Daarna: venster op volledig scherm, en eventueel cookiemeldingen wegklikken. Lukt dat
        laatste niet, dan staat de pagina er toch; dat komt in het logboek van Kiosk Player.
        """
        tab_id = self.tabs.get(url)
        if not tab_id or tab_id not in {t["id"] for t in self.pages()}:
            tab_id = self._open(url)
        self._call(f"/json/activate/{tab_id}")
        self.current = url
        try:
            with self._cdp() as cdp:
                self._fullscreen(cdp, tab_id)
                if accept_cookies:
                    self._accept_cookies(cdp, tab_id)
        except (OSError, CDPError, KeyError) as exc:
            log.warning("Volledig scherm of cookiemelding bij %s lukte niet: %s", url, exc)

    def status(self) -> dict | None:
        if not self.running or not self.current:
            return None
        tab_id = self.tabs.get(self.current)
        for tab in self.pages():
            if tab["id"] == tab_id:
                return {"url": self.current, "title": tab.get("title") or "", "location": tab.get("url") or ""}
        return {"url": self.current, "title": "", "location": ""}

    def display_command(self) -> str:
        return " ".join(self.cmd)
