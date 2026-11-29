# The LCD on the vehicle

A 2.4-inch 240 × 320 ILI9341 panel driven by the Pico. It works with the PC unplugged, except for the radar
page, which has nothing to draw without it.

There is **no touchscreen**: those pins are not connected, so the app offers no touch controls. Pages rotate
every 6 seconds, and you can pick one from **Hardware → 2.4" LCD**.

## Opening message

*PROJECT BANTAY / Never Ride Blind / v3.0* for about 2.5 seconds at power-up. The sensors and lamps are
already running underneath it.

## The four pages

### MAIN

Overall state in large type, then whether the PC is connected, the LiDAR's state, the object count, and the
three distances with a short level word each.

### 2D RADAR

A plan view with range rings at 1, 2 and 4 m, the forward direction marked, and left, right and rear labelled.

**The Pico has no LiDAR.** The YDLIDAR is connected to the PC, so this page draws what the app sends it: one
nearest range per 10° sector, about twice a second. The page says `10 deg sectors` so the coarseness is
visible. A sector with no measured return is sent as zero and **nothing is drawn there** — no point is
invented or carried over from a neighbour.

With no fresh frame from the PC the page says **NO HOST DATA** and draws nothing.

### PROXIMITY

One block per sensor: the side in words, the distance in large type with its unit, and either the level or
the reason there is no reading. This page is pinned automatically while any side is at WARNING or worse,
because rotating away from a live warning is the one moment the screen would be useless.

### SYSTEM STATUS

Firmware version, uptime, whether the lamp outputs are enabled, how old the PC's last message is, how old the
radar data is, how many frames the display has drawn and how many errors it hit, free memory, and the
good/bad frame counts per sensor.

It also states the Pico's **own** thresholds, in centimetres, and that they are its own and not the app's
four alert levels. The two vocabularies are close but not identical, and the screen says so rather than
letting you assume.

## Reading the distances

Shown as `4.18 m`. No reading reads `--.-- m`.

**Two decimals is resolution, not accuracy.** The sensor reports whole centimetres; Benewake specify the
TF-Luna as **±6 cm** from 0.2 to 3 m, and its range starts at 0.2 m. Until you have run a calibration, the
number is raw.

The figure is the **median of the last 5 valid frames**, about 250 ms. A median is one of the samples, so
what you see was really measured — it is not a smoothed or predicted value. It exists so one corrupt frame
cannot jump the number by metres, which is exactly what it used to do.

## A display fault never stops measurement

Every draw is guarded. Errors are counted and reported, and after five in a row the backlight goes down and
the display is given up on while the sensor loop carries on untouched. Redraws are capped at 5 per second and
only changed fields are written, so refreshing cannot cost a reading.

## What has and has not been verified

**Verified on 2026-11-29:** the panel lit with upright, legible text and correct colours, the pages rotated
on their own, and all three sensors and both lamps kept working while it drew.

**Not verified:** that the on-screen distances track the sensors, and the radar page with live data. The
panel's current and the 3.3 V headroom are **unmeasured** — see [Hardware setup](hardware-setup.md).
