# Known limitations

Read this before relying on the system for anything.

## It is a research prototype

**PROJECT B.A.N.T.A.Y. is not a certified safety device.** It does not replace rider awareness, mirrors,
or any other safety equipment. Its alert thresholds and time-to-collision figures are **configurable research
values, not certified vehicle-safety limits**. No independent review or certification of any kind has been
done.

## Physical road testing has not been performed

The system has been tested on a bench and in software. It has not been ridden.

## The LiDAR sees one horizontal plane

The YDLIDAR T-mini Plus is a 360° **2-D** scanner. It measures only in the plane it is mounted in. Anything
above or below that plane is invisible to it — a low kerb, a high mirror, a child below the scan height. The
radar view is a plan view and is labelled as such, never as 3-D.

## The range finders cannot identify anything

A TF-Luna measures distance along one ~2° beam. It does not know whether it is looking at a car, a wall or a
person. Object class comes from the LiDAR, and only for objects the LiDAR can see.

## Closing speed is radial

For a single beam it is the rate the **range** is shrinking, not the object's velocity. A vehicle driving
straight at the sensor and one crossing the beam at an angle can give the same number. Full 2-D velocity
comes only from a tracked LiDAR cluster.

## Distances are uncalibrated

The calibration store holds **zero runs**. Every distance is raw. Benewake specify the TF-Luna as **±6 cm**
from 0.2 to 3 m, its range begins at 0.2 m, and two decimals on screen is resolution, not accuracy.

A median filter removes outliers. It cannot remove a systematic offset.

## The mounting geometry is uncalibrated

Sensor positions, yaws and the vehicle size are configurable defaults until measured. Everything positional —
which side an object is on, clearance from the body, fusion between the two sensor types — is only as good as
those numbers.

## The vehicle's own movement is unknown

No GPS, wheel encoder, IMU or speed input. The app cannot tell whether the vehicle is moving and never
guesses. That is why Traffic Mode is manual.

## No model has a real-world score

Zero human labels exist. Every model is trained on digital-twin simulated data and their scores apply to more
simulation. The movement model scores **worse** than the simple non-ML method even there (81 % against 99 %),
so it ships off.

## Electrical measurements never taken

- The **lamp current**, against the RP2040's ~12 mA per-pin recommendation. The lamps light; that does not
  prove the pins are inside their rating, and a pin driven over it can work and then degrade.
- The **LCD panel's current** and the **3.3 V headroom** with everything drawing.

## The LCD is only partly verified

Verified: the panel lights, the text is upright and legible, the colours are right, the pages rotate, and the
sensors and lamps keep working while it draws. **Not** verified: that the on-screen distances track the
sensors, or the radar page with live data.

## The web interface is a local-network login, not hardening

No HTTPS, so on a LAN the password and session cookie travel in clear. No password reset, no second factor,
no account lockout, and no independent security review. Anyone on the network can reach the login page while
LAN access is on. A working login form is not security.

## The radar page on the LCD is coarse and second-hand

The Pico has no LiDAR. The page draws what the app sends: 36 sectors of 10°, about twice a second. Without a
fresh frame it says NO HOST DATA and draws nothing.

## Simulation is not validation

The digital twin and the three scenarios test the software against known inputs. They say nothing about the
hardware, the sensors' accuracy, or behaviour on a real road.

## A side with no data is not a clear road

The app shows it as "no data" and never as SAFE, but it is worth repeating: an unavailable sensor tells you
nothing about what is there.
