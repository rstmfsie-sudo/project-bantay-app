"""The Android home-screen assets, and the promise that a rebuild never exposes the server by itself.

An Android phone is a REMOTE SCREEN for this app, never a copy of it: the LiDAR and the Pico are USB
devices on the PC and the server is Python. Nothing here claims otherwise; these tests only check that
the page a phone loads carries a usable icon and name, and that the network default stays shut.
"""
import json
import re
import struct
from pathlib import Path

from backend.config import DEFAULTS

PUBLIC = Path(__file__).resolve().parent.parent / "frontend" / "public"
INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"


def png_size(p: Path):
    """Width and height out of the PNG's IHDR, so a placeholder or a half-written file fails here."""
    b = p.read_bytes()
    assert b[:8] == b"\x89PNG\r\n\x1a\n", f"{p.name} is not a PNG"
    assert b[12:16] == b"IHDR", f"{p.name} has no IHDR where one must be"
    return struct.unpack(">II", b[16:24])


def test_the_manifest_gives_android_everything_it_needs_for_a_home_screen_entry():
    m = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert m["name"] and m["short_name"] == "BANTAY"
    assert m["start_url"] == "/" and m["scope"] == "/", "the app is served from the server root"
    assert m["display"] == "standalone"
    sizes = {i["sizes"] for i in m["icons"]}
    assert {"192x192", "512x512"} <= sizes, "Android wants a 192 and a 512 icon"
    assert any(i.get("purpose") == "maskable" for i in m["icons"]), (
        "without a maskable icon Android crops the mark inside its own shape")


def test_every_icon_the_manifest_names_exists_at_the_size_it_claims():
    m = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    for i in m["icons"]:
        f = PUBLIC / i["src"].lstrip("/")
        assert f.is_file(), f"{i['src']} is in the manifest but not in frontend/public"
        w, h = png_size(f)
        assert "%dx%d" % (w, h) == i["sizes"], f"{i['src']} is {w}x{h}, the manifest says {i['sizes']}"


def test_the_page_links_the_manifest_and_the_touch_icon():
    s = INDEX.read_text(encoding="utf-8")
    assert 'rel="manifest" href="/manifest.webmanifest"' in s
    assert 'rel="apple-touch-icon"' in s
    assert 'name="theme-color"' in s
    viewport = re.search(r'<meta name="viewport" content="([^"]*)"', s)
    assert viewport, "index.html has no viewport meta"
    assert "viewport-fit=cover" not in viewport.group(1), (
        "nothing in styles.css reads safe-area insets, so cover would put content under the notch")


def test_a_rebuild_never_opens_the_server_to_the_network_on_its_own():
    """THE ONE THAT MATTERS. Local network access is the researcher's switch, per installation, and the
    shipped default stays 127.0.0.1. Turning it on for everybody by editing this default would expose
    every install the moment it updated."""
    assert DEFAULTS["web_lan_enabled"] is False
    assert DEFAULTS["web_https"] is False
