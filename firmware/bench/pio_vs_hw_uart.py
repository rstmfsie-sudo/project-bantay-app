"""Is the RIGHT TF-Luna transmitting at all, or is the PIO program broken? Both, back to back.

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Change no wiring. Paste it all.

pio_tfluna_rx.py read 0 bytes from GP9 through PIO. That has exactly two causes and they need telling
apart before anything else: the sensor is silent, or the PIO receiver is wrong. So this reads the SAME
pin twice - first with machine.UART, which the shipped firmware uses and which is known to work, then
with the PIO state machine. The hardware UART is released before PIO claims the pin.

  hardware 0, PIO 0      -> the right TF-Luna is not transmitting. Nothing to do with PIO. Check its
                            power and its TX wire before going further.
  hardware works, PIO 0  -> the sensor is fine and my PIO program is wrong. My problem, not yours.
  both work              -> PIO is viable; pio_tfluna_rx.py hit something transient.

The PIO program is unchanged from pio_tfluna_rx.py so the comparison is honest.
"""
import time

import rp2
from machine import Pin, UART

RX_PIN, TX_PIN, BAUD, WINDOW_MS = 9, 8, 115200, 2500


def count_frames(get_bytes, run_ms, label):
    """Shared decoder, so the two paths are judged by identical code."""
    good = bad = raw = 0
    dist = -1
    buf = b""
    t_end = time.ticks_add(time.ticks_ms(), run_ms)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        c = get_bytes()
        if c:
            raw += len(c)
            buf += c
        while len(buf) >= 9:
            if buf[0] != 0x59 or buf[1] != 0x59:
                buf = buf[1:]
                continue
            f = buf[:9]
            buf = buf[9:]
            if (sum(f[:8]) & 0xFF) == f[8]:
                good += 1
                dist = f[2] | (f[3] << 8)
            else:
                bad += 1
        if len(buf) > 64:
            buf = buf[-9:]
    print("%-10s %5d bytes, %4d good frames (%3.0f/s), %d bad, last dist %d cm"
          % (label, raw, good, good * 1000.0 / run_ms, bad, dist))
    return good


# ---- pass 1: machine.UART, the path the shipped firmware uses
u = UART(1, baudrate=BAUD, bits=8, parity=None, stop=1,
         tx=Pin(TX_PIN), rx=Pin(RX_PIN), rxbuf=512)
try:
    time.sleep_ms(50)
    hw = count_frames(lambda: u.read(u.any()) if u.any() else b"", WINDOW_MS, "hardware")
finally:
    u.deinit()                      # released, so PIO can take GP9
time.sleep_ms(100)


# ---- pass 2: the same PIO receiver pio_tfluna_rx.py used
@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_RIGHT, fifo_join=rp2.PIO.JOIN_RX)
def uart_rx():
    label("start")
    wait(0, pin, 0)
    set(x, 7)               [10]
    label("bitloop")
    in_(pins, 1)
    jmp(x_dec, "bitloop")    [6]
    jmp(pin, "good_stop")
    irq(block, 4)
    wait(1, pin, 0)
    jmp("start")
    label("good_stop")
    push(block)


rxp = Pin(RX_PIN, Pin.IN, Pin.PULL_UP)
sm = rp2.StateMachine(0, uart_rx, freq=8 * BAUD, in_base=rxp, jmp_pin=rxp)
sm.active(1)


def pio_bytes():
    out = b""
    while sm.rx_fifo():
        out += bytes((sm.get() >> 24,))
    return out


try:
    pio = count_frames(pio_bytes, WINDOW_MS, "PIO")
finally:
    sm.active(0)

print("\n================ VERDICT ================")
if hw == 0 and pio == 0:
    print("THE RIGHT TF-LUNA IS SILENT. Both paths read nothing, so this is not a PIO problem.")
    print("Check the sensor's power and its TX wire into GP9 before anything else.")
elif hw > 0 and pio == 0:
    print("THE SENSOR IS FINE AND MY PIO PROGRAM IS WRONG: hardware %d frames, PIO 0." % hw)
    print("My problem. Paste this and I will fix the state machine.")
elif pio > 0 and hw == 0:
    print("PIO READS IT AND THE HARDWARE UART DOES NOT (%d vs 0). Unexpected; paste this." % pio)
else:
    print("BOTH WORK: hardware %d frames, PIO %d." % (hw, pio))
    print("PIO is viable. The earlier zero was transient, probably a pin left claimed by an earlier run.")
print("=========================================")
