"""Is the YDLIDAR talking on GP21 now that it has a real 5 V supply?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Paste the whole output.

The 9 V battery feeding the HW-131 could not hold the ~300-400 mA a T-mini Plus pulls with its motor
turning, so it sagged and the LiDAR never scanned. This re-runs the only measurement that matters at
the one rate the T-mini Plus uses: 230400.

Expected if it is alive and scanning: AA 55 many times, and thousands of bytes per second. The manual
gives ~1.1 KB per 50 ms, so ~22000 B/s. The earlier failing runs gave 661-1114 B/s and zero AA 55.
"""
import time
from machine import Pin, UART

RX, TX, BAUD, RUN_MS = 21, 20, 230400, 3000
u = UART(1, baudrate=BAUD, bits=8, parity=None, stop=1,
         tx=Pin(TX), rx=Pin(RX), rxbuf=2048)
try:
    time.sleep_ms(50)
    while u.any():
        u.read(u.any())
    u.write(b"\xa5\x65")                      # stop, in case it was left scanning
    time.sleep_ms(100)
    while u.any():
        u.read(u.any())
    u.write(b"\xa5\x60")                      # start scan
    total, hits, first = 0, 0, b""
    tail = b""
    t_end = time.ticks_add(time.ticks_ms(), RUN_MS)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        n = u.any()
        if n:
            c = u.read(n)
            if c:
                total += len(c)
                if len(first) < 48:
                    first += c[:48 - len(first)]
                scan = tail + c                # tail carries a header split across two reads
                i = 0
                while True:
                    j = scan.find(b"\xaa\x55", i)
                    if j < 0:
                        break
                    hits += 1
                    i = j + 2
                tail = scan[-1:]
    u.write(b"\xa5\x65")
finally:
    u.deinit()

print("230400 on GP%d: %d bytes in %d ms (%.0f B/s), AA55 x%d"
      % (RX, total, RUN_MS, total * 1000.0 / RUN_MS, hits))
print("first bytes: %s" % " ".join("%02X" % x for x in first))
print("\n================ VERDICT ================")
if hits > 20 and total > 20000:
    print("THE LIDAR IS SCANNING. Power was the whole problem.")
    print("Tell me and I will move the right TF-Luna to a PIO software UART so UART1 is free for it.")
elif hits > 0:
    print("Some AA55, but only %d bytes (%.0f B/s) against ~22000 B/s expected." % (total, total * 1000.0 / RUN_MS))
    print("It is answering but not scanning freely: still short of current, or the motor is stalling.")
else:
    print("No AA55 at 230400. The LiDAR's TX is still not on GP21, whatever the supply does.")
    print("Check the green wire's joint at the LiDAR end before anything else.")
print("=========================================")
