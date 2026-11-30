"""Versie en releasetekst voor GitHub, uit app/__init__.py en CHANGELOG.md.

  python3 .github/release_notes.py --version   # het versienummer, bijvoorbeeld 2.0.0
  python3 .github/release_notes.py 2.0.0       # de tekst van die versie in de changelog

Gebruikt door de releasestap in workflows/tests.yml en door tests/test_version.py.
Alleen de standaardbibliotheek.
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
HEADING = re.compile(r"^## \[([^\]]+)\](?: - (\d{4}-\d{2}-\d{2}))?\s*$")


def version(root: str = ROOT) -> str:
    with open(os.path.join(root, "app", "__init__.py"), encoding="utf-8") as f:
        m = re.search(r'^__version__ = "([^"]+)"', f.read(), re.M)
    if not m:
        raise SystemExit("Geen __version__ gevonden in app/__init__.py")
    return m.group(1)


def sections(root: str = ROOT) -> list[tuple[str, str | None, str]]:
    """De versies in de changelog, nieuwste eerst: (versie, datum, tekst)."""
    with open(os.path.join(root, "CHANGELOG.md"), encoding="utf-8") as f:
        lines = f.read().splitlines()
    found, current = [], None
    for line in lines:
        m = HEADING.match(line)
        if m:
            current = [m.group(1), m.group(2), []]
            found.append(current)
        elif current is not None and not re.match(r"^\[[^\]]+\]: ", line):   # linkverwijzingen onderaan
            current[2].append(line)
    return [(v, d, "\n".join(body).strip()) for v, d, body in found]


def notes(ver: str, root: str = ROOT) -> str:
    for v, _, body in sections(root):
        if v == ver:
            return body
    raise SystemExit(f"Versie {ver} staat niet in CHANGELOG.md")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")   # de changelog bevat → en é, ook op een Windows-console
    if sys.argv[1:] == ["--version"]:
        print(version())
    elif len(sys.argv) == 2:
        print(notes(sys.argv[1]))
    else:
        raise SystemExit(__doc__)
