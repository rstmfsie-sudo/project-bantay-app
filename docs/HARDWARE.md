# Hardware: YDLIDAR T-mini Plus and Raspberry Pi Pico W

## Chosen architecture (direct USB)

```
T-mini Plus ──(its USB adapter board)──► PC USB ──► Python backend (pyserial, 230400 8N1)
Pico W: optional, not in the lidar data path
```

This was chosen with the researcher on 2026-11-26 because it is the simplest reliable path. The Pico W
cannot act as a USB host, and a UART → Pico → USB-CDC bridge adds a failure point at 230400 baud.
The original proposal's firmware (Pico W + Arduino Nano, Wi-Fi UDP telemetry) is **not modified**.

### The Pico detour, and why it was abandoned (2026-12-12 to 2026-12-13)

The LiDAR's data pair was moved onto the Pico at GP20 (yellow, the LiDAR's RX) and GP21 (green, its TX),
with 5 V taken from an HW-131 supply and black bonded to Pico GND pin 38. It never produced a scan, and
the motor never turned. Three findings closed it:

1. **GP20/GP21 are UART1's alternate mapping**, the same peripheral as the RIGHT TF-Luna on GP8/GP9.
   Only one of the two can hold it, so the LiDAR could only ever have worked by killing a rangefinder.
2. **The pin directions are fixed in silicon.** For UART1, GP20 is TX-only and GP21 is RX-only;
   `UART(1, tx=Pin(21))` raises `ValueError: bad TX pin`. Yellow and green cannot be swapped in
   software, only by moving the jumpers.
3. **GP21 never carried the LiDAR.** `firmware/bench/lidar_baud_scan.py` swept 115200/128000/153600/
   230400. Only 115200 gave a clean repeat, period 9: `59 59 00 00 23 00 18 0E FB`. That is a TF-Luna
   frame, and its checksum verifies (`0x59+0x59+0x00+0x00+0x23+0x00+0x18+0x0E = 0xFB`). 911 B/s over
   9 bytes is 101 frames/s, the TF-Luna's default 100 Hz. The other three rates were the same stream
   sampled at the wrong clock. A 20 s decode run was frozen solid at `dist 0`, `amp 35` (below the
   validity floor of 100) and temp 195.0 C, a reading no TF-Luna can produce, and waving a hand at each
   sensor changed nothing. No `AA 55` appeared at any rate.

### What actually fixed it (2026-12-13, later the same day)

Findings 1 and 2 above still stand; finding 3 was wrong, and the cause was **power**, not wiring.

- The LiDAR had been fed from the HW-131 regulated down from a **12 V** router adapter. That is
  `(12 - 5) V x 0.4 A = 2.8 W` in an AMS1117, which overheats and folds back within a second. The scan
  died after about 700 ms on every attempt, which is exactly what the byte counts showed.
- Moving the LiDAR's red to Pico **pin 40 (VBUS)** - the laptop's USB 5 V, before any regulator - made
  it stream properly: **39311 bytes in 3 s, 13104 B/s, 329 packets, ZERO bad checksums.**
- `110 packets/s x 40 samples / 6 Hz = 731 points per revolution`, which is T-mini Plus spec. **So
  13104 B/s is the correct rate at 6 Hz.** The `~1.1 KB per 50 ms` figure in the table above is for
  12 Hz; the earlier claim that 13 kB/s was "thin" is **withdrawn**.
- Finding 3's garbage bytes were the same starved transmitter, not a wrong pin. Yellow on GP20 and green
  on GP21 were correct throughout: `A5 60` on GP20 started the motor twice, and `gp21_pull_test.py` read
  400 of 400 ones under the internal pull-down, which only a driven output does.

**A 9 V battery cannot run this.** About 1.7 ohm of internal resistance gives roughly 1 V of sag at
0.6 A, the regulator still burns 2.4 W, and a 500 mAh cell derated for a heavy load lasts 20-30 minutes.
A USB power bank into the module's 5 V input avoids all three, because the regulator then drops nothing.

