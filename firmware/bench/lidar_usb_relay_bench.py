"""Can the Pico relay the LiDAR's 13 kB/s to the PC over USB while MicroPython does the work?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Paste the whole output.

THE HARDWARE IS PROVEN (2026-12-13). With red on Pico pin 40 (VBUS) and black on pin 38, GP20 carrying
yellow and GP21 carrying green, lidar_capture.py read 39311 bytes in 3 s: 13104 B/s, 329 packets, ZERO
bad checksums. 110 packets/s x 40 samples / 6 Hz = 731 points per revolution, which is T-mini Plus
spec. The earlier "~22000 B/s expected" was wrong: that figure is for 12 Hz, and this unit runs 6 Hz.

WHY THIS BENCHMARK. The Pico has no LiDAR path to the PC of its own. To use GP20/GP21 the firmware has
to forward every scan byte over USB CDC, on top of reading three TF-Lunas, driving the ILI9341 at
40 MHz and running the lamps. If MicroPython cannot move 13104 B/s through sys.stdout, the whole
approach is dead and no amount of code fixes it. Ten seconds now saves a few hundred wasted lines.

It does NOT write to the display or read the other sensors, so a pass here is the ceiling, not a
promise. A fail is final; a pass still has to survive the real main loop.

WHY IT RELAYS DOTS AND NOT THE SCAN BYTES. The first version wrote the raw scan straight to stdout and
killed Thonny's backend: Thonny speaks its own protocol to the Pico over this same USB CDC channel, so
null and control bytes desync it. Throughput depends on how MANY bytes go through, not on what they
are, so this writes the same count as b"." and measures the identical path. The real firmware will
need framing that the backend can tell apart from the NMEA lines; that is a design problem, not a
throughput one.
"""
import sys
import time
from machine import Pin, UART

TX, RX, BAUD = 20, 21, 230400
RUN_MS = 3000
CHUNK = 256

out = sys.stdout.buffer
u = UART(1, baudrate=BAUD, bits=8, parity=None, stop=1, tx=Pin(TX), rx=Pin(RX), rxbuf=4096)
read_total = sent_total = 0
t_write = 0
try:
    while u.any():
        u.read(u.any())
    u.write(b"\xa5\x60")
    t_end = time.ticks_add(time.ticks_ms(), 1200)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        n = u.any()
        if n:
            u.read(n)
    print("relaying for %d ms. The dots below are the relayed byte count, not the scan.\n" % RUN_MS)
    t_end = time.ticks_add(time.ticks_ms(), RUN_MS)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        n = u.any()
        if n:
            c = u.read(min(n, CHUNK))
            if c:
                read_total += len(c)
                t0 = time.ticks_us()
                w = out.write(b"." * len(c))    # same byte count, printable: see the docstring
                t_write += time.ticks_diff(time.ticks_us(), t0)
                sent_total += w if w else 0
    u.write(b"\xa5\x65")
finally:
    u.deinit()

print("\n\nread %d bytes (%.0f B/s), relayed %d bytes"
      % (read_total, read_total * 1000.0 / RUN_MS, sent_total))
print("time inside stdout.write: %d ms of %d ms (%.0f%%)"
      % (t_write // 1000, RUN_MS, t_write / 10.0 / RUN_MS))
print("\n================ VERDICT ================")
if read_total < 20000:
    print("THE READ ITSELF COLLAPSED: %d bytes against 39311 in the same window." % read_total)
    print("Relaying starves the UART read, so the Pico cannot be the LiDAR's path to the PC.")
elif sent_total < read_total * 0.95:
    print("USB DROPPED DATA: relayed %d of %d bytes read." % (sent_total, read_total))
    print("The Pico cannot carry the scan. Use the LiDAR's own USB adapter into the PC instead.")
elif t_write > RUN_MS * 400:
    print("IT KEEPS UP, BUT ONLY JUST: %.0f%% of the time is spent in stdout.write." % (t_write / 10.0 / RUN_MS))
    print("Adding the display, three TF-Lunas and the lamps on top will break it.")
else:
    print("THE PICO CAN RELAY IT: %d bytes read, %d relayed, %.0f%% of the time writing."
          % (read_total, sent_total, t_write / 10.0 / RUN_MS))
    print("Headroom is there for the display and the sensors. I will write the bridge.")
print("=========================================")
