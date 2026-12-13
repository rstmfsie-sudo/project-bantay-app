"""The motor turns and green is connected. Is the LiDAR streaming at all, and at what rate?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Change no wiring. Paste it all.

WHAT IS ESTABLISHED (2026-12-13):
  - Yellow on GP20 is good. A5 60 started the motor, twice.
  - Green on GP21 is good. gp21_pull_test.py read 400 of 400 ones under the internal PULL-DOWN, so a
    real output is holding it high. The GP9 control wandered (378 up, 393 down) as a live UART should,
    so the method was sound. The earlier "green is open" call is WITHDRAWN.
  - GP21 carried 5 B/s with the motor off and 79 B/s with it turning, no AA 55, no valid packet.

A line that idles high and carries 79 B/s is a transmitter standing still, not one sending 22000 B/s.
So either the LiDAR never reaches scan speed, or the receive rate is wrong.

The motor keeps turning after A5 60, so this starts the scan once at 230400 and then reopens the
receiver at each rate in turn. A wrong rate shows noise; the right one shows AA 55 and thousands of
bytes per second.
"""
import gc
import time
from machine import Pin, UART

TX, RX = 20, 21
RATES = (230400, 115200, 460800, 128000)
LISTEN_MS = 700

u = UART(1, baudrate=230400, bits=8, parity=None, stop=1, tx=Pin(TX), rx=Pin(RX), rxbuf=512)
u.write(b"\xa5\x60")
u.deinit()
print("A5 60 sent at 230400. Waiting 1500 ms for the motor.\n")
time.sleep_ms(1500)

best = (0, 0, 0)
for baud in RATES:
    gc.collect()
    v = None
    total, first = 0, b""
    tail = b""
    hits = 0
    try:
        v = UART(1, baudrate=baud, bits=8, parity=None, stop=1, tx=Pin(TX), rx=Pin(RX), rxbuf=2048)
        time.sleep_ms(20)
        while v.any():
            v.read(v.any())
        t_end = time.ticks_add(time.ticks_ms(), LISTEN_MS)
        while time.ticks_diff(t_end, time.ticks_ms()) > 0:
            n = v.any()
            if n:
                c = v.read(n)
                if c:
                    total += len(c)
                    if len(first) < 24:
                        first += c[:24 - len(first)]
                    s = tail + c
                    i = 0
                    while True:
                        j = s.find(b"\xaa\x55", i)
                        if j < 0:
                            break
                        hits += 1
                        i = j + 2
                    tail = s[-1:]
    except Exception as e:
        print("  %d: %s" % (baud, e))
    finally:
        if v:
            try:
                v.deinit()
            except Exception:
                pass
    print("%-7d %5d bytes (%6.0f B/s)  AA55 x%d" % (baud, total, total * 1000.0 / LISTEN_MS, hits))
    print("        %s" % " ".join("%02X" % x for x in first))
    if hits > best[0] or (hits == best[0] and total > best[1]):
        best = (hits, total, baud)

w = UART(1, baudrate=230400, bits=8, parity=None, stop=1, tx=Pin(TX), rx=Pin(RX), rxbuf=64)
w.write(b"\xa5\x65")
time.sleep_ms(50)
w.deinit()

hits, total, baud = best
print("\n================ VERDICT ================")
if hits > 10:
    print("STREAMING AT %d BAUD: AA55 x%d, %d bytes." % (baud, hits, total))
    print("Tell me the rate and I will set it and wire the scan through to the PC.")
elif total < 2000:
    print("STILL ALMOST SILENT at every rate: best was %d bytes at %d baud." % (total, baud))
    print("The wiring is proven good, so the LiDAR is not reaching scan speed. That is POWER.")
    print("Tell me what feeds the HW-131 now. A 9 V battery cannot hold the 300-400 mA the motor")
    print("needs; it judders instead of spinning, and a juddering T-mini Plus never streams.")
    print("A 5 V USB charger or bench supply rated 1 A or more is what this wants.")
else:
    print("Bytes but no header: best %d bytes at %d baud, AA55 x%d." % (total, baud, hits))
    print("Paste the hex above and I will read it.")
print("=========================================")
