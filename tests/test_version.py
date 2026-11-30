"""Versienummer en changelog moeten bij elkaar passen, anders komt er geen goede release."""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_spec = importlib.util.spec_from_file_location("release_notes", os.path.join(ROOT, ".github", "release_notes.py"))
release_notes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_notes)

import app  # noqa: E402


def test_version_is_semver():
    assert release_notes.SEMVER.match(app.__version__), f"{app.__version__} is geen X.Y.Z"
    assert release_notes.version() == app.__version__


def test_newest_changelog_section_is_the_current_version():
    """Een wijziging in de changelog zonder hoger versienummer (of andersom) laat deze test falen."""
    newest, date, body = release_notes.sections()[0]
    assert newest == app.__version__, (
        f"Bovenste sectie in CHANGELOG.md is [{newest}], maar app/__init__.py zegt {app.__version__}")
    assert date, f"Zet een datum bij ## [{newest}] in CHANGELOG.md"
    assert body, f"De sectie [{newest}] in CHANGELOG.md is leeg"


def test_changelog_versions_go_down():
    def key(v):
        return tuple(int(p) for p in v.split("."))
    versions = [v for v, _, _ in release_notes.sections()]
    assert all(release_notes.SEMVER.match(v) or v == "1.0" for v in versions), versions
    assert versions == sorted(versions, key=key, reverse=True)
    assert len(set(versions)) == len(versions)


def test_every_version_has_a_link():
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        text = f.read()
    for v, _, _ in release_notes.sections():
        assert f"\n[{v}]: https://" in text, f"Link [{v}]: … ontbreekt onderaan CHANGELOG.md"


def test_release_notes_are_the_section_without_heading_or_links():
    body = release_notes.notes(app.__version__)
    assert body and not body.startswith("## ")
    assert "\n[" + app.__version__ + "]: " not in body
