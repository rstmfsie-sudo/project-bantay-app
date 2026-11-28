# Hardware: YDLIDAR T-mini Plus and Raspberry Pi Pico W

## Chosen architecture (direct USB)

```
T-mini Plus ──(its USB adapter board)──► PC USB ──► Python backend (pyserial, 230400 8N1)
Pico W: optional, not in the lidar data path
```

This was chosen with the researcher on 2026-11-26 because it is the simplest reliable path. The Pico W
cannot act as a USB host, and a UART → Pico → USB-CDC bridge adds a failure point at 230400 baud.
The original proposal's firmware (Pico W + Arduino Nano, Wi-Fi UDP telemetry) is **not modified**.

## Protocol: verified sources

| Item | Value | Source |
|---|---|---|
| Commands | `A5 60` scan, `A5 65` stop, `A5 90` info, `A5 92` health, `A5 09/0A/0B/0C` freq ±0.1/±1 Hz, `A5 0D` get freq | Manual §2.2, chart 1 |
| Response header | `A5 5A`, 30-bit length + 2-bit mode, type byte | Manual §2.3 |
| Scan packet | `AA 55` CT LSN FSA LSA CS, then LSN × 3-byte samples | Manual §3.1, chart 4 |
| Sample | byte0 intensity; distance = (S3<<6)+(S2>>2) mm; low 2 bits = flag | Manual §3.1.2–3.1.4 |
| Flags | 2 = specular interference, 3 = ambient light, recommended to filter | Manual §3.1.3 |
| Angle | (FSA>>1)/64 deg, linear interpolation, **clockwise**; no second-level correction for T-mini models | Manual §3.1.5; SDK `isTminiLidar` excludes angle correction |
| Checksum | 16-bit XOR of header words + (0x00,intensity) + distance word | Manual §3.1.6 (worked example `0xE85A` is a unit test) |
| Zero packet CT | (Freq × 10) << 1 \| 1 | Manual chart 5 |
| Motor | spins only after `A5 60`; speed is set by frequency commands (idle mode only) | Manual §4, §5 |
| Distance 0 | invalid (e.g. blocked) | Manual §5 note 3 |
| Model code / baud / range | 151 / 230400 / 0.05–12 m, 6–12 Hz, 8-bit intensity, 4.8–5.2 V | Manual §3.3; SDK `doc/Dataset.md` |

Sources: *YDLIDAR T-mini Plus Development Manual* v1.0 (EAI, 2023-12-21, from ydlidar.com) and
YDLidar-SDK `src/YDlidarDriver.cpp`, `core/common/ydlidar_protocol.h`, `doc/Dataset.md`.

**Not yet confirmed on the physical sensor** (do these at the bench):
1. Plug in the adapter. Hardware should show model 151 and health "all modules normal".
2. Put a box at a tape-measured 1.00 m and 3.00 m. The selected-object distance should agree within about 2–3 cm (manufacturer systematic error is about 20 mm).
3. Put an object at a known bearing (for example to the right of the sensor) and set `angle_offset_deg` and `mirror` so the plot matches reality.
4. Check the `packets rejected` count stays low. A climbing count means cabling or power problems.

## Audit findings on the proposal hardware (not changed, documented for the researcher)

1. **Critical (can damage the Pico):** Arduino Nano TX is 5 V. Wiring it straight to Pico GP9 (3.3 V-only) exceeds the
   pin's rating. Use a divider (for example 1 kΩ / 2 kΩ) or a level shifter.
2. **Critical (data):** `read_scanner()` in Listing 1 does not parse the YDLIDAR protocol. It has no `AA 55` sync, no checksum,
   and fixed byte offsets, so its output is not valid. If the Pico must read the scanner, port `backend/ydlidar.py`'s
   `PacketParser` logic and enlarge the UART RX buffer (`UART(..., rxbuf=4096)`). About 1.1 KB arrives per 50 ms.
3. Listing 1 never sends `A5 60`. Per manual §5 the T-mini Plus will not rotate without it.
4. Three `pulseIn` calls with 30 ms timeouts can take about 90 ms, which breaks the 50 ms sampling period.
5. SoftwareSerial at 115200 on a 16 MHz Nano is unreliable. 57600 is safer, or use the hardware UART.
6. "Metal LED indicators" are commonly 12 V lamps. If so, drive them through a transistor or MOSFET, not straight from a GPIO pin.
7. The range-finder model is not named, so its "10 µs per cm PWM" output is unverified.
8. The Wi-Fi SSID and password are hard-coded, and the UDP target 192.168.4.2 is inconsistent with station mode.

