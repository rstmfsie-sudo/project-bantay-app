# Simulation

Two different things share the name.

## Free-running simulation

Set the source to **Simulation** and the digital twin produces pretend traffic: random cars, motorcycles,
bicycles and people passing a simulated roadside. Useful for trying the app with no hardware attached.
Useless for comparing two runs, because it is different every time.

## The three scripted scenarios

**Digital Twin → Simulation scenarios.** Every object follows a script, so the same scenario at the same time
always produces the same scene. That is what makes a result worth comparing.

### 1. Urban stop-and-go traffic

The vehicle stopped, a car parked ahead-right at a fixed 2.4 m, a pedestrian walking the left side at a
normal pace, then a motorcycle closing from behind and passing.

Built so that **nothing should nag**: the distances are real and unchanging. Watch the repeats slow down, then
return when the motorcycle closes.

### 2. Approaching vehicle from each side

Right, then left, then rear, each closing from far out to inside the danger threshold. Distances fall and
closing speed rises.

Watch the warning escalate, the **correct** side light, and the sound get more urgent. The rear phase is
worth watching for what the lamps do *not* do: the rear does not drive them.

### 3. Pedestrian crossing and a possible path conflict

A pedestrian walks parallel, turns and crosses in front, stops, then steps back.

The point is **ambiguity**. Watch for CROSSING, for a path conflict appearing only while the measured
velocity really points into the corridor, and for UNCERTAIN rather than a prediction once they stop.

## Controls

| Control | Does |
|---|---|
| Start | runs the chosen scenario from zero |
| Pause / Resume | stops and continues the scenario clock, exactly |
| Reset | back to zero, still loaded, not running |
| Restart | from zero, running |
| Stop | unloads it |
| Speed | 0.25× to 4× |

The runner keeps its own clock rather than reading the wall clock, so a pause is exact and a 2× run is the
same scenario rather than a different one. A finished scenario does not resume — restart it, which is
explicit.

## The timeline

Each scenario lists its events with the scenario time they happen at, and marks the ones that have passed.

**The timeline describes the script, not the app.** It says what is happening in the simulated world; whether
the app noticed is the thing you are judging.

## It cannot touch live data

- A scenario renders **only** while the source is Simulation. Load one with real hardware selected and the
  card says it is not rendering, and why.
- A running scenario **replaces** the random traffic rather than mixing with it, because mixing would destroy
  the repeatability.
- Every view carries **SIMULATION — NOT REAL HARDWARE DATA**.
- Nothing from simulation is recorded, labelled, or added to the real dataset or Data History.

## What a simulated result is worth

It shows the software behaved correctly on a known input. That is genuinely useful: it is how the five
Traffic Mode scenarios are tested. It is **not** evidence about the hardware, the sensors' accuracy, or how
the system behaves on a real road. Never present a simulated result as a physical test.
