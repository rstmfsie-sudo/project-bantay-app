# System overview

## The parts

```
   YDLIDAR T-mini Plus            Raspberry Pi Pico W
   360 degree, 2-D, ~6 Hz         3x TF-Luna + 2 lamps + LCD
            |                              |
            |  USB                         |  USB (one link, all three sensors)
            +--------------+---------------+
                           |
                   PC APPLICATION
            detect - measure - synchronize - track
            analyze - assess risk - warn - record
                           |
            +--------------+--------------+
            |              |              |
      Desktop app     Web browser    Mobile browser
```

## Who decides what

This matters more than anything else on this page.

| Decision | Decided by | Survives the PC being unplugged? |
|---|---|---|
| The two indicator lamps | **The Pico**, from its own TF-Luna readings | **Yes** |
| The Pico's LEDs and LCD | **The Pico** | **Yes** |
| The app's alert level | The PC, from measured distances | No |
| The audible warning | The PC | No |
| Object class, tracking, risk | The PC | No |

The Pico computes its own warning levels, so the lamps keep working with the computer off or crashed. What
the app sends down to the Pico is **display only**: a page selection, some context for the screen, and the
radar sectors. None of it can change a lamp, an LED or a level.

## The 360° LiDAR is 2-D

The YDLIDAR scans a single horizontal plane at the height it is mounted. It is not a 3-D sensor. An object
above or below the scan plane is invisible to it. The radar view is a true 2-D plan view and is labelled as
such.

## The three TF-Luna range finders

Each measures distance along one narrow beam, about 2° wide.

| Sensor | Side | Interface |
|---|---|---|
| 1 | **Left** | UART0, GP16/17 |
| 2 | **Right** | UART1, GP8/9 |
| 3 | Rear | I2C0, GP4/5, address 0x10 |

A TF-Luna gives an accurate distance but tells you nothing about *what* is there. Object class comes from the
LiDAR.

## Four kinds of answer, kept separate

The app deliberately never collapses these into one number:

- **Measured distance** — what a sensor reported, plus any calibration correction. Both are kept.
- **Proximity level** — SAFE / WARNING / DANGER / CRITICAL, from the distance and the thresholds, and from
  nothing else. No mode, model or setting can lower it.
- **Motion state** — stationary, approaching, receding, passing, parallel, crossing, or uncertain.
- **Risk** — may be *higher* than the measured level (something closing fast at a warning distance), may be
  UNKNOWN, and is **never lower**. It never invents CRITICAL: only a measured distance does that.

## Closing speed is a range rate

For a single beam, closing speed is how fast the *range* is shrinking. It is not an object's velocity. A
vehicle driving straight at the sensor and one crossing the beam at an angle can produce the same number.
Full 2-D velocity comes only from a tracked LiDAR cluster.

## What the vehicle's own movement is

**Unknown.** There is no GPS, wheel encoder, IMU or speed input. The app never guesses that the vehicle is
stopped, which is why Traffic Mode is a switch you throw rather than something automatic.
