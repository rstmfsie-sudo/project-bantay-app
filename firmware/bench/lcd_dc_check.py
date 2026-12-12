"""The panel shows STATIC, so the controller is alive. Which half of the bus is broken?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. No multimeter needed: the screen
itself is the instrument.

Static after sleep-out and display-on is the ILI9341 showing its own uninitialised GRAM. It proves the
COMMAND path works. The red fill before it proves the DATA path does not. The difference between the
two is the DC line, GP13 (pin 17): low for a command byte, high for data bytes.

This separates them for certain:
  - Display off / on (0x28 / 0x29) and inversion (0x21 / 0x20) take NO parameters, so they land even
    if DC is stuck low. If the screen reacts, commands are fine.
  - A fill needs DC to go high. If that still does nothing, DC is the fault.

Changes no wiring and writes no file.
"""
import time
from machine import Pin, SPI

SCK, MOSI, RST, DC, CS, BL = 10, 11, 12, 13, 14, 15
W, H = 320, 240
MADCTL = 0xA8


def ask(q):
    print("\n>>> " + q)
    try:
        return input("    type y or n, then Enter: ").strip().lower().startswith("y")
    except Exception:
        return False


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


# Backlight stays off through bring-up: that is the sequence that produced the static.
print("bringing the controller up at 1 MHz, light off")
rst(0); time.sleep_ms(50)
rst(1); time.sleep_ms(150)
cmd(0x01); time.sleep_ms(150)
cmd(0x11); time.sleep_ms(120)
cmd(0x3A, [0x55])
cmd(0x36, [MADCTL])
cmd(0x29); time.sleep_ms(20)
bl(1)
time.sleep(2)
print("you should be looking at static now")

# ---------------------------------------------------------------- 1. commands with no parameters
print("\n--- PARAMETERLESS COMMANDS (these work even with DC stuck low) ---")
for _ in range(3):
    print("  display OFF")
    cmd(0x28); time.sleep(1.5)
    print("  display ON")
    cmd(0x29); time.sleep(1.5)
blanked = ask("Did the picture BLANK and come back, three times?")

print("\n  inverting colours three times")
for _ in range(3):
    cmd(0x21); time.sleep(1.5)       # inversion on
    cmd(0x20); time.sleep(1.5)       # inversion off
inverted = ask("Did the static visibly CHANGE each time?")

# ---------------------------------------------------------------- 2. a write, which needs DC high
print("\n--- A FILL (this needs DC to go HIGH) ---")
print("  filling RED")
fill(0xF800)
time.sleep(3)
red = ask("Is the screen SOLID RED now?")

print("\n================ VERDICT ================")
if red:
    print("Everything works at 1 MHz. Re-run lcd_white_check.py to find the highest speed that")
    print("holds, and suspect the leads if 40 MHz still fails.")
elif blanked or inverted:
    print("COMMANDS LAND, DATA DOES NOT. That is the DC line: GP13, physical pin 17, to the")
    print("module's DC/RS pad.")
    print("")
    print("Without a meter, swap rather than measure:")
    print("  1. Reseat that one lead at both ends. Re-run this script.")
    print("  2. Still failing: move it to a spare jumper. Re-run.")
    print("  3. Still failing: the break is at a solder pad, not in the wire.")
    print("")
    print("Do not change the firmware. No pin assignment is wrong; one connection is.")
else:
    print("The screen did not react to a parameterless command either, so the static was left over")
    print("from the earlier run and nothing is getting through now. Treat CS (GP14, pin 19) and")
    print("SCK (GP10, pin 14) as the suspects, and reseat all five leads.")
print("=========================================")