## Power

T-mini Plus: 4.8–5.2 V. Use a USB port or powered hub that can supply the motor start current. If scans stop with
"No complete scan for 5 s", check power first.

## Three TF-Luna sensors on the Pico W (vehicle monitoring)

### Wiring: pins confirmed on the real Pico (2026-11-27), sides corrected (2026-11-28)
The researcher reported Left GP17, Right GP9, Rear GP4/GP5. On those numbers alone, GP5 and GP9 looked like a
UART1 conflict (both are UART1 RX pins). Before uploading anything, the program already on the Pico was read
back (saved in `firmware/pico_backup/main_before_v2_2026-11-27.py`). It shows the real configuration.

On 2026-11-28 the **side labels were found to be the wrong way round** and were corrected. The researcher ran a
cover test: covering the sensor physically on the **right** made the **GP17** reading drop, and covering the
**left** one made **GP9** drop. Until then both the firmware and the app called UART0 the left sensor. The pin
numbers never changed; only which side each one is mounted on.

| Sensor | Side | Interface | Pins | Physical pins |
|---|---|---|---|---|
| 1 | **Right** | UART mode, **UART0** | GP16 TX → TF-Luna RX, TF-Luna TX → GP17 RX | 21, 22 |
| 2 | **Left** | UART mode, **UART1** | GP8 TX → TF-Luna RX, TF-Luna TX → GP9 RX | 11, 12 |
| 3 | Rear | **I2C mode**, **I2C0**, address 0x10 | GP4 SDA, GP5 SCL (TF-Luna pin 5 grounded) | 6, 7 |

Sensor ground: physical pin 23. TF-Luna supply through the existing HW-131 arrangement, reported working.
Every sensor has its own peripheral, so there is **no pin or address conflict and no rewiring is needed**.

The id↔side mapping appears in exactly two places and a test (`tests/test_vehicle_tfluna.py`) asserts they are
equal, because `parse_line` rejects every reading whose id and position disagree:
`firmware/pico_rangefinders/main.py` `SENSORS` and `backend/rangefinders.py` `SENSORS`.

**Re-check it after mounting:** Hardware → *Which sensor is on which side?* runs an 8-second cover test and
reports which sensor's own reading changed. That proves which beam was covered; whether the label is right
still depends on covering the side you believe you covered.

**Live test with the old program (2026-11-27), 6 s** (sides as labelled *then*, i.e. before the correction):
- Sensor 1 (UART0, now called Right): 25/25 readings, 34 to 38 cm, amplitude about 430.
- Sensor 2 (UART1, now called Left): 25/25 readings, 3.94 to 3.98 m, amplitude about 980.
- Sensor 3 (I2C, Rear): 25/25 readings, 32 to 41 cm.

The firmware also uses LEDs on GP18 (left) / GP19 (right) / GP20 (status) and a buzzer on GP15.

### TF-Luna facts
- **Verified on the Benewake product page:** interfaces UART / I/O / I2C, range 0.2 to 8 m,
  accuracy ±6 cm (0.2 to 3 m), 35 x 21.25 x 13.5 mm.
- **From the Benewake user manual, not re-checked here because the PDF is behind a download form:**
  - 115200 8N1;
  - 9-byte frame `59 59 DistL DistH AmpL AmpH TempL TempH Checksum` (low byte of the sum of bytes 0..7), distance in cm;
  - Amp < 100 or 0xFFFF means unreliable;
  - pin 5 tied to GND selects I2C.
- The firmware is defensive about these unverified details. It validates every checksum, and it reports
  `BADFRAMES` if bytes arrive but no frame validates (wrong baud rate or format).

### Pico to app protocol (firmware v2)
- **Data lines:** `$TFL,<seq>,<ms>,<id>,<pos>,<dist_cm>,<amp>,<status>*HH`, about 20 Hz per sensor.
  - Status is OK, WEAK, STALE, NODATA or BADFRAMES.
  - The id must match its position (1 = L, 2 = R, 3 = B). The app rejects anything else.
