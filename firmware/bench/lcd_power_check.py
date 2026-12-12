"""Last software test for the white panel: is the 3V3 rail sagging under the backlight?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed.

Every test so far has initialised the controller with the backlight already ON. The backlight is the
largest load on 3V3, and CLAUDE.md records the panel's current and the 3.3 V headroom as UNMEASURED. A
rail that sags browns out the ILI9341 while still lighting the LED - exactly the symptom here.

So: bring the controller up with the backlight OFF, draw, and only then switch the light on. If colour
appears, the fault is power, not the bus and not the firmware.

This proves nothing about the actual current. It only separates "cannot talk to the controller" from
"cannot keep the controller alive while the lamp is lit". Measuring the current still needs a meter.
"""
import time
from machine import Pin, SPI

SCK, MOSI, RST, DC, CS, BL = 10, 11, 12, 13, 14, 15
W, H = 320, 240
MADCTL = 0xA8

# SPI(1, ...) first with NO miso=, control pins after: SPI1's default RX is GP12, the RESET line.
spi = SPI(1, baudrate=1_000_000, polarity=0, phase=0, sck=Pin(SCK), mosi=Pin(MOSI))
rst = Pin(RST, Pin.OUT, value=1)
dc = Pin(DC, Pin.OUT, value=0)
cs = Pin(CS, Pin.OUT, value=1)
bl = Pin(BL, Pin.OUT, value=0)       # stays OFF through the whole bring-up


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


print("backlight OFF, bringing the controller up at 1 MHz")
rst(0); time.sleep_ms(50)
rst(1); time.sleep_ms(150)
cmd(0x01); time.sleep_ms(150)
cmd(0x11); time.sleep_ms(120)
cmd(0x3A, [0x55])
cmd(0x36, [MADCTL])
cmd(0x29); time.sleep_ms(20)

print("filling RED with the light still off")
fill(0xF800)
time.sleep(1)

print("\nWATCH THE PANEL NOW. Light comes on in 3 seconds and stays on for 6.")
time.sleep(3)
bl(1)
time.sleep(6)
bl(0)

print("\n================ VERDICT ================")
print("RED, even for a moment before it washed out:")
print("  the bus and the controller are fine and the 3V3 rail cannot carry the backlight.")
print("  Power the panel's LED from its own supply, or from VBUS through a transistor - not from")
print("  3V3(OUT). Measure the current before trusting any of it.")
print("")
print("Still white, or still dark:")
print("  software has nothing left to say. The bus, the reset, three clock rates and the power")
print("  ordering have all been ruled out. Measure 3V3 at the MODULE, and check continuity on")
print("  SCK GP10, MOSI GP11, RST GP12, DC GP13, CS GP14 from Pico pin to module pad.")
print("=========================================")
