"""Step 1 of putting the YDLIDAR on the Pico: does the link on GP20/GP21 work at all?

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed.

WIRING THIS ASSUMES (researcher, 2026-12-12):
    yellow = LiDAR RX  -> Pico GP20 (UART1 TX)      green = LiDAR TX -> Pico GP21 (UART1 RX)
    red    = 5 V from the HW-131 module             black  = Pico GND pin 38 (common ground)

WHY THIS SCRIPT EXISTS. The plan is a PIO software UART so all three TF-Lunas keep their hardware
UARTs. Writing PIO code first would be guessing: it is only worth it once we know the LiDAR actually
answers on these pins and how fast it really streams. So this script uses the REAL hardware UART1,
which is safe here only because main.py is not running and the TF-Lunas are therefore not using it.

NEVER DO THIS INSIDE main.py. UART1 belongs to the RIGHT TF-Luna at GP8/9. This script is a bench tool.

What it measures, and all of it feeds the PIO design:
  - that the LiDAR powers up, answers and streams;
  - the real sustained byte rate, which decides whether a PIO RX FIFO needs DMA behind it;
  - whether frames pass the YDLIDAR checksum, so we know the bytes are clean and not just noise.

Protocol constants are the ones backend/ydlidar.py already uses: SYNC 0xA5, CMD_SCAN 0x60,
CMD_STOP 0x65, header b"\\xaa\\x55", 10-byte head PH(2) CT(1) LSN(1) FSA(2) LSA(2) CS(2), then LSN samples of 3 bytes each.
"""
import time
from machine import Pin, UART

LIDAR_TX_PIN = 20          # Pico TX -> LiDAR RX (yellow)
LIDAR_RX_PIN = 21          # Pico RX <- LiDAR TX (green)
BAUD = 230400              # T-mini Plus, 8N1
SYNC, CMD_SCAN, CMD_STOP = 0xA5, 0x60, 0x65
HEADER = b"\xaa\x55"
HEAD_SIZE = 10
SAMPLE_SIZE = 3            # intensity, dist_lo, dist_hi - per sample, from backend/ydlidar.py
SECONDS = 5


def checksum_ok(frame):
    """Manual 3.1.6, transcribed from checksum() in backend/ydlidar.py so the two cannot disagree.

    16-bit XOR of: PH, CT|LSN, FSA, LSA (bytes 0..7; the CS word at 8..9 is excluded), then for each
    sample its intensity byte alone, then its distance word. A sample is THREE bytes, not two.
    """
    if len(frame) < HEAD_SIZE or (len(frame) - HEAD_SIZE) % SAMPLE_SIZE:
        return False
    cs = ((frame[0] | (frame[1] << 8)) ^ (frame[2] | (frame[3] << 8))
          ^ (frame[4] | (frame[5] << 8)) ^ (frame[6] | (frame[7] << 8)))
    for i in range(frame[3]):
        o = HEAD_SIZE + i * SAMPLE_SIZE
        cs ^= frame[o]
        cs ^= frame[o + 1] | (frame[o + 2] << 8)
    return cs == (frame[8] | (frame[9] << 8))


uart = UART(1, baudrate=BAUD, bits=8, parity=None, stop=1,
            tx=Pin(LIDAR_TX_PIN), rx=Pin(LIDAR_RX_PIN), rxbuf=4096)

print("UART1 open on GP%d/GP%d at %d baud" % (LIDAR_TX_PIN, LIDAR_RX_PIN, BAUD))
print("sending A5 65 (stop), then A5 60 (scan) - the T-mini Plus will not rotate without 0x60\n")
uart.write(bytes((SYNC, CMD_STOP)))
time.sleep_ms(200)
while uart.any():
    uart.read(uart.any())
uart.write(bytes((SYNC, CMD_SCAN)))

buf = bytearray()
total = 0
t0 = time.ticks_ms()
while time.ticks_diff(time.ticks_ms(), t0) < SECONDS * 1000:
    n = uart.any()
    if n:
        chunk = uart.read(n)
        if chunk:
            total += len(chunk)
            if len(buf) < 8192:
                buf.extend(chunk)
    else:
        time.sleep_ms(2)

elapsed = time.ticks_diff(time.ticks_ms(), t0) / 1000.0
uart.write(bytes((SYNC, CMD_STOP)))

print("read %d bytes in %.1f s = %.0f bytes/s (%.0f%% of the %d baud line)"
      % (total, elapsed, total / elapsed, 100.0 * (total / elapsed) / (BAUD / 10.0), BAUD))

# ---------------------------------------------------------------- frame check
good = bad = 0
i = 0
while True:
    j = buf.find(HEADER, i)
    if j < 0 or j + HEAD_SIZE > len(buf):
        break
    lsn = buf[j + 3]
    end = j + HEAD_SIZE + lsn * SAMPLE_SIZE
    if end > len(buf):
        break
    if checksum_ok(buf[j:end]):
        good += 1
    else:
        bad += 1
    i = j + 2

print("frames: %d good, %d bad checksum" % (good, bad))

print("\n================ VERDICT ================")
if total == 0:
    print("NOTHING ARRIVED. Either the LiDAR has no 5 V from the HW-131, the grounds are not common,")
    print("or green (LiDAR TX) is not on GP21. Check that the motor is actually spinning: if it is not")
    print("turning at all, it is power, not data.")
elif good == 0:
    print("Bytes arrive but no valid frame. Suspect the baud rate, or yellow and green swapped.")
    print("Try swapping GP20 and GP21 and run again.")
else:
    print("THE LINK WORKS. %d valid frames." % good)
    print("Carry these two numbers into the PIO design:")
    print("  sustained rate %.0f bytes/s" % (total / elapsed))
    print("  a PIO RX state machine must be drained faster than that, and the display's full-screen")
    print("  SPI fills block the main loop for tens of ms, so the PIO FIFO alone (4-8 words) will NOT")
    print("  be enough: it needs rp2.DMA into a ring buffer. That is the next piece to write.")
print("=========================================")
