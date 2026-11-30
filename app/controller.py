"""De regisseur: bepaalt elke paar seconden wat er moet spelen en houdt VLC in de lucht.

Een wachtrij zonder webpagina's speelt VLC in zijn geheel af, met zijn eigen herhaling. Staan er
webpagina's in, dan speelt de regisseur de wachtrij zelf af, blok voor blok: opeenvolgende video's
en afbeeldingen als één VLC-afspeellijst, en elke webpagina een aantal seconden in de browser.
"""
from __future__ import annotations

import logging
import os
import random
import struct
import threading
import time
import zlib
from collections import deque
from datetime import datetime

from .media import kind_of
from .player import Player, PlaySpec
from .schedule import Slot, resolve, upcoming_changes
from .store import new_id

log = logging.getLogger("kiosk.controller")

SOURCE_LABEL = {
    "schedule": "volgens planning",
    "default": "standaardwachtrij",
    "manual": "handmatig gestart",
    "idle": "zwart scherm",
}


def split_blocks(items: list) -> list:
    """Verdeel de items in blokken: opeenvolgende media samen, elke webpagina apart."""
    blocks: list = []
    for item in items:
        if item[1] != "web" and blocks and blocks[-1][0][1] != "web":
            blocks[-1].append(item)
        else:
            blocks.append([item])
    return blocks


def is_web(block: list) -> bool:
    return block[0][1] == "web"


def write_black_png(path: str, w: int = 16, h: int = 9) -> None:
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * w for _ in range(h))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


