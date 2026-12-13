"""Does the YDLIDAR answer anything at all? Device info and health need no motor.

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Paste the whole output.

STATE WHEN THIS WAS WRITTEN (2026-12-13): power LED green, motor NOT spinning, GP21 reading 5 B/s of
noise at 230400 with zero AA 55. Green (the LiDAR's TX) is on GP21, yellow (its RX) on GP20.

The motor is SUPPOSED to be still until A5 60 arrives (manual sections 4 and 5), so a green LED with no
spin only means powered-and-idle. It does not mean broken.

A5 90 (device info) and A5 92 (health) both reply with an A5 5A response header and move no motor. So:

  reply to A5 90 or A5 92  -> yellow and green are both good, the link works both ways, and the
                              problem is only in starting the scan.
  no reply to anything      -> the command never reaches the LiDAR. Yellow is open, or the pads being
                              tapped are not the LiDAR's UART.

The Pico writes on GP20 because GP20 is UART1's TX pin. That part is not in doubt.
"""
import time
from machine import Pin, UART

TX, RX, BAUD = 20, 21, 230400
PROBES = ((b"\xa5\x90", "A5 90  device info"),
          (b"\xa5\x92", "A5 92  health"),
          (b"\xa5\x0d", "A5 0D  get frequency"),
          (b"\xa5\x60", "A5 60  START SCAN"))

u = UART(1, baudrate=BAUD, bits=8, parity=None, stop=1, tx=Pin(TX), rx=Pin(RX), rxbuf=2048)
replies = 0
try:
    for cmd, label in PROBES:
        while u.any():
            u.read(u.any())
        u.write(cmd)
        got = b""
        t_end = time.ticks_add(time.ticks_ms(), 600)
        while time.ticks_diff(t_end, time.ticks_ms()) > 0:
            n = u.any()
            if n:
                c = u.read(n)
                if c:
                    got += c
                    if len(got) > 64:
                        break
        hdr = got.find(b"\xa5\x5a")
        if hdr >= 0:
            replies += 1
        print("%-20s %3d bytes%s" % (label, len(got), "   A5 5A FOUND" if hdr >= 0 else ""))
        if got:
            print("    %s" % " ".join("%02X" % x for x in got[:32]))
    time.sleep_ms(300)
    n = u.any()
    after = u.read(n) if n else b""
    print("\nafter START SCAN, 300 ms later: %d bytes waiting" % len(after))
    u.write(b"\xa5\x65")
finally:
    u.deinit()

print("\n================ VERDICT ================")
if replies:
    print("THE LINK WORKS BOTH WAYS. %d of 4 commands got an A5 5A header." % replies)
    print("Yellow and green are fine. Only the scan start is failing.")
else:
    print("NOT ONE REPLY. The LiDAR never hears the Pico, so the motor will never start.")
    print("Yellow (GP20) is open, or the wires are tapped somewhere that is not the LiDAR's UART.")
    print("Next, to split those: short GP20 to GP21 with one jumper, nothing else attached, and run")
    print("firmware/bench/lidar_loopback.py. That tests the Pico's own UART with no LiDAR involved.")
print("=========================================")
