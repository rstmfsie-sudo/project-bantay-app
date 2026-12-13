"""One script that answers the whole LiDAR question. Run it, paste the output.

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed.

This replaces lidar_link_check.py, lidar_line_probe.py, lidar_pio_check.py and lidar_wake_sweep.py:
they were written one question at a time while chasing the fault, and this folds all of them into a
single pass so nothing has to be re-run by hand.

    STAGE 1  Are the lines powered? Reads GP20 and GP21 as inputs, against a pull-down and a pull-up,
             then counts edges. A powered UART transmitter idles HIGH and beats the internal
             pull-down, so this separates "no power" from "powered but silent" with no meter.

    STAGE 2  Will anything wake it? Sends A5 60 at four baud rates on each pin in turn and watches
             BOTH lines for edges. Edge counting needs no baud rate, so a wrong-rate theory cannot
             hide here. Uses the hardware UART where the pin order is legal (TX=GP20, RX=GP21) and a
             PIO software UART otherwise, because UART1's TX can only be GP4/GP8/GP20 and its RX only
             GP5/GP9/GP21.

    STAGE 3  If anything stirred, decode it at that rate on that pin and count YDLIDAR frames whose
             checksum passes.

WHAT IT CANNOT TEST, and this matters: whether the HW-131's negative rail is bonded to the Pico's
GND. The LiDAR's black on Pico pin 38 is only half a circuit. Without a shared reference the UART has
no common ground and no data can pass however well everything else is wired - which fits every
symptom so far. That is one jumper wire, and no script can see it.

    shortcut: polled PIO RX with a 4-deep FIFO drops bytes at 230400 when MicroPython is busy, so
    stage 3 byte counts are a FLOOR and some bad checksums are normal; the real firmware needs
    rp2.DMA into a ring buffer. One valid frame is the result that matters here.
"""
import time
import rp2
from machine import Pin, UART

PINS = (20, 21)
BAUDS = (230400, 115200, 128000, 256000)
SYNC, CMD_SCAN, CMD_STOP = 0xA5, 0x60, 0x65
HEADER = b"\xaa\x55"
HEAD_SIZE = 10
SAMPLE_SIZE = 3            # intensity, dist_lo, dist_hi - from backend/ydlidar.py
WATCH_MS = 400
DECODE_S = 3

# UART1's only legal mapping on this header. Anything else needs PIO.
HW_TX, HW_RX = 20, 21


@rp2.asm_pio(sideset_init=rp2.PIO.OUT_HIGH, out_init=rp2.PIO.OUT_HIGH, out_shiftdir=rp2.PIO.SHIFT_RIGHT)
def uart_tx():
    pull()
    set(x, 7).side(0)[7]
    label("bitloop")
    out(pins, 1)[6]
    jmp(x_dec, "bitloop")
    nop().side(1)[6]


@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_RIGHT)
def uart_rx():
    wait(0, pin, 0)
    set(x, 7)[10]
    label("bitloop")
    in_(pins, 1)
    jmp(x_dec, "bitloop")[6]
    push()


def checksum_ok(frame):
    """Manual 3.1.6, transcribed from checksum() in backend/ydlidar.py and cross-checked on 300 frames."""
    if len(frame) < HEAD_SIZE or (len(frame) - HEAD_SIZE) % SAMPLE_SIZE:
        return False
    cs = ((frame[0] | (frame[1] << 8)) ^ (frame[2] | (frame[3] << 8))
          ^ (frame[4] | (frame[5] << 8)) ^ (frame[6] | (frame[7] << 8)))
    for i in range(frame[3]):
        o = HEAD_SIZE + i * SAMPLE_SIZE
        cs ^= frame[o]
        cs ^= frame[o + 1] | (frame[o + 2] << 8)
    return cs == (frame[8] | (frame[9] << 8))


def count_frames(buf):
    good = bad = 0
    i = 0
    while True:
        j = buf.find(HEADER, i)
        if j < 0 or j + HEAD_SIZE > len(buf):
            break
        end = j + HEAD_SIZE + buf[j + 3] * SAMPLE_SIZE
        if end > len(buf):
            break
        if checksum_ok(buf[j:end]):
            good += 1
        else:
            bad += 1
        i = j + 2
    return good, bad


def edges(ms):
    """Count level changes on both lines. Baud-agnostic: it asks only whether anything moved."""
    ins = {p: Pin(p, Pin.IN) for p in PINS}
    last = {p: ins[p].value() for p in PINS}
    n = {p: 0 for p in PINS}
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < ms:
        for p in PINS:
            v = ins[p].value()
            if v != last[p]:
                n[p] += 1
                last[p] = v
    return n


# ------------------------------------------------------------------ stage 1
print("=== STAGE 1: are the lines powered? ===")
state = {}
for p in PINS:
    d = Pin(p, Pin.IN, Pin.PULL_DOWN)
    time.sleep_ms(20)
    hi = d.value()
    u = Pin(p, Pin.IN, Pin.PULL_UP)
    time.sleep_ms(20)
    lo = 1 - u.value()
    state[p] = (hi, lo)
    what = "DRIVEN HIGH (powered transmitter idles here)" if hi else (
        "DRIVEN LOW / grounded" if lo else "FLOATING - nothing driving it")
    print("  GP%-2d  pull-down reads %d, pull-up reads %d  ->  %s" % (p, hi, 1 - lo, what))
idle = edges(WATCH_MS)
print("  idle edges in %d ms: GP20 %d, GP21 %d" % (WATCH_MS, idle[20], idle[21]))
powered = any(state[p][0] for p in PINS)