**The three TF-Lunas take their 5 V from the HW-131 rail.** When the 12 V adapter was pulled, all three
went silent at once. That is what made the right sensor on GP9 look broken and sent a whole
investigation into a dead end; the PIO receiver was never at fault. Power their rail independently of
the LiDAR.

### Firmware 3.2: the LiDAR on the Pico

UART1 is the only peripheral that can reach GP20/GP21, and the RP2040 has two hardware UARTs, so the
right TF-Luna moved to a **PIO software UART on GP9 - the same pin, a different peripheral**. It was
measured before any firmware was edited: **9045 bytes in 10 s, 1005 good frames, 100/s, zero bad
checksums**, and `9045 / 9 = 1005` exactly, so nothing was dropped. No `rp2.DMA` was needed.

The scan reaches the PC as `$LID,<seq>,<base64>` lines on the Pico's existing USB link. Base64 rather
than raw binary because that channel is newline-delimited ASCII and a `0x0A` inside a packet would split
a frame; it costs 33% more bytes (13104 -> ~17500 B/s), and a relay benchmark forwarded all 39301 bytes
using 22% of the available time.

**The Pico never parses the scan.** `backend/ydlidar.py` validates every checksum and splits
revolutions, so the project has exactly one parser and a test asserts the firmware contains no second
one. `lidar_via_pico` is False by default and a relayed scan is dropped before the pipeline unless it is
on, so the app behaves as before until the researcher turns it on.

**The GP20 status LED is gone.** `Pin(20, Pin.OUT)` cannot share a pin with UART1's TX. The LED soldered
to GP20 now flickers when a command goes out, which is cosmetic; GP18, GP19 and both 22 mm lamps are
unaffected, and the display's STATUS page still shows the overall level. **GP8 is now unused**, so SPI1's
old GP8 hazard is gone and only GP12 (RESET) remains.

**NOT VERIFIED: nobody has run 3.2 on the Pico, seen the panel under it, or watched the app receive a
`$LID` line.** 3.1 is archived as `firmware/pico_backup/main_v3.1_2026-12-13.py`.

#### Turning it on

`lidar_via_pico` was set to `true` in the INSTALLED config on 2026-12-13
(`config.json.bak-2026-12-13b` holds the previous file). The repository default stays `False`, because
the direct-USB adapter remains the supported architecture for anyone else. A config change needs no
rebuild and no restart: the engine reads the setting on every relayed scan.

So only one step is left, and it is a manual one: **upload `firmware/pico_rangefinders/main.py` to the
Pico with Thonny** and confirm the Hardware tab reports firmware **3.2**. Until then the app reports the
LiDAR as disconnected, with a message saying the scan is expected through the Pico - which is true.

### Left lamp: green and yellow both intermittent (2026-12-13, UNDIAGNOSED)

The left lamp's GREEN (GP2) and YELLOW (GP1) stopped, came back, and stopped again across the session's
power changes. GP1 was already recorded as not lighting on 2026-12-12. Two candidates, neither checked:

1. **A shared connection at the lamp**, most likely its ground lead (left lamp ground is pin 3). Two
   channels of one lamp failing together points at what they share, not at two independent faults.
2. **Supply sag.** It tracked the power changes. But the lamps are driven from Pico GPIO pins on USB
   power, NOT from the HW-131 rail, so this is the weaker explanation of the two.

RED (GP0) on the same lamp was not reported as failing, which argues for the lead rather than the pin.
Nobody has swapped a lead or driven the pins directly from Thonny to tell these apart, so this stays
open. Do not record the left lamp as working.

Also fixed on 2026-12-13: the installed config held `port: "COM5"`, the Pico, so the LiDAR thread fought
the rangefinder thread with `PermissionError(13)` every two seconds. It is back to `"auto"`
(`config.json.bak-2026-12-13`), and `LidarDriver.pick_port` now refuses any configured port whose USB
VID is the Pico's `0x2E8A` rather than opening it. `rf_port: "COM5"` is correct and unchanged.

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

