"""Tests voor login, sessies en validatie van de webinterface."""
import os
import sys

import pytest

pytest.importorskip("flask")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from werkzeug.security import generate_password_hash  # noqa: E402

from app import system  # noqa: E402
from app.server import (  # noqa: E402
    ApiError,
    create_app,
    install_missing_parts,
    validate_extra_args,
    validate_url,
    validate_vlc_command,
)
from app.store import Config  # noqa: E402

H = {"X-Requested-With": "kiosk"}
PW = "geheim-wachtwoord"
ON_WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows-paden worden met ntpath vergeleken")


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(system, "IS_WINDOWS", False)


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(system, "IS_WINDOWS", True)
    monkeypatch.setenv("ProgramFiles", r"C:\Program Files")
    monkeypatch.setenv("ProgramFiles(x86)", r"C:\Program Files (x86)")
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\kiosk\AppData\Local")


@pytest.fixture
def app(tmp_path):
    cfg = Config(str(tmp_path))
    cfg["password_hash"] = generate_password_hash(PW)
    cfg.save()
    app = create_app(str(tmp_path))
    app.config["TESTING"] = True
    return app


def login(client, pw=PW):
    return client.post("/api/login", json={"password": pw})


def test_api_requires_login(app):
    assert app.test_client().get("/api/state").status_code == 401


def test_login_and_csrf_header(app):
    c = app.test_client()
    assert login(c).status_code == 200
    assert c.get("/api/state").status_code == 200
    assert c.post("/api/player/resume").status_code == 403
    assert c.post("/api/player/resume", headers=H).status_code == 200


def test_password_change_logs_out_other_sessions(app):
    me, other = app.test_client(), app.test_client()
    login(me)
    login(other)
    r = me.post("/api/password", headers=H, json={"current": PW, "new": "nieuw-wachtwoord"})
    assert r.status_code == 200
    assert me.get("/api/state").status_code == 200
    assert other.get("/api/state").status_code == 401
    assert login(app.test_client(), "nieuw-wachtwoord").status_code == 200


@pytest.mark.parametrize("cmd", ["cvlc", "vlc", "/usr/bin/cvlc", "cvlc --no-xlib", "/snap/bin/vlc --vout=x11"])
def test_vlc_command_allowed(cmd, linux):
    validate_vlc_command(cmd)


@pytest.mark.parametrize("cmd", ["bash -c 'rm -rf ~'", "/tmp/cvlc", "python3", "cvlc /etc/passwd",
                                 "cvlc --lua-intf=x", "cvlc --sout=file/ts:/home/x"])
def test_vlc_command_blocked(cmd, linux):
    with pytest.raises(ApiError):
        validate_vlc_command(cmd)


@ON_WINDOWS
@pytest.mark.parametrize("cmd", ["vlc", "cvlc", "VLC.exe", r'"C:\Program Files\VideoLAN\VLC\vlc.exe"',
                                 r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
                                 r"C:\Users\kiosk\AppData\Local\Programs\VideoLAN\VLC\vlc.exe"])
def test_vlc_command_allowed_windows(cmd, windows):
    validate_vlc_command(cmd)


@ON_WINDOWS
@pytest.mark.parametrize("cmd", [r"C:\Windows\System32\cmd.exe", r"C:\Temp\vlc.exe", "powershell",
                                 r"C:\Program Files\VideoLAN\VLC\..\..\..\Temp\vlc.exe",
                                 r"C:\Program Files\VideoLAN\VLC\vlc.exe --lua-intf=x"])
def test_vlc_command_blocked_windows(cmd, windows):
    with pytest.raises(ApiError):
        validate_vlc_command(cmd)


@pytest.mark.parametrize("extra", ["", "--no-audio --aspect-ratio=16:9", "--no-sub-autodetect-file"])
def test_extra_args_allowed(extra):
    validate_extra_args(extra)


@pytest.mark.parametrize("extra", ["--extraintf=telnet", "--http-port=80", "-I lua", "/home/x.mp4",
                                   "--config=/tmp/x", "--no-http-password", "--snapshot-path=/tmp"])
def test_extra_args_blocked(extra):
    with pytest.raises(ApiError):
        validate_extra_args(extra)


@pytest.mark.parametrize("raw", ["wachtwoord-é-test\n".encode(), "﻿wachtwoord-é-test\r\n".encode()])
def test_set_password_from_pipe_handles_bom_and_crlf(tmp_path, raw):
    import json
    import subprocess

    from werkzeug.security import check_password_hash
    env = dict(os.environ, KIOSK_DATA_DIR=str(tmp_path))
    run_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.py")
    subprocess.run([sys.executable, run_py, "set-password"], input=raw, env=env, check=True, capture_output=True)
    h = json.loads((tmp_path / "config.json").read_text())["password_hash"]
    assert check_password_hash(h, "wachtwoord-é-test")


