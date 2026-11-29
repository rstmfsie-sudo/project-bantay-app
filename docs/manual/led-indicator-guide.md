# The indicator lamps

Two 22 mm metal lamps, one per side, each with red, yellow and green. **The Pico drives them from its own
sensor readings**, so they keep warning with the computer off, crashed or unplugged.

## Strict side correspondence

| Lamp | Follows |
|---|---|
| **Left lamp** (GP0/1/2) | the **left** TF-Luna, and nothing else |
| **Right lamp** (GP3/6/7) | the **right** TF-Luna, and nothing else |

This is the whole point of having two lamps: they answer *which side*.

## The colours

| Level | Colour | Pattern |
|---|---|---|
| SAFE | green | steady |
| WARNING | yellow | blinking |
| DANGER | red | steady |
| CRITICAL | red | rapid blink |

At most one colour per lamp is ever driven. Blinking comes from the clock alone, so it never blocks anything.

## No green without data

A lamp whose sensor has no valid, fresh reading is **OFF**, never green. Green is a claim that the side was
measured and found clear, and a missing sensor does not support it. A fault shows as off rather than as safe.

## The rear sensor does not drive the side lamps

This changed in 1.3.0, and the reason is worth knowing.

Until then the rear could raise either side lamp, and a rear CRITICAL was forced onto both so it could never
be hidden. On the bench the rear sensor sat 0.45 m from a wall, which lit the **left** lamp red while the
left side was genuinely clear at 2.80 m. Since the right sensor was the close one, the two lamps read exactly
as though they were wired to the wrong sensors.

A rear warning on a side lamp answers "which side" wrongly, so the rear is now off them by default.

**The rear warning is not lost.** It still reaches the LCD's MAIN and PROXIMITY pages, the Pico's GP20 status
LED, the app's own alert level, and the audible warning.

If you want it back on both lamps, set `ind_rear_mode` to `both` or `alternate` in Settings. **The lamps are
driven by the firmware**, so a change takes effect only after the firmware is re-uploaded.

## Startup, shutdown and faults

- At startup every channel is low before anything else happens.
- At shutdown every lamp and LED goes low and the backlight down, whatever stopped the loop.
- A lamp is never left stuck on.

## Testing a channel

**Hardware → Indicator lamps** drives one channel at a time. The Pico holds it for five seconds and then
returns to measured warnings, so nothing can be left on.

The app does **not** decide whether the lamp lit — you do. Record what you saw with the *It lit* or *Fault*
buttons. Nothing else can mark a channel as tested.

## The electrical check is still pending

All six channels light. The **current has never been measured** against the RP2040's ~12 mA per-pin
recommendation, so the app reports the electrical check as PENDING and will keep doing so. See
[Hardware setup](hardware-setup.md) for how to measure it and what to do if it is over.