### Wiring: pins confirmed on the real Pico (2026-11-27), sides settled (2026-11-29)
The researcher reported Left GP17, Right GP9, Rear GP4/GP5. On those numbers alone, GP5 and GP9 looked like a
UART1 conflict (both are UART1 RX pins). Before uploading anything, the program already on the Pico was read
back (saved in `firmware/pico_backup/main_before_v2_2026-11-27.py`). It shows the real configuration.

The **side labels have been set twice**, and the 2026-11-29 result is the current one. **No pin number has
ever changed** — only which side each sensor is mounted on.

- **2026-11-28, superseded.** A cover test was read as showing that covering the sensor physically on the
  right dropped the GP17 reading, so the labels were swapped to make UART0 the right sensor.
- **2026-11-29, current.** A second cover test was run on firmware 3.0, with the display and both indicator
  lamps working, so three outputs could be watched at once. Covering the sensor **physically on the right**
  moved the **`L`** channel: the left reading changed, the **left lamp** lit, and the **left value on the
  display** changed. Three independent outputs agreeing beats one, so the labels went back:
  **UART0 (GP16/17) is LEFT, UART1 (GP8/9) is RIGHT.**

| Sensor | Side | Interface | Pins | Physical pins |
|---|---|---|---|---|
| 1 | **Left** | UART mode, **UART0** | GP16 TX → TF-Luna RX, TF-Luna TX → GP17 RX | 21, 22 |
| 2 | **Right** | UART mode, **UART1** | GP8 TX → TF-Luna RX, TF-Luna TX → GP9 RX | 11, 12 |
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

The firmware also uses LEDs on GP18 (left) / GP19 (right) / GP20 (status). GP15 was a buzzer pin through
firmware 2.x; from 3.0 it is the display backlight, because the researcher confirmed on 2026-11-29 that
no buzzer is wired to it. Audible warnings are produced by the PC app.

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
- **Display state:** `$LCD,<page>,<ok>,<frames>,<errors>,<err_text>*HH` once a second (firmware 3.0 and
  later). This is what the firmware says about its own panel, not proof that anything is visible on it.