- **Other lines:** `$DIAG,...` once per second, and `$BOOT,...` at start and every 10 s.
- **Checksum:** NMEA-style XOR of the characters between `$` and `*`.
- **Lamp intent:** `$IND,<left_colour>,<left_on>,<right_colour>,<right_on>,<enabled>*HH` once a second.
- **App to Pico: one command only.** The Pico computes its own LED, buzzer and indicator levels from its own
  distances, so it keeps warning without the PC. The single exception is `$TEST,<channel>,<0|1>*HH`, used to
  light one indicator output for its physical test (firmware 2.2 and later, which drains its USB input every
  cycle for exactly this reason; before 2.2 the link was read-only and unread input would have filled the
  Pico's receive buffer and blocked Ctrl-C from reaching the REPL). An earlier draft of this document
  described an `!A,<left>,<right>,<overall>` command; no such command has ever existed.

### One shared USB connection
All three TF-Luna sensors reach the app through the Pico's **single** USB serial link. They have no USB
connections of their own, so disconnecting the Pico (Hardware → Disconnect) takes all three offline at once.
The app shows them as three sensors on one shared link, with each sensor's own freshness and frame counters.


## Two 22 mm metal indicator lamps — SOLDERED / TEST PENDING

Two three-colour 22 mm metal indicator lamps, rated 3–6 V, soldered to the Pico on 2026-11-28 by the
researcher.

**PHYSICAL TEST, 2026-11-28: all six channels lit.** The researcher drove each pin directly from Thonny
(`Pin(0|1|2|3|6|7, Pin.OUT).value(1)`), one colour at a time and then both lamps together, and every channel
lit. All six are therefore recorded as TESTED and the outputs are enabled in the app and in firmware v2.2.

**The lamp current was NOT measured.** "It lit" and "the pin is inside its rated load" are different facts and
only the first is known. The app keeps reporting the electrical check as PENDING for that reason. The RP2040
datasheet recommends at most about 12 mA per GPIO pin; a 22 mm lamp whose internal resistor is sized for 5–6 V
draws less than its rating at 3.3 V, but how much less is unknown here. Measuring it is still worth doing: a
pin driven above its recommendation can work for a while and then degrade.

| Lamp | Colour | GPIO | Physical pin | Status |
|---|---|---|---|---|
| Left | RED | GP0 | 1 | TESTED (lit 2026-11-28, current not measured) |
| Left | YELLOW | GP1 | 2 | TESTED (lit 2026-11-28, current not measured) |
| Left | GREEN | GP2 | 4 | TESTED (lit 2026-11-28, current not measured) |
| Left | GROUND | GND | 3 | SOLDERED |
| Right | RED | GP3 | 5 | TESTED (lit 2026-11-28, current not measured) |
| Right | YELLOW | GP6 | 9 | TESTED (lit 2026-11-28, current not measured) |
| Right | GREEN | GP7 | 10 | TESTED (lit 2026-11-28, current not measured) |
| Right | GROUND | GND | 8 | CONNECTED (a lamp lit through it, so the return path works) |

None of these pins collides with a sensor interface (UART0 GP16/17, UART1 GP8/9, I2C0 GP4/5), with the
existing LEDs and buzzer (GP18–GP20, GP15) or with the provisional TFT map (GP10–GP15).

### Still worth measuring: the current
The RP2040 datasheet recommends **no more than about 12 mA per GPIO pin**. A 22 mm indicator rated 3–6 V has
its own internal resistor sized for roughly 5 V, so at the Pico's 3.3 V it draws less than its rating and
glows dimmer — possibly under 12 mA, possibly not. **This has not been measured.** Put a multimeter in series
with one lamp across 3.3 V and read the current:

- about 10 mA or less: a direct GPIO connection is acceptable;
- above about 12 mA: drive it through a small NPN transistor or a logic-level MOSFET instead;
- no internal resistor at all: never connect it directly — that destroys the lamp and possibly the pin.

`ind_outputs_enabled` and `OUTPUTS_ENABLED` are now both True, so this is a check on work already done
rather than a gate before it. Tick *I measured the lamp current* in Hardware once you have the number.

### What the lamps show
| Lamp state | Meaning |
|---|---|
| GREEN steady | that side is clear **and** its data is valid and fresh |
| YELLOW blinking | WARNING on that side |
| RED steady | DANGER on that side |
| RED rapid blink | CRITICAL on that side |
| OFF | no valid fresh data for that side — never GREEN, because "safe" would be a claim the data does not support |

The rear sensor has no lamp of its own, so a rear warning is shown on both lamps in a configurable pattern
(`ind_rear_mode`: alternate / both / off). A rear **CRITICAL is always shown on both lamps** whatever that
setting is, and no lower-priority event can overwrite it. At most one colour per lamp is ever driven, so the
lamps cannot contradict themselves. Blinking is a pure function of the clock, so it never delays acquisition.
Startup and shutdown both leave every channel low.

The **Pico computes the lamp states from its own TF-Luna readings**, so the lamps keep warning with the laptop
unplugged. The app shows the same intent (`alert.indicators`) and `tests/test_indicators.py` asserts that the
app and the firmware agree on every combination of levels. The firmware publishes its intent once a second as
`$IND,<left_colour>,<left_on>,<right_colour>,<right_on>,<enabled>*HH`.

### One command from the app (firmware 2.2 and later)
`$TEST,<channel>,<0|1>*HH` drives **one** channel for the physical test of that output, where channel is
`left_red`, `left_yellow`, `left_green`, `right_red`, `right_yellow`, `right_green` or `all`. It is refused
while the outputs are disabled, it expires after 5 s so a lamp is never left on, and it never touches a
sensor. This is the only thing the app ever writes to the Pico, and firmware 2.2 drains its USB input every
cycle for it — earlier firmware never read input, so the app refuses to write to anything below 2.2.

### Where lamp changes are logged
Lamp state is a pure function of the per-side alert levels, and every change of the overall level is already
written to the `alerts` table with each side's own level in its `sides` column (Hardware -> Alert history,
with CSV export). So the lamp state at any logged moment can be reconstructed exactly, and no separate lamp
log is kept: a second copy of the same facts could disagree with the first.

