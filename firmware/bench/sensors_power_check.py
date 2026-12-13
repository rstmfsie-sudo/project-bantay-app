"""Are all three TF-Lunas alive? Run once with the LiDAR powered, once with its red lifted off pin 40.

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. Paste BOTH runs.

WHY. pio_vs_hw_uart.py read 0 bytes from the RIGHT TF-Luna on GP9 through the hardware UART AND through
PIO, so the sensor is silent and the PIO receiver is not to blame. The LiDAR meanwhile streams perfectly
from Pico pin 40 (VBUS): 13104 B/s, zero bad checksums.

THE SUSPECT IS CURRENT. VBUS is the laptop's USB 5 V passed straight through, and everything shares it:

    LiDAR motor + logic   300-400 mA
    Pico itself            30-50 mA
    3 x TF-Luna           ~210 mA   (~70 mA each)
    -------------------------------
                          540-660 mA

A USB 2.0 port is rated 500 mA. A LiDAR that works while a sensor dies is what a sagging rail looks
like. Comparing the two runs settles it:

  silent with LiDAR powered, alive without  -> current. The LiDAR needs its own 5 V supply, not VBUS.
  silent in both runs                       -> not current. The sensor lost a wire during the rewiring.
  alive in both runs                        -> it recovered on its own; the earlier zero was transient.

Pins are from SENSORS in firmware/pico_rangefinders/main.py and have never changed:
  id 1 LEFT  UART0 GP16/GP17      id 2 RIGHT UART1 GP8/GP9      id 3 REAR I2C0 GP4/GP5 at 0x10
"""
import time
from machine import I2C, Pin, UART

WINDOW_MS = 1500


def read_uart(uid, tx, rx):
    u = UART(uid, baudrate=115200, bits=8, parity=None, stop=1,
             tx=Pin(tx), rx=Pin(rx), rxbuf=512)
    good = raw = 0
    dist = -1
    buf = b""
    try:
        time.sleep_ms(50)
        t_end = time.ticks_add(time.ticks_ms(), WINDOW_MS)
        while time.ticks_diff(t_end, time.ticks_ms()) > 0:
            n = u.any()
            if n:
                c = u.read(n)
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
            if len(buf) > 64:
                buf = buf[-9:]
    finally:
        u.deinit()
    return raw, good, dist


def read_i2c(sda, scl):
    try:
        i2c = I2C(0, sda=Pin(sda), scl=Pin(scl), freq=400000)
        found = i2c.scan()
        if 0x10 not in found:
            return 0, 0, -1
        d = i2c.readfrom_mem(0x10, 0x00, 4)
        return 4, 1, d[0] | (d[1] << 8)
    except OSError:
        return 0, 0, -1


print("sensor            bytes  frames  distance")
alive = []
for name, fn in (("1 LEFT  GP16/17", lambda: read_uart(0, 16, 17)),
                 ("2 RIGHT GP8/9", lambda: read_uart(1, 8, 9)),
                 ("3 REAR  GP4/5", lambda: read_i2c(4, 5))):
    raw, good, dist = fn()
    print("%-16s %6d  %6d  %s" % (name, raw, good, ("%d cm" % dist) if dist >= 0 else "none"))
    alive.append(good > 0)

print("\n================ VERDICT ================")
n = sum(1 for a in alive if a)
print("%d of 3 sensors answered." % n)
if n == 3:
    print("All three are alive in THIS run. Note whether the LiDAR was powered, and compare the two runs.")
elif n == 0:
    print("NONE answered. That is a shared rail, not one sensor: their 5 V feed or their common ground.")
else:
    print("Partial. Run this again with the LiDAR's red lifted off pin 40 and compare.")
print("If the dead ones come back with the LiDAR unpowered, it is current and the LiDAR needs its own")
print("5 V supply - a phone charger at 1 A or more, with its ground still tied to the Pico's.")
print("=========================================")
