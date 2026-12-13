"""Is the Pico's UART1 itself working? No LiDAR involved.

WIRING: ONE jumper from GP20 (pin 26) to GP21 (pin 27). Disconnect the LiDAR's yellow and green first,
and power down the HW-131. Nothing else changes.

Run in Thonny on the Pico (COM5). This writes bytes out of GP20 and reads them back on GP21.

  bytes match     -> UART1 at 230400 is fine, and lidar_handshake.py's silence is the LiDAR's wiring.
  nothing back    -> the fault is on the Pico side: a damaged pin, or a solder bridge on GP20/GP21.

Put the LiDAR's wires back afterwards: green to GP21, yellow to GP20.
"""
import time
from machine import Pin, UART

PROBE = b"\xa5\x90\x5a\xa5\x00\xff\x55\xaa"
u = UART(1, baudrate=230400, bits=8, parity=None, stop=1, tx=Pin(20), rx=Pin(21), rxbuf=256)
try:
    while u.any():
        u.read(u.any())
    u.write(PROBE)
    got = b""
    t_end = time.ticks_add(time.ticks_ms(), 400)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0 and len(got) < len(PROBE):
        n = u.any()
        if n:
            got += u.read(n)
finally:
    u.deinit()

print("sent %s" % " ".join("%02X" % x for x in PROBE))
print("got  %s" % " ".join("%02X" % x for x in got))
print("\n================ VERDICT ================")
if got == PROBE:
    print("UART1 AT 230400 IS FINE. GP20 transmits, GP21 receives, both pins are healthy.")
    print("So the silence from the LiDAR is in its wiring or its pads, not in the Pico.")
elif got:
    print("Partial or corrupted: %d of %d bytes. A bad joint on the jumper, or a damaged pin."
          % (len(got), len(PROBE)))
else:
    print("NOTHING CAME BACK. With GP20 shorted to GP21 that cannot be the LiDAR's fault.")
    print("Check the jumper is really on pins 26 and 27, then suspect the pins themselves.")
print("=========================================")