Recording a result is a separate, manual step: Hardware → *It lit* / *Fault* per channel. **Nothing else can
set a channel to TESTED**, and the app reports the indicators as verified only when all six have been.

## TFT SPI display, 240 × 320 — PLANNED / NOT FUNCTIONAL

**Implementation: PENDING HARDWARE VERIFICATION.** This module has never been detected, initialized or tested.
Its display controller has not been identified, no driver exists anywhere in the project, and nothing in the
app or the firmware depends on it. It appears in the Hardware tab only as a planned inventory item.

Provisional signal mapping from the project notes (documentation of intent, **not** evidence of a connection):

| Signal | Pin |
|---|---|
| SCK / SPI clock | GP10 (physical pin 14) |
| MOSI / display data | GP11 (physical pin 15) |
| RST | GP12 (physical pin 16) |
| DC | GP13 (physical pin 17) |
| CS | GP14 (physical pin 19) |
| LED / backlight | GP15 (physical pin 20) |

**Conflict to resolve before any TFT work:** firmware v2 already drives the buzzer on **GP15** (quiet PWM). The
backlight pin and the buzzer cannot both own GP15. One of them must move, and that decision belongs to the
researcher at the bench. No working sensor assignment was changed to accommodate this display.

Before a driver is written, the controller must be identified (ILI9341, ST7789 and others share this pin-out
but need different initialization sequences), and power and ground wiring must be checked by the researcher.
This document gives no power or ground wiring instructions.

### Still to do on the real hardware
1. Firmware v2 was uploaded to the Pico on 2026-11-27. The USB devices were then unplugged before its output
   could be read. Plug back in: the Hardware page should show all three sensors `OK`.
2. Check that every sensor reports `OK` with a sensible distance. Hold a card at a tape-measured distance.
3. Measure the real mounting positions and directions. Enter them in the **Calibration → Sensor geometry** tab,
   then tick "I measured these on the real vehicle".
4. Calibrate each TF-Luna against at least two tape-measured distances in **Calibration → TF-Luna distance**,
   then apply the piecewise correction and collect one more run to validate it. A sensor only reaches the
   "Calibrated" status after that validating run; entering a correction alone is not enough.
5. Align the YDLIDAR with **Calibration → YDLIDAR alignment**: place a single target straight ahead and adjust
   the rotation offset until the reported bearing matches the vehicle's nose.

### Alert level naming (changed in 1.1)
The four proximity levels are **SAFE / WARNING / DANGER / CRITICAL** (0 to 3). Earlier versions called them
SAFE / CAUTION / WARNING / DANGER. The numeric levels and all distances are unchanged; only the names moved, and
the old settings `prox_caution_m`, `prox_warning_m` and `prox_danger_m` are carried over automatically to
`alert_warning_m`, `alert_danger_m` and `alert_critical_m`, keeping any value you had measured. Rows already in
the detections table keep whatever vocabulary they were written with.