- **App to Pico.** The Pico computes its own LED and indicator levels from its own distances, so it keeps
  warning without the PC. What the app may write is narrow and, except for the lamp test, display-only:
  - `$TEST,<channel>,<0|1>*HH` lights one indicator output for its physical test (firmware 2.2 and later,
    which drains its USB input every cycle for exactly this reason; before 2.2 the link was read-only and
    unread input would have filled the Pico's receive buffer and blocked Ctrl-C from reaching the REPL).
  - `$PAGE,<0-3>*HH` selects a display page, `-1` returns to automatic rotation (firmware 3.0 and later).
  - `$ST,<lidar>,<objects>,<risk>,<source>*HH` carries the few things only the PC knows (firmware 3.0+).
  - `$RAD,<step_deg_x10>,<dm0>,<dm1>,...*HH` carries one nearest range per angular sector for the radar page,
    in decimetres, `0` meaning no return (firmware 3.0+).
  **None of these can change a lamp, an LED or a measured level.** The Pico ignores them for every warning
  decision, which is what keeps the warning outputs working with the PC unplugged. An earlier draft of this document
  described an `!A,<left>,<right>,<overall>` command; no such command has ever existed.

### One shared USB connection
All three TF-Luna sensors reach the app through the Pico's **single** USB serial link. They have no USB
connections of their own, so disconnecting the Pico (Hardware → Disconnect) takes all three offline at once.
The app shows them as three sensors on one shared link, with each sensor's own freshness and frame counters.


## Two 22 mm metal indicator lamps — SOLDERED / TEST PENDING

Two three-colour 22 mm metal indicator lamps, rated 3–6 V, soldered to the Pico on 2026-11-28 by the
researcher.

**THE LEFT YELLOW LAMP (GP1) DID NOT LIGHT ON 2026-12-12.** It lit on 2026-11-28, so either the lamp,
its lead or the GP1 pin has failed since. NOT diagnosed: nobody has yet checked whether GP1 still
drives, whether the lead is seated, or whether the lamp itself is dead. Until it is found, treat the
left side as having no CAUTION indication on the lamp: the level still reaches the display, the GP18
LED, the app and the sound.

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
| Left | YELLOW | GP1 | 2 | **DID NOT LIGHT 2026-12-12** (lit 2026-11-28; current never measured) |
| Left | GREEN | GP2 | 4 | TESTED (lit 2026-11-28, current not measured) |
| Left | GROUND | GND | 3 | SOLDERED |
| Right | RED | GP3 | 5 | TESTED (lit 2026-11-28, current not measured) |
| Right | YELLOW | GP6 | 9 | TESTED (lit 2026-11-28, current not measured) |
| Right | GREEN | GP7 | 10 | TESTED (lit 2026-11-28, current not measured) |
| Right | GROUND | GND | 8 | CONNECTED (a lamp lit through it, so the return path works) |

None of these pins collides with a sensor interface (UART0 GP16/17, UART1 GP8/9, I2C0 GP4/5), with the
existing LEDs (GP18–GP20) or with the display (GP10–GP15).

### The rear sensor is off the side lamps (changed 2026-11-29)

`ind_rear_mode` defaults to `off`, and `off` means off at every level, CRITICAL included. Through 1.2 the
rear could raise either side lamp and a rear CRITICAL was forced onto both so it could not be hidden.

On the bench that proved actively misleading. The rear TF-Luna was 0.45 m from a wall, so the LEFT lamp went
red while the display correctly showed the left side clear at 2.80 m; the right sensor was the genuinely
close one at 0.13 m, so the two lamps read as though they were wired to the wrong sensors. The lamps exist to
answer *which side*, and a rear warning on them answers it wrongly.

The rear warning is still reported on the display's MAIN and PROXIMITY pages, on the Pico's GP20 status LED
(which uses the overall level), in the app's own alert level and in the audible warning. Set `ind_rear_mode`
to `both` or `alternate` to put it back on both lamps on purpose.

**The lamps are driven by the Pico firmware, not by the app.** Changing this setting in the app does not
change what the lamps do until firmware 3.0 is uploaded again.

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

## 2.4-inch ILI9341 SPI display, 320 × 240 landscape — FIRMWARE 3.1

**What is verified:** the researcher ran `firmware/bench/bantay_tft_lamp_test.py` on this display
successfully. That run establishes the controller (ILI9341), the pin-out below, SPI1 at 40 MHz and the
initialization sequence.

**The MADCTL byte deliberately diverges from that bench run, in two ways.** The bench script and firmware
3.0 drove the panel **portrait**, 240 × 320 with MADCTL (`0x36`) `= 0x08`. The researcher rotated it on the
real unit on **2026-12-02**, so firmware **3.1** is **landscape**, 320 × 240.

**The colour order was also wrong, and was corrected on 2026-12-12.** Both `0x08` and 3.1's first `0xA8`
set bit 3, the BGR bit. This glass is **RGB-wired**, so that bit traded red and blue in everything the
firmware drew. A three-colour test on the real panel
(`firmware/bench/lcd_colour_check.py`) gave blue-green-red at `0xA8` and red-green-blue at `0xA0`, so the
firmware now sends **`MADCTL = 0xA0`** (`MY | MV`, BGR clear). Green is symmetric under a red/blue swap,
which is why the 2026-11-29 bench run was recorded as showing correct colours when it was not.

Only the MADCTL byte and the two extents changed; **no pin and no bus setting did**. Four tests pin the
split apart: the pins and the speed must still equal the bench script, the firmware must be landscape, it
must be RGB, and the bench script's own portrait BGR values must still be recorded in the firmware so the
change stays visible. The bench script itself is a record of what was run and is never edited.

**Bench test of the combined firmware 3.0 — PASSED 2026-11-29.** The researcher uploaded 3.0 and observed
the panel lit with upright, legible text and correct colours, the four pages rotating on their own, and all
three TF-Luna sensors and both indicator lamps still working while the display was drawing. The app read the
Pico as firmware 3.0, link connected, 8074 good lines against 165 bad, and all three sensors `OK`. That the
LEFT sensor on GP8/9 still reads is the evidence that creating SPI1 before UART1 does not take it away.

**What is still NOT verified:**
- **The 3.1 landscape layout and the opening BANTAY mark.** Nobody has seen them on the panel. Every field,
  level bar and decoration is proved by test to land inside 320 × 240, and the layout was rendered off-line
  to check its balance, but neither is the same as somebody having looked at the screen.
- That the on-screen distances track the sensors.
- The radar page, which had no host data because the LiDAR was disconnected and the running app was still
  the installed 1.2.0 build.

### What firmware 3.1 changed on the screen

The rotation forced every page to be laid out again, and the opportunity was taken to make the panel
presentable rather than merely legible. None of it changes a measurement, a level, a lamp or the protocol.

- **An opening screen with the BANTAY mark.** `logo_rects()` draws the arch, its two legs and the centre dot
  from `frontend/public/logo.svg`'s own 256-unit viewBox, one pixel row at a time, because the Pico has no
  image decoder and no room for a bitmap. Taking the geometry from the viewBox is what stops the mark on the
  panel drifting away from `bantay.ico` on the desktop. It holds for `SPLASH_MS` (2.5 s) by **deferring the
  first page paint, not by sleeping**: the sensors, the lamps and the serial stream run normally underneath.
- **A title strip on every page**, with the project on the left, the firmware version, and the page's own
  name right-aligned. Pages rotate on a timer, so a page that names itself is a page you can read at a
  glance.
- **A cyan accent**: a rule under the title strip, a bracket at each end, outlined cards and a thin divider.
  All of it is `page_chrome()`, drawn **once** when a page is entered and never refreshed.
- **A coloured level bar per sensor** on MAIN and PROXIMITY, in the same four level colours as the lamps. A
  side with no reading is drawn in the dim accent, **never in the SAFE green**.
- **The radar page gained the Pico's own three distances** beside the dial, so the page still says something
  useful when the PC is unplugged and the dial has nothing to draw.

**The decoration can never be read as a measurement.** Everything in `page_chrome()` is a fixed-colour
rectangle that depends on no reading, level or host field, and a test asserts that no level colour ever
appears in it. If one did, it would be frozen at whatever it was when the page was entered, which is exactly
how a screen starts lying. Every number, word and level colour on screen is a text field or a level bar, and
both are redrawn the moment their value moves.

| LCD signal | Pico pin | Notes |
|---|---|---|
| VCC | 3V3(OUT), physical pin 36 | see the supply note below |
| GND | physical pin 18 | |
| CS | GP14, physical pin 19 | |
| RESET | GP12, physical pin 16 | also a candidate SPI1 RX pin: see the ordering rules |
| DC | GP13, physical pin 17 | |
| SDI / MOSI | GP11, physical pin 15 | |
| SCK | GP10, physical pin 14 | |
| LED / backlight | GP15, physical pin 20 | HIGH = on. Was the buzzer pin in firmware 2.x |
| SDO / MISO | not connected | the firmware never reads from the panel |
| T_CLK, T_CS, T_DIN, T_DO, T_IRQ | not connected | **no touch support, and none is offered** |

### What the Pico shows, and how accurate it is

The Pico shows and judges the **median of the last `MEDIAN_N` (5) valid frames** of each sensor, about 250 ms
of history at 20 Hz. A median is not a smoothed or predicted value: it is one of the samples, so every number
on screen was really measured, and one corrupt frame can no longer move a lamp or the figure on the display.
A single WEAK frame is skipped rather than clearing the window; only a genuine loss of data (STALE, NODATA or
BADFRAMES) empties it, at which point the display shows `--.-- m` instead of an old distance.

The `$TFL` line still carries the **raw** reading, because a calibration has to be built from raw data.

The app pushes its own correction down to the Pico with `$CAL`, as whole-centimetre (raw, reference) pairs,
and the Pico applies the same piecewise-linear rule as `backend/calibration.correct`. Without that the screen
and the lamps would show raw centimetres while the app showed corrected ones, and the two would disagree the
moment a calibration existed. Rounding to centimetres costs at most 0.5 cm. Outside the calibrated span the
nearest point's offset is held rather than extrapolated. The Pico reports back how many points it holds, so
the app can see that a push arrived instead of assuming it.

**Two decimals is resolution, not accuracy.** The sensor sends whole centimetres, so the display can show
`4.18 m`; Benewake give the TF-Luna as **±6 cm** from 0.2 to 3 m, its specified range starts at 0.2 m, and
the calibration store currently holds **zero runs**, so no reading in this project has yet been checked
against a measured reference. A median removes outliers; it cannot remove a systematic offset, and only a
calibration run can.

### Two ordering rules that the firmware must keep

Both come from the bench reference, and both will take a sensor or the display away if broken.

1. **`SPI(1, ...)` is created with no `miso=` and before UART1.** SPI1's RX can land on **GP8**, which is
   UART1's TX for the LEFT TF-Luna. Creating the display bus after the sensor UART takes the left sensor away.
2. **`rst`, `dc`, `cs` and `bl` are constructed after `SPI(1, ...)`.** SPI1's default RX pin is **GP12**,
   which is the display's RESET. Constructing the control pins first lets the SPI constructor claim RESET.

A test asserts both orderings against the firmware source, and asserts that the pins, the bus speed, MADCTL
and the init sequence still match the bench script.

### The four pages

There is no touchscreen, so the pages rotate every 6 s. A measured level of WARNING or worse pins the
PROXIMITY page, because rotating away from a live warning would be the one moment the screen is useless.
The app can also select a page (`$PAGE`, or the Hardware tab).

| Page | Shows |
|---|---|
| MAIN | overall state with its level bar, host and LiDAR status and object count, then one card per sensor: side, distance, level word and a level bar |
| RADAR | a real 2-D dial of what the app sends, with range rings and the forward, left, right and rear marks, and the Pico's own three distances in the column beside it |
| PROXIMITY | one full-width row per sensor: side, level or status word, the distance in large type, and a level bar the width of the panel |
| STATUS | uptime, lamp outputs, host and radar age, display frames and errors, free memory and the screen size in the left column; per-sensor frame counts, risk, source, object count and LiDAR state in the right; the Pico's own thresholds along the bottom |

**The radar page is 2-D, and it is not the Pico's own data.** The YDLIDAR is a single-plane 360° 2-D scanner
and is connected to the PC, not to the Pico. The app sends one nearest range per angular sector (36 sectors,
10°, 2 Hz by default) and the firmware plots those. A sector with no measured return is sent as `0` and
nothing is drawn there: no point is interpolated, carried over from a neighbour or invented. Without a fresh
frame the page says **NO HOST DATA** and draws nothing at all.

### Performance and safety of the display path

- Redraws are capped at 5 Hz, and within a redraw only the fields whose text or colour changed are written.
  Static labels and the radar rings are drawn once, when a page is entered.
- Radar points are erased individually, by redrawing the previous positions in black. A full-screen repaint
  happens only on a page change.
- Every drawing call is guarded. An error is counted and reported in `$LCD`; after five consecutive errors
  the backlight goes down, the display is given up on, and **the sensor loop continues unchanged**.
- The sensor UARTs have a 512-byte receive buffer, which is about 560 ms of frames at 20 Hz, so a redraw
  cannot cost a reading.
- Startup draws nothing until the panel is initialized, and the backlight is the last thing switched on.
  Shutdown puts every lamp and LED low and the backlight down, whatever stopped the loop.

### The 3.3 V supply — NOT MEASURED

The panel takes 3.3 V from the Pico's own regulator output (pin 36), which also feeds the Pico. **Nothing
here has been measured:** not the panel's current, not the backlight's current, and not the headroom left on
that regulator with the three TF-Luna sensors and both indicator lamps also drawing. The bench run worked,
which shows the arrangement can start; it does not show what margin is left. Measure it before relying on the
display for long periods, and do not assume the whole 3.3 V budget belongs to the LCD.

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
