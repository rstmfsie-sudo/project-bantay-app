"""Write the Android/PWA home-screen icons from the same geometry the firmware draws.

    python tools/make_icons.py

The mark is logo_rects() out of firmware/pico_rangefinders/main.py, which takes its proportions from
frontend/public/logo.svg's 256-unit viewBox, so the phone icon, the LCD splash and the desktop icon cannot
drift apart. The PNG writer is Buf from tools/preview_lcd.py. No third-party dependency, by design: this
runs in the project venv with nothing installed for it.

Output (committed, not built at install time): frontend/public/icon-192.png, icon-512.png,
icon-maskable-512.png. The maskable one keeps the mark inside the inner 80% that Android may not crop.
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BG = (26, 25, 23)                 # --bg #1A1917 from frontend/src/styles.css


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def icon(fw, buf_cls, rgb, size, safe=1.0):
    """The mark centred on the theme background. `safe` shrinks it for a maskable icon."""
    img = buf_cls(size, size, BG)
    w = max(1, int(size * 0.78 * safe))
    rects = fw.logo_rects(0, 0, w)
    h = max(r[1] + r[3] for r in rects)
    ox, oy = (size - w) // 2, (size - h) // 2
    for x, y, rw, rh, col in rects:
        img.rect(ox + x, oy + y, rw, rh, rgb(col))
    return img.png()


def main():
    preview = _load("bantay_preview", ROOT / "tools" / "preview_lcd.py")
    fw = preview.load_firmware()
    out = ROOT / "frontend" / "public"
    for name, size, safe in (("icon-192.png", 192, 1.0), ("icon-512.png", 512, 1.0),
                             ("icon-maskable-512.png", 512, 0.8)):
        (out / name).write_bytes(icon(fw, preview.Buf, preview.rgb, size, safe))
        print("wrote %s" % (out / name))


if __name__ == "__main__":
    sys.exit(main())
