"""The LiDAR spins and talks. Now measure the scan stream properly.

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Paste the whole output.

WHAT CHANGED (2026-12-13): lidar_handshake.py sent A5 60, THE MOTOR SPUN, and 315 bytes arrived. So
yellow on GP20 delivers commands and green on GP21 carries the reply. Both wires are good. A5 90 and
A5 92 went unanswered, which does not matter: the scan is what the app needs.

WHY THE EARLIER NUMBERS WERE LOW. lidar_handshake.py read for only 300 ms after the start command, so
it caught the motor still spinning up: 315 bytes is 1050 B/s against the ~22000 B/s the manual implies
(~1.1 KB per 50 ms). This script waits SPINUP_MS before it starts counting, keeps draining so the
2048-byte buffer never overflows and hides the real rate, and validates whole packets.

Checksum is the 16-bit XOR from the manual section 3.1.6, transcribed from backend/ydlidar.py so the
two cannot drift. HEAD_SIZE 10, SAMPLE_SIZE 3 (intensity, dist_lo, dist_hi).
"""
import time
from machine import Pin, UART

TX, RX, BAUD = 20, 21, 230400
SPINUP_MS, RUN_MS = 1200, 3000
HEAD_SIZE, SAMPLE_SIZE = 10, 3


def checksum(pkt):
    """16-bit XOR over header words and each sample, exactly as the manual's worked example."""
    cs = 0
    cs ^= pkt[0] | (pkt[1] << 8)              # AA 55
    cs ^= pkt[4] | (pkt[5] << 8)              # FSA
    cs ^= pkt[2] | (pkt[3] << 8)              # CT, LSN
    cs ^= pkt[6] | (pkt[7] << 8)              # LSA
    n = pkt[3]
    for k in range(n):
        o = HEAD_SIZE + k * SAMPLE_SIZE
        cs ^= pkt[o]                           # intensity, high byte zero
        cs ^= pkt[o + 1] | (pkt[o + 2] << 8)   # distance word
    return cs & 0xFFFF


u = UART(1, baudrate=BAUD, bits=8, parity=None, stop=1, tx=Pin(TX), rx=Pin(RX), rxbuf=2048)
total = good = bad = short = 0
first = b""
buf = b""
try:
    while u.any():
        u.read(u.any())
    u.write(b"\xa5\x60")
    print("A5 60 sent. Waiting %d ms for the motor to reach speed." % SPINUP_MS)
    t_end = time.ticks_add(time.ticks_ms(), SPINUP_MS)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        n = u.any()
        if n:
            u.read(n)                          # drained and thrown away: spin-up is not a measurement
    print("counting for %d ms\n" % RUN_MS)
    t_end = time.ticks_add(time.ticks_ms(), RUN_MS)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        n = u.any()
        if n:
            c = u.read(n)
            if c:
                total += len(c)
                if len(first) < 32:
                    first += c[:32 - len(first)]
                buf += c
                while True:
                    j = buf.find(b"\xaa\x55")
                    if j < 0:
                        buf = buf[-1:]
                        break
                    if len(buf) - j < HEAD_SIZE:
                        buf = buf[j:]
                        break
                    lsn = buf[j + 3]
                    need = HEAD_SIZE + lsn * SAMPLE_SIZE
                    if len(buf) - j < need:
                        buf = buf[j:]
                        break
                    pkt = buf[j:j + need]
                    buf = buf[j + need:]
                    if lsn == 0:
                        short += 1
                    elif checksum(pkt) == (pkt[8] | (pkt[9] << 8)):
                        good += 1
                    else:
                        bad += 1
    u.write(b"\xa5\x65")
finally:
    u.deinit()

rate = total * 1000.0 / RUN_MS
print("%d bytes in %d ms  (%.0f B/s)" % (total, RUN_MS, rate))
print("packets: %d good checksum, %d bad, %d zero-LSN (scan boundary)" % (good, bad, short))
print("first bytes: %s" % " ".join("%02X" % x for x in first))
print("\n================ VERDICT ================")
if good > 50 and rate > 15000:
    print("THE LIDAR IS SCANNING CLEANLY on GP21. %d valid packets, %.0f B/s." % (good, rate))
    print("Tell me and I will move the right TF-Luna to a PIO software UART so UART1 stays with the")
    print("LiDAR, then write the USB framing that carries scan data to the PC.")
elif good > 0:
    print("VALID PACKETS, BUT THIN: %d good, %.0f B/s against ~22000 B/s expected." % (good, rate))
    print("The protocol and both wires are right. A low rate now means current: the supply sags when")
    print("the motor loads up, so the scan stalls and restarts.")
else:
    print("Bytes but no valid packet: %d good, %d bad checksum." % (good, bad))
    print("Paste the first bytes above and I will read them.")
print("=========================================")
