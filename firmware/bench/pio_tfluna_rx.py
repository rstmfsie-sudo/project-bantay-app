"""Can a PIO software UART read the RIGHT TF-Luna on GP9, so UART1 is free for the LiDAR?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Change no wiring. Paste it all.

WHY THIS IS NEEDED. GP20/GP21 are UART1's only legal mapping, and the LiDAR is proven working there:
39311 bytes, 329 packets, zero bad checksums, 13104 B/s, with red on Pico pin 40 (VBUS). But UART1 is
also the RIGHT TF-Luna's port (GP8/GP9). Only one of them can have it, so the TF-Luna must move to a
software UART built from PIO. This script is the whole question, on its own, before 1323 lines of
working firmware get touched.

THE RISK BEING MEASURED. machine.UART gives the right sensor a 512-byte receive buffer. A PIO state
machine has a 4-byte FIFO, or 8 with fifo_join=JOIN_RX. At 115200 baud a byte lands every 87 us, so an
8-byte FIFO overflows after about 700 us of not being read. The main loop also drives an ILI9341 at
40 MHz, and a fill can take far longer than that. So some loss is expected; the question is how much.

WHAT COUNTS AS GOOD ENOUGH. The TF-Luna sends a 9-byte frame at 100 Hz. The firmware takes a median of
the last few VALID frames per sensor and the parser resyncs on 59 59, so dropped frames degrade the
reading rather than breaking it. Roughly 50 good frames per second still gives the median ring fresh
data five times faster than the display refreshes. Below about 20/s the sensor is too stale to trust.

The PIO program is the standard 8N1 receiver from the MicroPython rp2 examples: wait for the start bit,
sample 8 bits at 8 cycles each, then check the stop bit. freq = 8 * baud, so 921600 for 115200 baud.
in_shiftdir SHIFT_RIGHT puts the byte in the top 8 bits of the ISR, hence `>> 24` when reading.
"""
import time

import rp2
from machine import Pin

RX_PIN = 9
BAUD = 115200
RUN_MS = 10000
SM_ID = 0


@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_RIGHT, fifo_join=rp2.PIO.JOIN_RX)
def uart_rx():
    label("start")
    wait(0, pin, 0)               # stall until the start bit pulls the line low
    set(x, 7)               [10]  # 8 data bits; delay to the middle of bit 0
    label("bitloop")
    in_(pins, 1)
    jmp(x_dec, "bitloop")    [6]  # 8 cycles per bit
    jmp(pin, "good_stop")         # stop bit must be high
    irq(block, 4)                 # framing error: flag it and resynchronise
    wait(1, pin, 0)
    jmp("start")
    label("good_stop")
    push(block)


pin = Pin(RX_PIN, Pin.IN, Pin.PULL_UP)
sm = rp2.StateMachine(SM_ID, uart_rx, freq=8 * BAUD, in_base=pin, jmp_pin=pin)
sm.active(1)

good = bad = raw = 0
dist = amp = -1
buf = b""
try:
    print("reading GP%d through PIO for %d ms\n" % (RX_PIN, RUN_MS))
    t_end = time.ticks_add(time.ticks_ms(), RUN_MS)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        while sm.rx_fifo():
            buf += bytes((sm.get() >> 24,))
            raw += 1
        while len(buf) >= 9:
            if buf[0] != 0x59 or buf[1] != 0x59:
                buf = buf[1:]
                continue
            f = buf[:9]
            buf = buf[9:]
            if (sum(f[:8]) & 0xFF) == f[8]:
                good += 1
                dist = f[2] | (f[3] << 8)
                amp = f[4] | (f[5] << 8)
            else:
                bad += 1
        if len(buf) > 64:
            buf = buf[-9:]
finally:
    sm.active(0)

per_s = good * 1000.0 / RUN_MS
print("%d bytes through PIO, %d good frames (%.0f/s), %d bad checksum" % (raw, good, per_s, bad))
print("last reading: dist %d cm, amp %d" % (dist, amp))
print("\n================ VERDICT ================")
if good == 0:
    print("NOTHING DECODED. Either the PIO program is wrong on this build, or GP9 has no transmitter.")
    print("GP9 is the RIGHT TF-Luna's receive pin and the app has seen it work, so suspect the PIO.")
elif per_s >= 50:
    print("PIO READS THE SENSOR WELL: %.0f good frames/s of the 100/s the TF-Luna sends." % per_s)
    print("That is enough. I will move the right sensor to PIO and give UART1 to the LiDAR.")
elif per_s >= 20:
    print("PIO WORKS BUT LOSES A LOT: %.0f good frames/s of 100/s, with no display running yet." % per_s)
    print("Adding the ILI9341 on top will push it lower. It needs rp2.DMA into a ring buffer, which I")
    print("will write, but tell me this number first.")
else:
    print("TOO LOSSY: only %.0f good frames/s. Polling alone cannot keep an 8-byte FIFO fed." % per_s)
    print("This needs rp2.DMA. Tell me and I will write it.")
print("=========================================")
