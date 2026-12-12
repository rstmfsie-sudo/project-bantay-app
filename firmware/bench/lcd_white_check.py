"""Why is the panel white? Run this in Thonny on the Pico (COM5) and watch the screen.

Close PROJECT B.A.N.T.A.Y. first - the app holds COM5 and Thonny will not connect while it does.

Established on this unit so far: GP15 switches the backlight, and nothing draws at 40 MHz with the
bench ordering. An earlier version of this script then ran a speed ladder with spi.init(), which was a
MISTAKE: re-running the SPI1 setup re-claims GP12, the display RESET, as SPI1's default RX pin. That is
the very hazard the firmware's ordering exists to avoid, so those lower-speed results proved nothing.

Here every attempt builds a FRESH SPI object and then re-creates the control pins after it, in the
firmware's order, so RESET is always ours.

Three passes, each a different suspect:
  1. Speed, properly tested. 40 / 8 / 1 MHz, each fully re-initialised.
  2. The RESET lead. One pass that never touches RST and relies on the 0x01 software reset instead.
     If this one draws and the others did not, the RST lead is the fault.
  3. The pin toggle, for a multimeter, if nothing draws at all.

It drives NO lamp and touches no UART, so it cannot disturb the TF-Luna wiring, and it writes no file,
so main.py is left exactly as it is.
"""
import os
import sys
import time
from machine import Pin, SPI

SCK, MOSI, RST, DC, CS, BL = 10, 11, 12, 13, 14, 15
W, H = 320, 240
MADCTL = 0xA8                    # landscape, as the panel is mounted now; 0x08 was the portrait bench value
SPEEDS = (40_000_000, 8_000_000, 1_000_000)


def ask(q):
    print("\n>>> " + q)
    try:
        return input("    type y or n, then Enter: ").strip().lower().startswith("y")
    except Exception:
        return False


class Panel:
    """One complete, fresh bring-up of the display.

    ORDER MATTERS and is the whole point of this class: SPI(1, ...) with NO miso= is constructed first,
    then rst/dc/cs/bl, because SPI1's default RX pin is GP12 = RESET. Never reuse an SPI object and call
    init() on it again - that silently takes GP12 back.
    """

    def __init__(self, hz):
        self.spi = SPI(1, baudrate=hz, polarity=0, phase=0, sck=Pin(SCK), mosi=Pin(MOSI))
        self.rst = Pin(RST, Pin.OUT, value=1)
        self.dc = Pin(DC, Pin.OUT, value=0)
        self.cs = Pin(CS, Pin.OUT, value=1)
        self.bl = Pin(BL, Pin.OUT, value=0)
        self.bl(1)

    def cmd(self, c, data=None):
        self.cs(0); self.dc(0); self.spi.write(bytes([c]))
        if data:
            self.dc(1); self.spi.write(bytes(data))
        self.cs(1)

    def fill(self, colour):
        self.cmd(0x2A, [0, 0, (W - 1) >> 8, (W - 1) & 0xFF])
        self.cmd(0x2B, [0, 0, (H - 1) >> 8, (H - 1) & 0xFF])
        self.cmd(0x2C)
        self.cs(0); self.dc(1)
        row = bytes([colour >> 8, colour & 0xFF]) * W
        for _ in range(H):
            self.spi.write(row)
        self.cs(1)

    def init(self, use_rst=True):
        if use_rst:
            self.rst(0); time.sleep_ms(50)
            self.rst(1); time.sleep_ms(150)
        self.cmd(0x01); time.sleep_ms(150)        # software reset
        self.cmd(0x11); time.sleep_ms(120)        # sleep out
        self.cmd(0x3A, [0x55])                    # 16-bit colour
        self.cmd(0x36, [MADCTL])
        self.cmd(0x29); time.sleep_ms(20)         # display on

    def show(self):
        for name, colour in (("RED", 0xF800), ("GREEN", 0x07E0)):
            print("    filling", name)
            self.fill(colour)
            time.sleep(2)


print("MicroPython:", sys.version)
print("files on the Pico:", os.listdir("/"))
print("main.py present:", "main.py" in os.listdir("/"))

# ---------------------------------------------------------------- 1. speed, tested properly
print("\n--- PASS 1: SPEED ---")
good = None
for hz in SPEEDS:
    print("\n  fresh bring-up at %.1f MHz" % (hz / 1e6))
    p = Panel(hz)
    p.init()
    p.show()
    if ask("At %.1f MHz, did you see RED then GREEN?" % (hz / 1e6)):
        good = hz
        break

# ---------------------------------------------------------------- 2. the RESET lead
no_rst = False
if good is None:
    print("\n--- PASS 2: NO HARDWARE RESET ---")
    print("  1 MHz, RST left high the whole time, software reset only.")
    p = Panel(SPEEDS[-1])
    p.init(use_rst=False)
    p.show()
    no_rst = ask("This time, did you see RED then GREEN?")

print("\n================ VERDICT ================")
if good:
    print("The wiring is intact. The panel draws at %.1f MHz." % (good / 1e6))
    if good == SPEEDS[0]:
        print("It drew at the firmware's own 40 MHz, so the link is not the fault:")
        print("main.py is not running its display code. Press Ctrl-D to soft-reboot and read the")
        print("output. A healthy firmware prints a BOOT line at once; a traceback names the fault.")
    else:
        print("It does NOT draw at the firmware's 40 MHz. That is signal integrity, not a broken wire:")
        print("the leads became longer or noisier when the panel was rotated.")
        print("Fix the leads first - shorter, with a ground return beside the clock. Only if that fails")
        print("set TFT_SPI_HZ in firmware/pico_rangefinders/main.py to %d and record why in CLAUDE.md," % good)
        print("because 40 MHz is a physical bench result and lowering it changes that record.")
elif no_rst:
    print("It draws only when RST is never pulled low, so the RESET lead is the fault:")
    print("GP12 (pin 16) to the module's RESET. Reseat or replace that one lead.")
    print("Do NOT 'fix' this by removing the hardware reset from the firmware - a display that cannot")
    print("be reset cannot be recovered when it locks up mid-drive.")
else:
    print("Nothing draws at any speed, with or without the hardware reset.")
    print("Run the pin toggle below and probe the MODULE end of each lead.")
print("=========================================")

# ---------------------------------------------------------------- 3. which line is broken
if good is None and not no_rst:
    print("\n--- PASS 3: PIN TOGGLE ---")
    print("Multimeter on the MODULE end of each lead, black probe on module GND.")
    print("A live lead swings 0 V to 3.3 V, so a DC meter reads about 1.6 V. A dead one sits flat.\n")
    for label, gp, physical in (("SCK ", SCK, "pin 14"), ("MOSI", MOSI, "pin 15"), ("RST ", RST, "pin 16"),
                                ("DC  ", DC, "pin 17"), ("CS  ", CS, "pin 19")):
        print("  toggling %s  GP%-2d  %s  for 8 seconds" % (label, gp, physical))
        pin = Pin(gp, Pin.OUT)
        end = time.ticks_add(time.ticks_ms(), 8000)
        while time.ticks_diff(end, time.ticks_ms()) > 0:
            pin(1); time.sleep_ms(5); pin(0); time.sleep_ms(5)
    print("\nAny lead that did not swing is the fault, between that Pico pin and the module.")
    print("If all five swing at the module end, the leads are fine: check the module's own 3V3")
    print("(pin 36) and GND (pin 18), because the backlight can be lit from a separate rail.")
