# Calibration

**This is the page that makes the distances true.** Nothing else on the system can do it. The store ships
with zero calibration runs, which means every distance you have seen so far is raw.

A median filter removes outliers. It cannot remove a systematic offset. Only a measurement against a known
reference can.

## What you need

- A tape measure.
- A flat target bigger than the beam: a board, a wall, a sheet of card on a box.
- A floor you can mark.
- Two or more reference distances per sensor. One is not enough, and the app will tell you so.

## Preparing the area

1. Clear everything else out of the beam. The nearest object wins, so a chair leg will quietly become your
   calibration target.
2. Mark the sensor face position on the floor. Measure **from the sensor face**, not from the vehicle body.
3. Put the target square to the beam. A target at an angle reads long.
4. Keep the lighting and the target surface the same across a run, and note them.

## Calibrating one range finder

1. **Calibration → collect.** Pick the sensor, enter the measured reference distance, and choose a duration
   (10–20 seconds is plenty at 20 Hz).
2. Keep still while it collects. It records **raw** readings; a correction is never calibrated on top of
   another correction.
3. Read the result: count, mean, median, standard deviation, min, max, and the error against your reference.
   The median is used for the error because it survives a dropout.
4. **Repeat at a second distance**, and a third if you can. Pick distances you actually care about — near the
   warning threshold and near the critical one.

Then apply a correction. With two or more references the app interpolates between them piecewise; outside
them it holds the nearest offset and marks the reading **extrapolated** rather than pretending.

### The raw measurements are never modified

A correction is a separate layer. Both numbers are always kept and both are shown. You can change or remove
a correction at any time without losing what the sensor actually said.

### The correction reaches the Pico too

Once applied, the app pushes it down to the Pico, so the LCD and the lamps use the same corrected distance
the app does. Without that they would show raw centimetres while the app showed corrected ones. The Pico
reports back how many calibration points it holds, so you can see the push arrived.

## Calibrating the LiDAR

The LiDAR's calibration is **geometric**, not a range offset:

- **Mounting rotation** (`angle_offset_deg`) — 90 on this unit. Get this wrong and every point lands on the
  wrong side.
- **Mounting position** relative to the vehicle centre.
- **Vehicle size**, which is what clearances are measured from.

Enter these under Settings → Vehicle geometry and tick *I measured these on the real vehicle*. Until you do,
every position is computed from defaults and the app says the geometry is uncalibrated.

## Comparing the two sensors

**Calibration → cross-sensor check** collects a range finder's raw readings and, at the same moment, the
nearest LiDAR point inside that sensor's own beam cone from that sensor's own origin.

Both sensors' statistics, the beam direction, both mount frames, the time gap and the difference are stored
side by side. **Neither value is adjusted to match the other.**

A difference here is not automatically an error. The two have different origins, different fields of view and
different sample times, and the mounting geometry has to be right first. Readings taken more than 120 ms
apart are not compared at all, because an object at 5 m/s moves further than the agreement tolerance in that
time and the "disagreement" would really be the clock.

## The five calibration states

| State | Means |
|---|---|
| UNCALIBRATED | no calibration run recorded |
| PARTIALLY_CALIBRATED | measured, but no correction applied, or only one reference distance |
| NEEDS_VALIDATION | a correction is applied but nothing has been measured since |
| CALIBRATED | two or more references, a correction, and a validation run within tolerance **after** it |
| OUTDATED | the mounting values changed after the correction was stored |

A correction alone does not make a sensor calibrated. It has to be checked afterwards.

## Re-calibrate after any mounting change

Moving a sensor invalidates its geometry calibration. The app notices: it fingerprints the mounting values
when a correction is stored and reports **OUTDATED** if they change, rather than trusting it silently.

## Profiles

Save a whole settings snapshot as a named profile. Saving the same name again adds a version, so rolling back
is just loading an older one. Export and import to move a profile between machines.
