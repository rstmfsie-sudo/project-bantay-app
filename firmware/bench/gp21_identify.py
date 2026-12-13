"""GP21 carries a TF-Luna, not the YDLIDAR. Which TF-Luna is it?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed.

WHY THIS SCRIPT EXISTS. lidar_baud_scan.py swept four rates on GP21. At 115200 the bytes repeated
with period 9:

    59 59 00 00 23 00 18 0E FB

That is a TF-Luna frame, not a YDLIDAR one: 0x59 0x59 header, dist_L dist_H, amp_L amp_H, temp_L
temp_H, checksum. The checksum verifies (0x59+0x59+0x00+0x00+0x23+0x00+0x18+0x0E = 0xFB), so this is
not a coincidence of random bytes. The other three rates returned the same stream sampled at the
wrong clock, which is why they looked random and why the byte count hardly changed between them.

The YDLIDAR's header is AA 55 and it runs at 230400 with ~22000 bytes/s while scanning. Nothing on
GP21 looks like that. So the wire called green is a TF-Luna's TX, and the LiDAR's data line is not on
GP21 at all - which fits the motor never turning.

WHAT TO DO WITH THIS SCRIPT. It reads GP21 at 115200 and prints the decoded distance twice a second.
Wave a hand in front of each of the three TF-Lunas in turn (left GP16/17, right GP8/9, rear I2C
GP4/5) and watch which one moves the number. That names the sensor whose TX has landed on GP21.

Distance 0 with a low amplitude means no usable return: blocked, aimed at open air, or closer than
the sensor's minimum. It does NOT mean the sensor is broken.
"""
import time
from machine import Pin, UART

RX = 21
BAUD = 115200
RUN_S = 20
FRAME = 9

u = UART(1, baudrate=BAUD, bits=8, parity=None, stop=1,
         tx=Pin(20), rx=Pin(RX), rxbuf=512)
buf = bytearray()
good = bad = 0
last = 0

print("reading GP%d at %d for %d s. Wave a hand in front of each TF-Luna.\n" % (RX, BAUD, RUN_S))
t_end = time.ticks_add(time.ticks_ms(), RUN_S * 1000)
try:
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        n = u.any()
        if n:
            buf.extend(u.read(n))
        while len(buf) >= FRAME:
            if buf[0] != 0x59 or buf[1] != 0x59:
                buf = buf[1:]   # MicroPython bytearray has no del; slicing works
                continue
            f = bytes(buf[:FRAME])
            buf = buf[FRAME:]
            if (sum(f[:8]) & 0xFF) != f[8]:
                bad += 1
                continue
            good += 1
            dist = f[2] | (f[3] << 8)
            amp = f[4] | (f[5] << 8)
            temp = (f[6] | (f[7] << 8)) / 8.0 - 256.0
            now = time.ticks_ms()
            if time.ticks_diff(now, last) >= 500:
                last = now
                print("  dist %4d cm   amp %5d   temp %5.1f C" % (dist, amp, temp))
finally:
    u.deinit()

print("\n%d good frames, %d bad checksum" % (good, bad))
print("\n================ WHAT IT MEANS ================")
if good == 0:
    print("No valid TF-Luna frames. The link went away since the baud scan: check the GP21 wire.")
else:
    print("GP21 is a TF-Luna. Tell me which sensor moved the number when you waved at it.")
    print("The YDLIDAR is NOT on GP21, so its green wire is on the wrong pin or not connected.")
    print("Nothing here can start the motor. The wiring has to change first.")
print("===============================================")
