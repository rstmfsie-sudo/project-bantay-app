"""Render the Pico's LCD pages to a PNG, without a Pico and without a display.

    python tools/preview_lcd.py [out.png]

It imports the pure layout functions from firmware/pico_rangefinders/main.py - page_chrome, page_fields,
page_marks, radar_points, splash_chrome, splash_lines, splash_logo_rects - and draws what they return at
the panel's real size, so the opening screen and all four pages can be looked at before the firmware is
uploaded. There are no third-party dependencies: it writes the PNG itself.

WHAT THIS IS NOT. It is a drawing of the layout, not a photograph of the panel. Rectangles - the chrome,
the level bars, the radar dial and the BANTAY mark - are exact. TEXT IS NOT RENDERED: each string is shown
as its true glyph footprint, len*8*scale wide and 8*scale tall, in a dim wash of its own colour, which is
enough to judge alignment, balance and crowding but tells you nothing about legibility. Nothing here is
evidence that the real display shows anything; only looking at the hardware is that.
"""
import importlib.util
import math
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FW = ROOT / "firmware" / "pico_rangefinders" / "main.py"


def load_firmware():
    """Import the firmware module. main() is never called, so no `machine` module is needed."""
    spec = importlib.util.spec_from_file_location("bantay_fw_preview", FW)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rgb(v):
    """RGB565 back to the 8-bit triple a PNG wants."""
    return (((v >> 11) & 0x1F) << 3, ((v >> 5) & 0x3F) << 2, (v & 0x1F) << 3)


class Buf:
    def __init__(self, w, h, bg=(0, 0, 0)):
        self.w, self.h, self.px = w, h, bytearray(bytes(bg) * (w * h))

    def rect(self, x, y, w, h, col):
        for yy in range(max(0, y), min(self.h, y + h)):
            for xx in range(max(0, x), min(self.w, x + w)):
                k = (yy * self.w + xx) * 3
                self.px[k:k + 3] = bytes(col)

    def blit(self, other, x, y):
        for yy in range(other.h):
            k = ((y + yy) * self.w + x) * 3
            self.px[k:k + other.w * 3] = other.px[yy * other.w * 3:(yy + 1) * other.w * 3]

    def png(self):
        raw = b"".join(b"\x00" + bytes(self.px[i * self.w * 3:(i + 1) * self.w * 3]) for i in range(self.h))
        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
        return (b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def demo_state(fw):
    """One plausible moment: left at WARNING, right with no data at all, rear in CAUTION, PC connected."""
    return {"fw": fw.FW_VERSION,
            "readings": {"L": (120, 200, "OK"), "R": (-1, -1, "STALE"), "B": (318, 150, "OK")},
            "levels": {"L": 2, "R": 0, "B": 1}, "overall": 2,
            "host": {"lidar": 1, "objects": 7, "risk": "DANGER", "source": "serial"}, "host_age_ms": 120,
            "radar": (10.0, [0, 18, 24, 31, 0, 0, 12, 9, 40, 0, 55, 22, 0, 0, 33, 28, 19, 0,
                             0, 0, 26, 0, 44, 50, 0, 0, 14, 11, 0, 36, 0, 0, 21, 17, 0, 0]),
            "radar_age_ms": 180, "uptime_ms": 345000,
            "frames": {"L": (45678, 0), "R": (45600, 12), "B": (45321, 0)},
            "lamp_enabled": True, "lcd_frames": 1704, "lcd_errors": 0, "mem_free": 118 * 1024}


def panel(fw, rects, fields):
    b = Buf(fw.TFT_W, fw.TFT_H)
    for x, y, w, h, col in rects:
        b.rect(x, y, w, h, rgb(col))
    for _key, x, y, scale, text, col in fields:
        c = rgb(col)
        wash = tuple(int(v * 0.55) for v in c)
        for i, ch in enumerate(text):
            if ch != " ":
                b.rect(x + i * 8 * scale + 1, y + 1, 8 * scale - 2, 8 * scale - 2, wash)
        b.rect(x, y, len(text) * 8 * scale, 1, tuple(int(v * 0.9) for v in c))
    return b


def radar_dial(fw):
    """The rings, cross-hairs and points radar_static() and radar_draw() put on the panel."""
    cx, cy, r = fw.RADAR_CX, fw.RADAR_CY, fw.RADAR_R_PX
    px = r / fw.RADAR_MAX_M
    out = []
    for metres in fw.RADAR_RINGS_M:
        rr = metres * px
        for k in range(48):
            a = math.radians(k * 360.0 / 48)
            out.append((int(cx + rr * math.cos(a)), int(cy + rr * math.sin(a)), 2, 2, fw.C_DIM))
    out += [(cx - 1, cy - r, 2, 2 * r, fw.C_DIM), (cx - r, cy - 1, 2 * r, 2, fw.C_DIM),
            (cx - 3, cy - 3, 6, 6, fw.C_WHITE)]
    return out, px


def main(out_path):
    fw = load_firmware()
    st = demo_state(fw)
    panels = [("SPLASH", panel(fw, list(fw.splash_chrome()) + list(fw.splash_logo_rects()),
                               [("s%d" % i, x, y, s, t, (fw.C_CYAN, fw.C_WHITE, fw.C_GREY, fw.C_GREY)[min(i, 3)])
                                for i, (t, x, y, s) in enumerate(fw.splash_lines())]))]
    for p, name in enumerate(fw.LCD_PAGES):
        rects = list(fw.page_chrome(p)) + [(x, y, w, h, c) for _k, x, y, w, h, c in fw.page_marks(p, st)]
        if name == "RADAR":
            dial, px = radar_dial(fw)
            rects += dial
            for x, y in fw.radar_points(st["radar"][0], st["radar"][1], fw.RADAR_CX, fw.RADAR_CY, px):
                rects.append((x - 1, y - 1, 3, 3, fw.C_RED))
        panels.append((name, panel(fw, rects, fw.page_fields(p, st))))

    gap = 6
    sheet = Buf(len(panels) * (fw.TFT_W + gap) + gap, fw.TFT_H + 2 * gap, (40, 42, 48))
    for i, (_name, img) in enumerate(panels):
        sheet.blit(img, gap + i * (fw.TFT_W + gap), gap)
    Path(out_path).write_bytes(sheet.png())
    print("firmware %s, panel %dx%d, MADCTL 0x%02X"
          % (fw.FW_VERSION, fw.TFT_W, fw.TFT_H, fw.TFT_MADCTL))
    print("wrote %s  (%s)" % (out_path, ", ".join(n for n, _ in panels)))
    print("Text is a glyph footprint, not real type: this shows layout, not legibility.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "lcd-preview.png"))
