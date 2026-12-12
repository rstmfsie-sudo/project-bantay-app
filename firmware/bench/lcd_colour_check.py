"""Red comes out blue. Which MADCTL byte does this panel actually want?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed.

rgb565() in the firmware packs RED into the top 5 bits. MADCTL bit 3 (0x08) is the BGR bit, which tells
the controller how the glass is wired. Set wrongly, red and blue trade places and nothing else changes -
green is symmetric and looks right either way, which is how this hides.

  0xA8 = MY | MV | BGR   landscape, BGR  <- what firmware 3.1 ships today
  0xA0 = MY | MV         landscape, RGB  <- the same rotation, BGR bit cleared

Only the colour bit differs. Both are landscape, so the picture must not rotate between the two passes.
If it does, say so, because then something other than the BGR bit is involved.

Changes no wiring, writes no file, touches no UART and no lamp.
"""
import time
from machine import Pin, SPI

SCK, MOSI, RST, DC, CS, BL = 10, 11, 12, 13, 14, 15
W, H = 320, 240

# SPI(1, ...) first with NO miso=, control pins after: SPI1's default RX is GP12, the RESET line.
spi = SPI(1, baudrate=1_000_000, polarity=0, phase=0, sck=Pin(SCK), mosi=Pin(MOSI))
rst = Pin(RST, Pin.OUT, value=1)
dc = Pin(DC, Pin.OUT, value=0)
cs = Pin(CS, Pin.OUT, value=1)
bl = Pin(BL, Pin.OUT, value=0)


def cmd(c, data=None):
    cs(0); dc(0); spi.write(bytes([c]))
    if data:
        dc(1); spi.write(bytes(data))
    cs(1)


def fill(colour):
    cmd(0x2A, [0, 0, (W - 1) >> 8, (W - 1) & 0xFF])
    cmd(0x2B, [0, 0, (H - 1) >> 8, (H - 1) & 0xFF])
    cmd(0x2C)
    cs(0); dc(1)
    row = bytes([colour >> 8, colour & 0xFF]) * W
    for _ in range(H):
        spi.write(row)
    cs(1)


def bring_up(madctl):
    rst(0); time.sleep_ms(50)
    rst(1); time.sleep_ms(150)
    cmd(0x01); time.sleep_ms(150)
    cmd(0x11); time.sleep_ms(120)
    cmd(0x3A, [0x55])
    cmd(0x36, [madctl])
    cmd(0x29); time.sleep_ms(20)
    bl(1)


# rgb565() exactly as the firmware defines it, so this tests the firmware's own colours.
def rgb565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


for madctl in (0xA8, 0xA0):
    print("\n==== MADCTL 0x%02X ====" % madctl)
    bring_up(madctl)
    for name, value in (("RED", rgb565(255, 0, 0)),
                        ("GREEN", rgb565(0, 255, 0)),
                        ("BLUE", rgb565(0, 0, 255))):
        print("  sending %s (0x%04X) - what colour is on the panel?" % (name, value))
        fill(value)
        time.sleep(3)
    print("  (that was RED, then GREEN, then BLUE as the firmware would send them)")
    time.sleep(1)

bl(0)
print("\n================ WHAT TO TELL ME ================")
print("For EACH pass, the three colours you actually saw, in order. For example:")
print("  0xA8: blue, green, red")
print("  0xA0: red, green, blue")
print("")
print("The pass that showed RED, GREEN, BLUE in that order is the correct byte for this panel.")
print("Also say whether the IMAGE ROTATED between the two passes. It must not: both are landscape,")
print("and only the colour bit differs.")
print("=================================================")