# ------------------------------------------------------------------ stage 2
print("\n=== STAGE 2: will anything wake it? ===")
best = (0, None)
for baud in BAUDS:
    for tx_pin in PINS:
        hw = (tx_pin == HW_TX)
        try:
            if hw:
                u = UART(1, baudrate=baud, bits=8, parity=None, stop=1,
                         tx=Pin(HW_TX), rx=Pin(HW_RX), rxbuf=256)
                u.write(bytes((SYNC, CMD_STOP)))
                time.sleep_ms(120)
                u.write(bytes((SYNC, CMD_SCAN)))
                time.sleep_ms(30)
                u.deinit()
            else:
                sm = rp2.StateMachine(0, uart_tx, freq=8 * baud,
                                      sideset_base=Pin(tx_pin), out_base=Pin(tx_pin))
                sm.active(1)
                for b in (SYNC, CMD_STOP):
                    sm.put(b)
                time.sleep_ms(120)
                for b in (SYNC, CMD_SCAN):
                    sm.put(b)
                time.sleep_ms(30)
                sm.active(0)
            Pin(tx_pin, Pin.IN)          # let go, so a reply is not fighting our idle-high driver
        except Exception as e:
            print("  TX GP%-2d @ %-6d  ->  skipped: %s" % (tx_pin, baud, e))
            continue
        e = edges(WATCH_MS)
        print("  TX GP%-2d @ %-6d  %s  ->  edges GP20 %-5d GP21 %-5d"
              % (tx_pin, baud, "hw  " if hw else "pio ", e[20], e[21]))
        n = max(e.values())
        if n > best[0]:
            best = (n, (tx_pin, baud, e))

# ------------------------------------------------------------------ stage 3
good = bad = total = 0
if best[0]:
    tx_pin, baud, e = best[1]
    rx_pin = 21 if e[21] >= e[20] else 20
    print("\n=== STAGE 3: decode on GP%d at %d baud ===" % (rx_pin, baud))
    buf = bytearray()
    try:
        if tx_pin == HW_TX and rx_pin == HW_RX:
            u = UART(1, baudrate=baud, bits=8, parity=None, stop=1,
                     tx=Pin(HW_TX), rx=Pin(HW_RX), rxbuf=4096)
            u.write(bytes((SYNC, CMD_SCAN)))
            t0 = time.ticks_ms()
            while time.ticks_diff(time.ticks_ms(), t0) < DECODE_S * 1000:
                n = u.any()
                if n:
                    c = u.read(n)
                    if c:
                        total += len(c)
                        if len(buf) < 8192:
                            buf.extend(c)
            u.write(bytes((SYNC, CMD_STOP)))
            u.deinit()
        else:
            tx = rp2.StateMachine(0, uart_tx, freq=8 * baud,
                                  sideset_base=Pin(tx_pin), out_base=Pin(tx_pin))
            rx = rp2.StateMachine(4, uart_rx, freq=8 * baud,
                                  in_base=Pin(rx_pin, Pin.IN, Pin.PULL_UP))
            tx.active(1)
            rx.active(1)
            for b in (SYNC, CMD_SCAN):
                tx.put(b)
            t0 = time.ticks_ms()
            while time.ticks_diff(time.ticks_ms(), t0) < DECODE_S * 1000:
                if rx.rx_fifo():
                    v = rx.get() >> 24
                    total += 1
                    if len(buf) < 8192:
                        buf.append(v)
            for b in (SYNC, CMD_STOP):
                tx.put(b)
            time.sleep_ms(30)
            tx.active(0)
            rx.active(0)
        good, bad = count_frames(buf)
        print("  %d bytes, %d good frames, %d bad checksum" % (total, good, bad))
    except Exception as ex:
        print("  decode failed: %s" % ex)

# ------------------------------------------------------------------ verdict
print("\n================ VERDICT ================")
if good:
    tx_pin, baud, _ = best[1]
    print("THE LIDAR WORKS ON THE PICO. %d valid frames at %d baud, TX GP%d." % (good, baud, tx_pin))
    print("Next: rp2.DMA into a ring buffer so bytes survive the display's SPI fills, then the framing")
    print("that carries scan data to the PC beside the $ sensor lines, then the backend reader.")
elif best[0]:
    print("SOMETHING IS ALIVE - edges appeared - but no frame decoded. Most likely dropped bytes from")
    print("the polled FIFO, or the baud is close but not exact. Run once more before concluding.")
elif powered:
    print("POWERED BUT COMPLETELY INERT. Lines sit high; not one edge at any rate on either pin.")
    print("Baud and pin order are both ruled out. Two things remain, and NEITHER is code:")
    print("")
    print("  1. THE SHARED GROUND. The HW-131's negative rail must be wired to a Pico GND, not just")
    print("     the LiDAR's black. Without a common reference the UART has no 0 V to measure against")
    print("     and nothing can pass. This fits every symptom and is one jumper wire.")
    print("  2. MOTOR START CURRENT. docs/HARDWARE.md: the T-mini Plus needs 4.8-5.2 V from a supply")
    print("     that can deliver the motor's starting surge. Logic can be alive while the motor")
    print("     never turns.")
    print("")
    print("Fastest route to a working LiDAR: put its TX/RX back on the CP2102 adapter and that into")
    print("the laptop, KEEPING the HW-131 on the 5 V. Power and data are independent - you do not")
    print("have to choose. COM6 returns and the app finds it on port auto, with no code at all.")
else:
    print("THE LINES ARE NOT EVEN POWERED. Nothing is driving GP20 or GP21.")
    print("Check the HW-131 rail jumper (3.3 V / 5 V / OFF - the LiDAR needs 5 V), that the board is")
    print("powered, and that its ground reaches the Pico.")
print("=========================================")
