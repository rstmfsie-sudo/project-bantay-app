# Bantay v1.2 - TFT + indicator lamp bench test
# MicroPython, Raspberry Pi Pico W
# TFT: 2.4" ILI9341 240x320 on SPI1 (SCK GP10, MOSI GP11, RST GP12, DC GP13, CS GP14, LED GP15)
# Lamps: LEFT R/Y/G = GP0/GP1/GP2, RIGHT R/Y/G = GP3/GP6/GP7 (active high, common GND)

from machine import Pin, SPI
import framebuf
import time

# ---------------- TFT ----------------
spi = SPI(1, baudrate=40_000_000, polarity=0, phase=0, sck=Pin(10), mosi=Pin(11))
# Control pins are created after SPI so SPI1's default MISO pin cannot claim them.
rst = Pin(12, Pin.OUT, value=1)
dc = Pin(13, Pin.OUT, value=0)
cs = Pin(14, Pin.OUT, value=1)
bl = Pin(15, Pin.OUT, value=0)

W, H = 240, 320


def rgb(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def cmd(c, data=None):
    cs(0)
    dc(0)
    spi.write(bytes([c]))
    if data:
        dc(1)
        spi.write(bytes(data))
    cs(1)


def window(x0, y0, x1, y1):
    cmd(0x2A, [x0 >> 8, x0 & 0xFF, x1 >> 8, x1 & 0xFF])
    cmd(0x2B, [y0 >> 8, y0 & 0xFF, y1 >> 8, y1 & 0xFF])
    cmd(0x2C)


def fill(x, y, w, h, c):
    window(x, y, x + w - 1, y + h - 1)
    chunk = bytes([c >> 8, c & 0xFF]) * 256
    n = w * h
    cs(0)
    dc(1)
    while n >= 256:
        spi.write(chunk)
        n -= 256
    if n:
        spi.write(chunk[: n * 2])
    cs(1)


def text(s, x, y, fg, bg, scale=2):
    # Built-in 8x8 font, scaled up. Bytes swapped for the ILI9341 (big-endian).
    swap = lambda c: ((c & 0xFF) << 8) | (c >> 8)
    w = len(s) * 8
    buf = bytearray(w * 8 * 2)
    fb = framebuf.FrameBuffer(buf, w, 8, framebuf.RGB565)
    fb.fill(swap(bg))
    fb.text(s, 0, 0, swap(fg))
    out = bytearray()
    for row in range(8):
        line = bytearray()
        for col in range(w):
            k = (row * w + col) * 2
            line += bytes(buf[k:k + 2]) * scale
        for _ in range(scale):
            out += line
    window(x, y, x + w * scale - 1, y + 8 * scale - 1)
    cs(0)
    dc(1)
    spi.write(out)
    cs(1)


def tft_init():
    rst(0)
    time.sleep_ms(50)
    rst(1)
    time.sleep_ms(150)
    cmd(0x01)              # software reset
    time.sleep_ms(150)
    cmd(0x11)              # sleep out
    time.sleep_ms(120)
    cmd(0x3A, [0x55])      # 16-bit colour
    cmd(0x36, [0x08])      # portrait, BGR. Upside down: 0x88. Mirrored + upside down: 0xC8
    cmd(0x29)              # display on
    time.sleep_ms(20)
    bl(1)                  # backlight on


# ---------------- Lamps ----------------
LAMP_PINS = {
    "LEFT": {"RED": 0, "YELLOW": 1, "GREEN": 2},   # set GREEN to 22 if the wire is on pin 29
    "RIGHT": {"RED": 3, "YELLOW": 6, "GREEN": 7},
}


def out_pin(n):
    try:
        return Pin(n, Pin.OUT, value=0, drive=Pin.DRIVE_3)  # 12 mA, if firmware supports it
    except (TypeError, AttributeError, ValueError):
        return Pin(n, Pin.OUT, value=0)


lamp = {side: {col: out_pin(n) for col, n in m.items()} for side, m in LAMP_PINS.items()}


def all_off():
    for m in lamp.values():
        for p in m.values():
            p(0)


def show(side, colour):
    # Only one colour per lamp at a time.
    for c, p in lamp[side].items():
        p(1 if c == colour else 0)


# ---------------- Test ----------------
BLACK, WHITE = 0x0000, 0xFFFF
COL = {"RED": rgb(255, 0, 0), "YELLOW": rgb(255, 220, 0), "GREEN": rgb(0, 200, 0)}

try:
    all_off()
    tft_init()

    print("TFT: colour bars")
    for c in (rgb(255, 0, 0), rgb(0, 255, 0), rgb(0, 0, 255), WHITE):
        fill(0, 0, W, H, c)
        time.sleep_ms(500)

    fill(0, 0, W, H, BLACK)
    text("BANTAY 1.2", 40, 20, WHITE, BLACK, 2)
    text("TFT + LAMP TEST", 0, 60, WHITE, BLACK, 2)

    for side in ("LEFT", "RIGHT"):
        for colour in ("RED", "YELLOW", "GREEN"):
            print("Lamp:", side, colour)
            fill(0, 130, W, 40, BLACK)
            text(side + " " + colour, 24, 140, COL[colour], BLACK, 2)
            show(side, colour)
            time.sleep(2)
            all_off()

    print("Lamp: CRITICAL pattern (both red, 4 Hz)")
    fill(0, 130, W, 40, BLACK)
    text("CRITICAL", 56, 140, COL["RED"], BLACK, 2)
    for i in range(24):
        on = i % 2 == 0
        lamp["LEFT"]["RED"](on)
        lamp["RIGHT"]["RED"](on)
        time.sleep_ms(125)

    all_off()
    fill(0, 130, W, 40, BLACK)
    text("TEST DONE", 48, 140, COL["GREEN"], BLACK, 2)
    print("Test done")

finally:
    all_off()
