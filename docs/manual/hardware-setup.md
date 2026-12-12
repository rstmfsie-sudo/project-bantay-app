# Hardware setup

Every pin here is recorded from the real unit. Where something has **not** been measured, this page says so
rather than implying otherwise.

**Do not change the wiring to match this page.** If your unit differs, the page is wrong — re-run the
identification test described below and correct the software.

## YDLIDAR T-mini Plus

| | |
|---|---|
| Model code | 151 |
| Firmware | 1.1 |
| Connection | USB via a CP2102 adapter |
| Rate | about 6 Hz |
| Mounting rotation | `angle_offset_deg = 90` on this unit |

The mounting rotation makes the sensor's front point up the screen and lines the vehicle frame up with the
physical vehicle. A wrong value here rotates every scan point onto the wrong side, which also stops the
range finders agreeing with the LiDAR about anything. Re-measure it if the LiDAR is ever remounted.

## The three TF-Luna range finders on the Pico W

**The pins have never changed.** The side labels have been corrected twice; the table below is current.

| Sensor | Side | Interface | Pins | Physical pins |
|---|---|---|---|---|
| 1 | **Left** | UART mode, UART0 | GP16 TX → sensor RX, sensor TX → GP17 RX | 21, 22 |
| 2 | **Right** | UART mode, UART1 | GP8 TX → sensor RX, sensor TX → GP9 RX | 11, 12 |
| 3 | Rear | I2C mode, I2C0, address 0x10 | GP4 SDA, GP5 SCL (sensor pin 5 to ground) | 6, 7 |

Sensor ground: physical pin 23. Supply through the existing HW-131 arrangement. Each sensor has its own
peripheral, so there is no pin or address conflict.

### Checking which sensor is on which side

The side labels are the one part of this that cannot be read off the board. Use **Hardware → Which sensor is
on which side?**, or do it by hand:

1. Cover the sensor physically on the **right** with your hand.
2. Watch which channel changes. It must be the one labelled **R**.

If the **L** channel moves instead, the labels are swapped. Change only the labels, in **both**
`firmware/pico_rangefinders/main.py` and `backend/rangefinders.py` — never a pin. A test asserts the two
tables are equal, and the app refuses any reading whose sensor id and side disagree.

## The two 22 mm indicator lamps

Active HIGH, common ground.

| Lamp | Colour | GPIO | Physical pin |
|---|---|---|---|
| Left | RED | GP0 | 1 |
| Left | YELLOW | GP1 | 2 |
| Left | GREEN | GP2 | 4 |
| Left | ground | GND | 3 |
| Right | RED | GP3 | 5 |
| Right | YELLOW | GP6 | 9 |
| Right | GREEN | GP7 | 10 |
| Right | ground | GND | 8 |

All six channels were lit on 2026-11-28 by driving the pins directly, individually and both lamps together.
They are recorded as TESTED.

### The lamp current has never been measured

The RP2040 datasheet recommends **no more than about 12 mA per GPIO pin**. A 22 mm indicator rated 3–6 V may
draw more than that. Lighting a lamp proves it lights; it does not prove the pin is inside its rating, and a
pin driven above it can work for a while and then degrade.

The app therefore reports the electrical check as **PENDING** and will keep doing so until the current is
measured. To measure it: a multimeter in series with one colour, at 3.3 V. Above about 12 mA, add a small NPN
transistor or a logic-level MOSFET per channel rather than driving the lamp from the pin.

## The 2.4-inch ILI9341 LCD

320 × 240 **landscape**, SPI1 at 40 MHz, `MADCTL (0x36) = 0xA0` for landscape and RGB.

The panel was portrait (240 × 320, `MADCTL = 0x08`) on the bench and in firmware 3.0. The researcher rotated
it on the real unit on 2026-12-02, so firmware **3.1** is landscape and every page was laid out again for
the wider screen. No pin and no bus setting changed with the rotation.

The colour order changed too. `0x08` and 3.1's first byte `0xA8` both set the BGR bit, and this panel's
glass is RGB-wired, so red and blue came out swapped. A colour test on 2026-12-12 confirmed it, and the
firmware now clears that bit. If red ever appears as blue again, this is the byte to check.

| LCD signal | Pico pin | Notes |
|---|---|---|
| VCC | 3V3(OUT), pin 36 | see the supply note below |
| GND | pin 18 | |
| CS | GP14, pin 19 | |
| RESET | GP12, pin 16 | also a candidate SPI1 RX pin |
| DC | GP13, pin 17 | |
| SDI / MOSI | GP11, pin 15 | |
| SCK | GP10, pin 14 | |
| LED / backlight | GP15, pin 20 | HIGH = on. Was the buzzer pin before firmware 3.0 |
| SDO / MISO | not connected | |
| T_CLK, T_CS, T_DIN, T_DO, T_IRQ | not connected | **no touch support** |

### There is no buzzer

GP15 drove a piezo through firmware 2.x. No buzzer is wired to this unit, so GP15 belongs to the display and
the buzzer is gone from the firmware. Audible warnings come from the PC.

### The 3.3 V supply has not been measured

The panel takes 3.3 V from the Pico's own regulator, which also feeds the Pico and the sensors. **Nothing
here has been measured**: not the panel's current, not the backlight's, and not the headroom left with the
three sensors and both lamps also drawing. The bench run shows the arrangement starts. It does not show what
margin is left.

## Other pins the firmware uses

LEDs on GP18 (left), GP19 (right), GP20 (status, which follows the overall level and so does carry the rear).

## Changes that need a decision, not an edit

Do not change any of the following without deciding deliberately: a GPIO assignment, the power distribution,
the regulator, the supply voltage, a driver circuit, or the sensor power arrangement. Each has a real failure
mode, and the working configuration is the thing of most value here.