@pytest.mark.parametrize("with_waitress", [True, False])
def test_main_starts_the_web_server(tmp_path, monkeypatch, with_waitress):
    """main() moet tot aan het starten van de webserver komen, met en zonder waitress."""
    import types

    from app import server
    calls = {}
    if with_waitress:
        fake = types.ModuleType("waitress")
        fake.serve = lambda app, **kw: calls.update(kind="waitress", **kw)
        monkeypatch.setitem(sys.modules, "waitress", fake)
    else:
        monkeypatch.setitem(sys.modules, "waitress", None)  # import faalt
        monkeypatch.setattr(server.Flask, "run", lambda self, **kw: calls.update(kind="flask", **kw))
    cfg = Config(str(tmp_path))
    cfg["password_hash"] = generate_password_hash(PW)
    cfg["host"], cfg["port"] = "127.0.0.1", 0
    cfg.save()
    monkeypatch.setenv("KIOSK_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("KIOSK_SUPERVISED", raising=False)
    monkeypatch.setattr(sys, "argv", ["run.py"])
    monkeypatch.setattr(server, "setup_logging", lambda data_dir: None)
    server.main()
    assert calls["kind"] == ("waitress" if with_waitress else "flask")
    if with_waitress:
        assert calls["max_request_body_size"] > 1024 ** 3


def test_changelog_endpoint(app):
    c = app.test_client()
    assert c.get("/api/changelog").status_code == 401
    login(c)
    r = c.get("/api/changelog").get_json()
    assert r["text"] and r["text"].startswith("# Changelog")  # in een ontwikkelmap: CHANGELOG.md naast app/


def test_update_status_and_refusal_in_dev_checkout(app):
    c = app.test_client()
    login(c)
    st = c.get("/api/update").get_json()
    assert st["job"]["status"] == "idle" and st["problem"]  # git-checkout of geen systemd
    r = c.post("/api/update", headers=H, json={"branch": "main"})
    assert r.status_code in (400, 409) and r.get_json()["error"]
    assert c.post("/api/update", json={"branch": "main"}).status_code == 403


def test_settings_endpoint_rejects_bad_vlc_command(app, linux):
    c = app.test_client()
    login(c)
    r = c.put("/api/settings", headers=H, json={"vlc_command": "bash"})
    assert r.status_code == 400 and "vlc of cvlc" in r.get_json()["error"]


@pytest.mark.parametrize("url", ["https://example.com", "http://192.168.1.20:8080/dashboard?id=3#top",
                                 "  https://app.powerbi.com/view?r=abc  "])
def test_web_url_allowed(url):
    assert validate_url(url) == url.strip()


@pytest.mark.parametrize("url", ["", "example.com", "file:///etc/passwd", "javascript:alert(1)",
                                 "https://user:geheim@example.com/", "https://exa mple.com", "http://",
                                 "https://example.com/\nX"])
def test_web_url_blocked(url):
    with pytest.raises(ApiError):
        validate_url(url)


def test_queue_with_web_page_is_saved_for_old_versions_too(app):
    c = app.test_client()
    login(c)
    r = c.post("/api/queues", headers=H, json={"name": "Mix", "items": [
        {"url": "https://example.com/"}, {"url": "https://example.org/", "duration": "12"}]})
    assert r.status_code in (200, 201), r.get_json()
    items = r.get_json()["queue"]["items"]
    assert items == [{"url": "https://example.com/", "duration": 30, "file": ""},
                     {"url": "https://example.org/", "duration": 12, "file": ""}]
    assert c.get("/api/media").status_code == 200  # webpagina's tellen niet als gebruikt bestand
    bad = c.post("/api/queues", headers=H, json={"name": "X", "items": [{"url": "ftp://example.com"}]})
    assert bad.status_code == 400 and "http" in bad.get_json()["error"]


def test_info_reports_browser(app):
    c = app.test_client()
    login(c)
    assert "browser" in c.get("/api/all").get_json()["info"]


class EventLog:
    def __init__(self):
        self.events, self.poked = [], 0

    def event(self, level, message):
        self.events.append((level, message))

    def poke(self):
        self.poked += 1


def test_missing_parts_only_on_linux(monkeypatch, windows):
    assert system.missing_parts() == []
    assert not system.can_install_parts()


def test_missing_parts_lists_what_is_not_found(monkeypatch, linux):
    monkeypatch.setattr(system, "find_vlc", lambda: "/usr/bin/cvlc")
    monkeypatch.setattr(system, "find_tool", lambda tool: None)
    monkeypatch.setattr(system, "find_browser", lambda: None)
    assert system.missing_parts() == ["ffmpeg", "Chromium"]
    assert system.install_parts_command() == ["sudo", "-n", "/usr/local/sbin/kiosk-player-deps"]


def test_install_missing_parts_does_nothing_when_complete(monkeypatch, tmp_path):
    monkeypatch.setattr(system, "missing_parts", lambda: [])
    log = EventLog()
    assert install_missing_parts(log, str(tmp_path)) is None and not log.events


def test_install_missing_parts_without_helper_asks_for_reinstall(monkeypatch, tmp_path):
    monkeypatch.setattr(system, "missing_parts", lambda: ["Chromium"])
    monkeypatch.setattr(system, "can_install_parts", lambda: False)
    log = EventLog()
    assert install_missing_parts(log, str(tmp_path)) is None
    assert log.events[0][0] == "warning" and "opnieuw" in log.events[0][1]


@pytest.mark.parametrize("rc, after", [(0, []), (2, ["Chromium"])])
def test_install_missing_parts_runs_helper_in_background(monkeypatch, tmp_path, rc, after):
    results = [["Chromium"], after]
    monkeypatch.setattr(system, "missing_parts", lambda: results.pop(0))
    monkeypatch.setattr(system, "can_install_parts", lambda: True)
    monkeypatch.setattr(system, "install_parts_command",
                        lambda: [sys.executable, "-c", f"print('bezig'); raise SystemExit({rc})"])
    (tmp_path / "logs").mkdir()
    log = EventLog()
    install_missing_parts(log, str(tmp_path)).join(30)
    assert "bezig" in (tmp_path / "logs" / "onderdelen.log").read_text()
    level, message = log.events[-1]
    if rc == 0:
        assert level == "info" and "Geïnstalleerd: Chromium" in message and log.poked == 1
    else:
        assert level == "error" and "niet gelukt (code 2)" in message and log.poked == 0