class Controller:
    TICK = 5  # seconden

    PRELOAD_AFTER = 3  # seconden na de start van VLC: dan de volgende webpagina eronder klaarzetten

    def __init__(self, store, media, player: Player, data_dir: str, browser=None):
        self.store = store
        self.media = media
        self.player = player
        self.browser = browser
        player.on_exit = self.poke
        self.events: deque = deque(maxlen=200)
        self.wake = threading.Event()
        # Lock-volgorde: altijd eerst tick_lock, dan store.lock. VLC starten/stoppen
        # gebeurt alleen onder tick_lock, zodat de API niet wacht op VLC.
        self.tick_lock = threading.RLock()
        self.failures = 0
        self.retry_at = 0.0
        self.failed_sig = None
        self.last_error: str | None = None
        self._warned: set = set()
        # De wachtrij met webpagina's die nu blok voor blok speelt (anders None).
        self.show: PlaySpec | None = None
        self.show_sig: tuple | None = None
        self.blocks: list = []        # blokken van deze ronde
        self.block = -1               # het blok dat nu speelt
        self.block_started = 0.0
        self.block_end: float | None = None   # einde van de webpagina die nu staat
        self.block_done = False       # VLC is klaar met dit blok
        self.preloaded = False
        self.black_png = os.path.join(data_dir, "zwart.png")
        if not os.path.exists(self.black_png):
            write_black_png(self.black_png)

    # --- logboek ------------------------------------------------------------
    def event(self, level: str, message: str) -> None:
        self.events.appendleft({"ts": datetime.now().isoformat(timespec="seconds"),
                                "level": level, "message": message})
        getattr(log, "error" if level == "error" else "info")(message)

    def warn_once(self, key: str, message: str) -> None:
        if key not in self._warned:
            self._warned.add(key)
            self.event("warning", message)

    # --- lus ----------------------------------------------------------------
    def start(self) -> None:
        threading.Thread(target=self._loop, name="scheduler", daemon=True).start()

    def poke(self) -> None:
        self.wake.set()

    def _loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:  # de lus mag nooit stoppen
                log.exception("Fout in planner")
            timeout = self.TICK
            end = self.block_end
            if end is not None:
                timeout = max(0.05, min(self.TICK, end - time.time()))
            self.wake.wait(timeout)
            self.wake.clear()

    # --- beslissen ------------------------------------------------------------
    def current_slot(self, now: datetime) -> Slot:
        s = self.store.settings
        if not s.get("scheduler_enabled", True):
            return Slot(key="manual", queue_id=None)
        return resolve(self.store.rules, s.get("default_queue"), now, self.store.queue_ids())

    def desired(self, now: datetime):
        """(sleutel, bron, wachtrij-id, tijdvak) van wat er nu hoort te spelen."""
        store, rt = self.store, self.store.runtime
        slot = self.current_slot(now)
        ov = rt.get("override")
        if ov:
            gone = ov.get("queue_id") and not store.queue(ov["queue_id"])
            if ov.get("sched_key") != slot.key or ov.get("finished") or gone:
                rt["override"] = None
                store.save()
                if ov.get("sched_key") != slot.key:
                    self.event("info", "Handmatige keuze vervallen: de planning neemt het weer over")
            else:
                return f"override:{ov['id']}", "manual", ov.get("queue_id"), slot

        key, source, qid = slot.key, slot.source, slot.queue_id
        fk = rt.get("finished_key")
        if fk and not fk.startswith(slot.key):
            rt["finished_key"] = fk = None
            store.save()
        if fk and fk == f"{key}|default":
            # zowel de geplande wachtrij als de standaardwachtrij zijn afgelopen
            key, source, qid = fk, "default", None
        elif fk and fk == key:
            dq = store.settings.get("default_queue")
            if slot.rule_id and dq and store.queue(dq):
                key, source, qid = f"{key}|default", "default", dq
            else:
                qid = None
        return key, source, qid, slot

    def build_spec(self, key: str, source: str, queue_id) -> PlaySpec | None:
        s = dict(self.store.settings)
        q = self.store.queue(queue_id) if queue_id else None
        if q:
            items = []
            for it in q.get("items", []):
                if it.get("url"):
                    if self.browser is None or not self.browser.available():
                        self.warn_once("no-browser", self.browser.missing_message() if self.browser else
                                       "Webpagina's worden overgeslagen: er is geen browser")
                        continue
                    items.append((it["url"], "web", int(it.get("duration") or 30)))
                    continue
                path = self.media.path_for(it.get("file", ""))
                if not path:
                    self.warn_once(f"missing:{q['id']}:{it.get('file')}",
                                   f"Bestand '{it.get('file')}' in wachtrij '{q['name']}' ontbreekt "
                                   "en wordt overgeslagen")
                    continue
                kind = kind_of(path)
                items.append((path, kind, it.get("duration") if kind == "image" else None))
            if items:
                return PlaySpec(key=key, source=source, queue_id=q["id"], queue_name=q["name"],
                                items=items, loop=q.get("loop", True),
                                shuffle=q.get("shuffle", False), mute=q.get("mute", False),
                                settings=s)
            self.warn_once(f"empty:{q['id']}", f"Wachtrij '{q['name']}' is leeg en kan niet starten")
        if s.get("idle_black"):
            return PlaySpec(key="idle", source="idle", queue_id=None, queue_name="Zwart scherm",
                            items=[(self.black_png, "image", -1)], loop=True, mute=True, settings=s)
        return None

    def tick(self) -> None:
        with self.tick_lock:
            with self.store.lock:
                self._handle_exit()
                key, source, qid, _slot = self.desired(datetime.now())
                spec = self.build_spec(key, source, qid)
            p = self.player

            if spec is None:
                name = self.show.queue_name if self.show else p.spec.queue_name if p.spec else "VLC"
                if p.running or self.show_sig is not None:
                    self.event("info", f"Gestopt: {name}")
                p.stop()
                self._end_show()
                self.failures, self.failed_sig, self.last_error = 0, None, None
                return

            if spec.has_web:
                self._tick_show(spec)
                return
            if self.show_sig is not None or (self.browser and self.browser.running):
                self._end_show()

            sig = spec.signature()
            if p.running and p.sig == sig:
                p.spec = spec  # zelfde inhoud, alleen bron/tijdvak bijwerken
                if p.started_at and time.time() - p.started_at > 60:
                    self.failures, self.last_error = 0, None
                return

            if not p.running and sig == self.failed_sig and time.time() < self.retry_at:
                return  # wachten voor de volgende poging
            if sig != self.failed_sig:
                self.failures = 0

            try:
                p.start(spec)
            except Exception as exc:
                self._fail(sig, f"Kon VLC niet starten: {exc}")
                return
            self.failed_sig = sig
            self.event("info", "▶ Zwart scherm" if spec.source == "idle" else
                   f"▶ {spec.queue_name} ({SOURCE_LABEL.get(spec.source, spec.source)})")

    # --- wachtrij met webpagina's, blok voor blok ---------------------------------------
    def _tick_show(self, spec: PlaySpec) -> None:
        p, now = self.player, time.time()
        sig = spec.signature()
        if sig != self.show_sig:
            if sig == self.failed_sig and now < self.retry_at:
                return  # wachten voor de volgende poging
            if sig != self.failed_sig:
                self.failures = 0
            p.stop()
            self.show_sig = None
            try:
                self.browser.ensure(spec.settings, spec.mute)
                self.browser.prepare([path for path, kind, _d in spec.items if kind == "web"])
            except Exception as exc:
                self._end_show()
                self._fail(sig, f"Kon de browser niet starten: {exc}")
                return
            self.show, self.show_sig, self.failed_sig = spec, sig, sig
            self.blocks, self.block = self._round(spec), -1
            self.event("info", f"▶ {spec.queue_name} ({SOURCE_LABEL.get(spec.source, spec.source)})")
            self._advance()
            return

        self.show = spec  # zelfde inhoud, alleen bron/tijdvak bijwerken
        if not self.browser.running:
            self._end_show()
            self._fail(sig, "De browser stopte onverwacht")
            return
        if now - self.block_started > 60:
            self.failures, self.last_error = 0, None
        block = self.blocks[self.block]
        if is_web(block):
            if self.block_end is not None and now >= self.block_end:
                self._advance()
        elif self.block_done:
            self._advance()
        elif not self.preloaded and p.running and now - self.block_started >= self.PRELOAD_AFTER:
            # Zet de volgende webpagina onder VLC klaar, zodat hij er direct staat als VLC stopt.
            self.preloaded = True
            nxt = self._next_web()
            if nxt:
                self._show_page(nxt)

    def _round(self, spec: PlaySpec) -> list:
        items = list(spec.items)
        if spec.shuffle:
            random.shuffle(items)
        return split_blocks(items)

    def _next_web(self) -> str | None:
        n = len(self.blocks)
        for i in range(1, n + 1):
            block = self.blocks[(self.block + i) % n]
            if is_web(block):
                return block[0][0]
        return None

    def _show_page(self, url: str) -> None:
        accept = (self.show.settings if self.show else {}).get("web_accept_cookies", True)
        try:
            self.browser.show(url, accept_cookies=accept)
        except Exception as exc:
            self.event("error", f"Kon {url} niet tonen: {exc}")

    def _advance(self) -> None:
        """Naar het volgende blok; na het laatste opnieuw, of klaar bij één keer spelen."""
        spec, p = self.show, self.player
        self.block += 1
        if self.block >= len(self.blocks):
            if not spec.loop:
                self._finish_show()
                return
            self.blocks, self.block = self._round(spec), 0
        block = self.blocks[self.block]
        self.block_started, self.block_done, self.preloaded = time.time(), False, False
        if is_web(block):
            url, _kind, seconds = block[0]
            p.stop()
            self._show_page(url)
            self.block_end = time.time() + seconds
            return
        self.block_end = None
        segment = PlaySpec(key=spec.key, source=spec.source, queue_id=spec.queue_id, queue_name=spec.queue_name,
                           items=block, loop=False, mute=spec.mute, settings=spec.settings, on_top=True)
        try:
            p.start(segment)
        except Exception as exc:
            self.last_error = f"Kon VLC niet starten: {exc}"
            self.event("error", self.last_error)
            self.block_done = True
            self.poke()

    def _finish_show(self) -> None:
        spec = self.show
        self.player.stop()
        self.show, self.show_sig, self.blocks, self.block, self.block_end = None, None, [], -1, None
        with self.store.lock:
            self._mark_finished(spec)
        self.poke()  # de browser blijft open; de volgende tick bepaalt wat er nu komt

    def _end_show(self) -> None:
        self.show, self.show_sig, self.blocks, self.block, self.block_end = None, None, [], -1, None
        if self.browser and self.browser.running:
            self.browser.stop()

    def skip(self, step: int) -> bool:
        """Vorige/volgende in een wachtrij met webpagina's. False: laat VLC het doen."""
        with self.tick_lock:
            if self.show_sig is None or not self.blocks:
                return False
            if not is_web(self.blocks[self.block]) and self.player.running:
                return False
            if step < 0:
                self.block = max(-1, self.block - 2)
            self._advance()
            return True

    def _mark_finished(self, spec: PlaySpec) -> None:
        self.event("info", f"Afgelopen: {spec.queue_name}")
        rt = self.store.runtime
        if spec.source == "manual" and rt.get("override"):
            rt["override"]["finished"] = True
        else:
            rt["finished_key"] = spec.key
        self.store.save()
        self.failures, self.failed_sig, self.last_error = 0, None, None

    def _handle_exit(self) -> None:
        p = self.player
        result = p.poll_exit()
        if not result:
            return
        rc, ran = result
        spec, sig = p.spec, p.sig
        if self.show_sig is not None:
            # Een blok in een wachtrij met webpagina's is klaar; bij een fout gewoon door naar het volgende.
            if rc != 0:
                tail = p.log_tail(6)
                self.last_error = f"VLC stopte onverwacht (code {rc})"
                self.event("error", self.last_error + (f"\n{tail}" if tail else ""))
            self.block_done = True
            p.stop()
            return
        if spec and not spec.loop and rc == 0:
            self._mark_finished(spec)
        else:
            tail = p.log_tail(6)
            self._fail(sig, f"VLC stopte onverwacht (code {rc})" + (f"\n{tail}" if tail else ""),
                       reset=ran > 120)
        p.stop()

    def _fail(self, sig, message: str, reset: bool = False) -> None:
        self.failures = 1 if reset else self.failures + 1
        delay = min(60, 5 * 2 ** (self.failures - 1))
        self.retry_at = time.time() + delay
        self.failed_sig = sig
        self.last_error = message.splitlines()[0] + f" — nieuwe poging over {delay} s"
        self.event("error", f"{message}\nNieuwe poging over {delay} seconden.")

    # --- handmatige acties -------------------------------------------------
    def _reset_retry(self) -> None:
        self.failures, self.retry_at, self.failed_sig, self.last_error = 0, 0.0, None, None

    def manual(self, queue_id) -> None:
        with self.tick_lock:
            with self.store.lock:
                slot = self.current_slot(datetime.now())
                self.store.runtime["override"] = {
                    "id": new_id(), "queue_id": queue_id, "sched_key": slot.key,
                    "set_at": datetime.now().isoformat(timespec="seconds"), "finished": False}
                self.store.save()
                q = self.store.queue(queue_id) if queue_id else None
                self.event("info", f"Handmatig: {q['name'] if q else 'stoppen'}")
            self._reset_retry()
            self.tick()

    def resume_schedule(self) -> None:
        with self.tick_lock:
            with self.store.lock:
                self.store.runtime["override"] = None
                self.store.runtime["finished_key"] = None
                self.store.save()
                self.event("info", "Terug naar planning")
            self._reset_retry()
            self.tick()

    def restart(self) -> None:
        with self.tick_lock:
            self.player.stop()
            self._end_show()
            self._reset_retry()
            with self.store.lock:
                self.store.runtime["finished_key"] = None
                self.store.save()
            self.event("info", "VLC herstart")
            self.tick()

    def scheduler_toggled(self, enabled: bool) -> None:
        """Planner uit: huidige weergave vasthouden als handmatige keuze."""
        with self.tick_lock, self.store.lock:
            rt = self.store.runtime
            if not enabled:
                current = self.player.spec.queue_id if self.player.running and self.player.spec else None
                rt["override"] = {"id": new_id(), "queue_id": current, "sched_key": "manual",
                                  "set_at": datetime.now().isoformat(timespec="seconds"),
                                  "finished": False}
            else:
                rt["override"] = None
            rt["finished_key"] = None
            self.store.save()
            self.event("info", "Planning " + ("aangezet" if enabled else "uitgezet"))
        self.tick()

    def shutdown(self) -> None:
        """VLC en de browser stoppen, bij afsluiten of een update."""
        with self.tick_lock:
            self.player.stop()
            self._end_show()

    def showing_web(self) -> bool:
        blocks, index = self.blocks, self.block
        return self.show_sig is not None and 0 <= index < len(blocks) and is_web(blocks[index])

    def uses_file(self, name: str) -> bool:
        specs = [self.player.spec if self.player.running else None, self.show]
        return any(spec and any(os.path.basename(path) == name for path, kind, _d in spec.items if kind != "web")
                   for spec in specs)

    # --- status -------------------------------------------------------------
    def status(self) -> dict:
        now = datetime.now()
        with self.store.lock:
            key, source, qid, slot = self.desired(now)
            p, store = self.player, self.store
            # één keer uitlezen: VLC kan tegelijk starten/stoppen onder tick_lock
            proc, started_at, command = p.proc, p.started_at, p.display_command()
            vlc_running = proc is not None and proc.poll() is None
            show, blocks, index, block_end = self.show, self.blocks, self.block, self.block_end
            if self.show_sig is None:
                show = None
            block = blocks[index] if show and 0 <= index < len(blocks) else None
            web = block[0] if block and is_web(block) else None
            spec = show or (p.spec if vlc_running else None)
            running = spec is not None
            rule = store.rule(slot.rule_id) if slot.rule_id else None
            ids = store.queue_ids()
            s = store.settings
            changes = []
            if s.get("scheduler_enabled", True):
                changes = upcoming_changes(store.rules, s.get("default_queue"), now, ids)
            wanted = self.build_spec(key, source, qid) is not None
            out = {
                "now": now.astimezone().isoformat(timespec="seconds"),
                "tz": now.astimezone().tzname(),
                "running": running,
                "pid": proc.pid if vlc_running else None,
                "started_at": datetime.fromtimestamp(started_at).isoformat(timespec="seconds")
                if vlc_running and started_at else None,
                "queue_id": spec.queue_id if spec else None,
                "queue_name": spec.queue_name if spec else None,
                "source": spec.source if spec else None,
                "loop": spec.loop if spec else None,
                "command": command if vlc_running else "",
                "web": {"url": web[0], "duration": web[2],
                        "remaining": max(0, round(block_end - time.time())) if block_end else None}
                if web else None,
                "blocks": {"index": index, "count": len(blocks)} if show else None,
                "browser_command": self.browser.display_command()
                if self.browser and self.browser.running else "",
                "desired": {"queue_id": qid, "source": source},
                "slot": {"rule_id": slot.rule_id, "rule_name": rule["name"] if rule else None,
                         "start": slot.start.isoformat() if slot.start else None,
                         "end": slot.end.isoformat() if slot.end else None},
                "override": store.runtime.get("override"),
                "scheduler_enabled": s.get("scheduler_enabled", True),
                "error": self.last_error,
                "retry_in": max(0, round(self.retry_at - time.time()))
                if (wanted and not running and self.last_error) else None,
                "next_changes": [{"at": c["start"].isoformat(), "queue_id": c["queue_id"],
                                  "rule_id": c["rule_id"]} for c in changes],
            }
        out["vlc"] = p.status() if vlc_running else None
        if web and self.browser:
            page = self.browser.status()
            if page and page.get("title"):
                out["web"]["title"] = page["title"]
        return out
