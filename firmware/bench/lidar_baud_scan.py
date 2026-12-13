"""The LiDAR IS transmitting on GP21. At what baud rate? Shows the raw bytes.

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Paste the WHOLE output.

If Thonny reports "Script produced errors" or cannot interrupt, press Stop/Restart or replug the Pico
and run again. An earlier version of this script opened UART1 eight times with an 8 KB rxbuf and an
8 KB capture buffer, which fragments a ~190 KB MicroPython heap. This one keeps every allocation
small, collects garbage between rates, and frees the UART in a finally block.

WHERE WE ARE. lidar_doctor.py read 1983 bytes on GP21 in 3 s: the device is alive and talking on the
wire you called green. But no AA 55 header appeared, and 661 bytes/s is about 3% of the ~22000 bytes/s
a scanning T-mini Plus produces (docs/HARDWARE.md: ~1.1 KB per 50 ms). So either the rate is wrong or
that trickle is not data at all.

IGNORE THE EDGE COUNTS from lidar_doctor.py stage 2. Polling two pins from MicroPython takes tens of
microseconds per loop while a bit here lasts 1-8 us, so that counter aliases and undercounts wildly.
Byte counts through the real UART are the only measurement worth reading, and this script uses those.

HOW THE RIGHT RATE ANNOUNCES ITSELF: AA 55 repeats, the rate jumps to thousands of bytes per second,
and the hex looks structured instead of random.

Set PART = 2 and run again to try the faster rates; they are split so neither run is long or large.
"""
import gc
import time
from machine import Pin, UART

TX, RX = 20, 21            # UART1's only legal mapping: TX must be GP20, RX must be GP21
SYNC, CMD_SCAN, CMD_STOP = 0xA5, 0x60, 0x65
HEADER = b"\xaa\x55"
LISTEN_MS = 800
CAP = 256                  # bytes kept for the hex preview; the counter still sees everything

PART = 1                   # 1 = the slower rates, 2 = the faster ones
BAUDS = (115200, 128000, 153600, 230400) if PART == 1 else (256000, 460800, 512000, 921600)


def try_baud(baud):
    """Returns (total bytes, AA55 hits, first CAP bytes). Frees the UART whatever happens."""
    u = None
    buf = bytearray()
    total = 0
    try:
        u = UART(1, baudrate=baud, bits=8, parity=None, stop=1,
                 tx=Pin(TX), rx=Pin(RX), rxbuf=1024)
        time.sleep_ms(30)
        while u.any():
            u.read(u.any())
        u.write(bytes((SYNC, CMD_STOP)))
        time.sleep_ms(80)
        while u.any():
            u.read(u.any())
        u.write(bytes((SYNC, CMD_SCAN)))
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < LISTEN_MS:
            n = u.any()
            if n:
                c = u.read(n)
                if c:
                    total += len(c)
                    if len(buf) < CAP:
                        buf.extend(c[:CAP - len(buf)])
        u.write(bytes((SYNC, CMD_STOP)))
    except Exception as e:
        print("   %d: %s" % (baud, e))
    finally:
        if u:
            try:
                u.deinit()
            except Exception:
                pass
    hits = 0
    i = 0
    while True:
        j = buf.find(HEADER, i)
        if j < 0:
            break
        hits += 1
        i = j + 2
    return total, hits, buf


print("part %d, listening %d ms per rate on GP%d\n" % (PART, LISTEN_MS, RX))
best = (0, 0, 0)
for baud in BAUDS:
    gc.collect()
    total, hits, buf = try_baud(baud)
    rate = total / (LISTEN_MS / 1000.0)
    print("%-7d %5d bytes (%6.0f B/s)  AA55 x%d" % (baud, total, rate, hits))
    print("        %s" % " ".join("%02X" % x for x in buf[:32]))
    if hits > best[0] or (hits == best[0] and total > best[1]):
        best = (hits, total, baud)
    del buf
    gc.collect()

hits, total, baud = best
print("\n================ VERDICT ================")
if hits > 5:
    print("THE BAUD RATE IS %d: AA55 appeared %d times." % (baud, hits))
    print("backend/config.py has baud 230400; tell me and I will change it if this differs.")
elif PART == 1:
    print("Nothing convincing in the slow rates. Best was %d with %d bytes, AA55 x%d."
          % (baud, total, hits))
    print("SET PART = 2 AT THE TOP AND RUN AGAIN for 256000 / 460800 / 512000 / 921600.")
else:
    print("No rate produced a reliable header. The hex above decides it:")
    print("  structured, repeating  -> the LiDAR, on a rate outside this list, or answering A5 60")
    print("     with an error rather than scanning - which fits the motor never turning.")
    print("  sparse and random      -> NOT data. A floating or noisy line looks exactly like this,")
    print("     which points back at the HW-131's ground not meeting the Pico's ground. That is the")
    print("     one thing no script can check, and it is one jumper wire.")
print("=========================================")
