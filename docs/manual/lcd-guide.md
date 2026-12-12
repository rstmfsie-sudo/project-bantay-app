# The LCD on the vehicle

A 2.4-inch ILI9341 panel driven by the Pico, mounted **landscape**: 320 × 240. It works with the PC
unplugged, except for the radar page, which has nothing to draw without it.

It was portrait until firmware 3.0. The panel was rotated on 2026-12-02, and firmware **3.1** lays every
page out again for the wider screen. If yours still shows the old portrait pages, the Pico is running 3.0 or
earlier — upload `firmware/pico_rangefinders/main.py` with Thonny and check that **Hardware → 2.4" LCD**
reports firmware 3.1.

There is **no touchscreen**: those pins are not connected, so the app offers no touch controls. Pages rotate
every 6 seconds, and you can pick one from **Hardware → 2.4" LCD**.

## Opening screen

The **BANTAY mark** — the arch with the dot at its centre, the same shape as the app's icon — above *PROJECT
BANTAY / Never Ride Blind / v3.1 / BLIND SPOT WARNING SYSTEM*, with a bracket in each corner. It holds for
about 2.5 seconds at power-up, and the sensors, the lamps and the serial stream are already running
underneath it: the opening screen is held by delaying the first page, never by pausing anything.

## What every page shows

A title strip across the top: **BANTAY**, the firmware version, and the page's own name on the right. Pages
rotate, so the page always tells you which one you are looking at. The cyan rules, brackets and outlines are
decoration and nothing else — every number, word and coloured bar on the screen is live, and a side with no
reading is drawn in dim blue-grey, **never in the green that means SAFE**.

## The four pages

### MAIN

Overall state in large type with a level bar under it, and beside it whether the PC is connected, the
LiDAR's state and the object count. Below that, one card per sensor: the side, the distance, the level word
and a level bar in the same colours as the lamps.

### 2D RADAR

A plan view with range rings at 1, 2 and 4 m, the forward direction marked, and left, right and rear
labelled. Beside the dial is a column with the sector size, the range, the age of the last frame and the
overall level — and the Pico's **own** three TF-Luna distances, so the page still tells you something when
the PC is gone and the dial has nothing to draw.

**The Pico has no LiDAR.** The YDLIDAR is connected to the PC, so this page draws what the app sends it: one
nearest range per 10° sector, about twice a second. The page says `10 deg sectors` so the coarseness is
visible. A sector with no measured return is sent as zero and **nothing is drawn there** — no point is
invented or carried over from a neighbour.

With no fresh frame from the PC the page says **NO HOST DATA** and draws nothing.

### PROXIMITY

One full-width row per sensor: the side in words, either the level or the reason there is no reading, the
distance in large type with its unit, and a level bar the width of the panel. This page is pinned automatically while any side is at WARNING or worse,
because rotating away from a live warning is the one moment the screen would be useless.

### SYSTEM STATUS

Two columns. On the left: uptime, whether the lamp outputs are enabled, whether the PC is talking, how old
the PC's last message and the radar data are, how many frames the display has drawn and how many errors it
hit, free memory, and the screen size. On the right: the good/bad frame counts per sensor, and the risk
word, the source, the object count and the LiDAR state the PC last sent.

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

**Verified on 2026-11-29**, on firmware 3.0: the panel lit with upright, legible text, the pages rotated on
their own, and all three sensors and both lamps kept working while it drew. That proves the panel works on
these pins.

**That run's colours were wrong, and were recorded as correct.** It set the BGR bit on RGB-wired glass, so
red and blue were traded in everything drawn. Green is symmetric under that swap, so the screen looked
plausible. A three-colour test on 2026-12-12 found it and the firmware now sends `MADCTL = 0xA0`.

**Not verified:** that run was the **portrait** layout. Nobody has yet seen the 3.1 landscape pages or the
opening mark on the panel. Every field is proved by test to fit inside 320 × 240 and the layout was checked
off-line, which is not the same as having looked at the screen. Also still unverified: that the on-screen
distances track the sensors, and the radar page with live data. The panel's current and the 3.3 V headroom
are **unmeasured** — see [Hardware setup](hardware-setup.md).
