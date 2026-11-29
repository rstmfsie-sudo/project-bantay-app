# PROJECT B.A.N.T.A.Y. — manual

*Never Ride Blind.*

A vehicle proximity monitoring and warning system: a 360° LiDAR and three single-beam range finders feed a
desktop application that detects, measures, tracks, assesses and warns, with two physical indicator lamps and
a small display on the vehicle itself.

This manual is offline. Nothing on these pages needs the internet, and the application serves them from its
own Help page.

## Read these first

| Page | What it answers |
|---|---|
| [Getting started](getting-started.md) | I have just installed it. What now? |
| [System overview](system-overview.md) | What are all these parts, and which one decides a warning? |
| [Known limitations](known-limitations.md) | What can this system *not* do? Read before relying on it. |

## Setting it up

| Page | What it answers |
|---|---|
| [Hardware setup](hardware-setup.md) | Every pin, the power arrangement, and what has actually been tested |
| [Firmware installation](firmware-installation.md) | Putting the Pico firmware on, and why the version matters |
| [Application installation](application-installation.md) | Installing, where your data lives, upgrading |

## Using it

| Page | What it answers |
|---|---|
| [Live monitoring](live-monitoring.md) | Reading the main screens, and telling real data from simulated |
| [The LCD](lcd-guide.md) | The four pages on the vehicle's own display |
| [The indicator lamps](led-indicator-guide.md) | What each colour and blink means |
| [Traffic Mode and the sound](traffic-mode-guide.md) | Why it went quiet, and what still breaks through |
| [Browser and mobile](browser-and-mobile-guide.md) | Watching from a phone, and the login's real limits |
| [Simulation](simulation-guide.md) | The three repeatable scenarios |

## Getting it right

| Page | What it answers |
|---|---|
| [Calibration](calibration-guide.md) | Making the distances true, which nothing else can do for you |
| [Field testing](field-testing-guide.md) | Testing safely, and recording what you saw |
| [Machine learning](machine-learning-guide.md) | What the models know, and what they do not |
| [Data management](data-management.md) | Where everything is stored, exported and backed up |

## When it goes wrong

| Page | What it answers |
|---|---|
| [Troubleshooting](troubleshooting.md) | Symptom by symptom |
| [Maintenance](maintenance.md) | Keeping it working |
| [Version history](version-history.md) | What changed in 1.0, 1.1, 1.2 and 1.3.0 |

---

**This is a research prototype.** It is not a certified safety device and it does not replace rider
awareness, mirrors or any other safety equipment. Its thresholds are configurable research values, not
certified limits. See [Known limitations](known-limitations.md).
