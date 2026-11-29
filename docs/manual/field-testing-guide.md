# Field testing

## Safety first, and this is not negotiable

**This is a research prototype.** It is not a certified safety device and it does not replace mirrors, rider
awareness or any other safety equipment.

- **Do not run tests that put a person in the path of a moving vehicle.** Use a stationary vehicle and a
  walking helper, or a trolley, a cardboard box or a wheeled bin as the target.
- Test on private ground, not a public road.
- Someone other than the rider watches the screen.
- Start with the vehicle stopped and the target moving. That covers most of what matters.

## Keep the five kinds of information apart

This is the habit that makes field data worth anything later:

| Kind | Example |
|---|---|
| **Raw sensor data** | the range finder said 1.42 m |
| **Processed features** | the app derived a closing speed of 0.8 m/s |
| **Human labels** | you saw a bicycle |
| **Model predictions** | the classifier guessed "motorcycle" |
| **Ground truth** | you measured 1.40 m with a tape |

**A model prediction is not ground truth.** The field observations store keeps these in separate columns for
exactly this reason, and measured values cannot be edited afterwards.

## Recording an observation

**Vehicle → observations**, or the Observations card. One record keeps what the sensors measured, what the
app derived, **what you saw**, and what a model guessed — separately. Add the conditions: environment,
lighting, weather, and your judgement of the record's quality.

Export to CSV for analysis elsewhere.

## A useful test session

1. **Static accuracy.** Target at measured distances; compare the reading to the tape. This is also a
   calibration run — do it there instead and keep the statistics.
2. **Which side.** Cover each sensor in turn. Check the app, the lamp and the LCD all name the same side.
3. **Levels.** Walk the target from clear to inside the critical threshold. Check the level changes where you
   expect, with the hysteresis holding it steady rather than flickering.
4. **Closing speed.** Walk the target steadily towards one sensor. The closing speed should be roughly your
   walking pace. Stop, and it should fall to about zero and read stationary.
5. **Target change.** Step out of the beam and have someone else step in at a different distance. The app
   should report the closing speed as unavailable rather than carrying the old one over.
6. **Traffic Mode.** Stand at a fixed distance. The repeats should slow down and stop nagging. Then step
   towards the sensor: the sound should return immediately.
7. **Rear.** Put the target behind. Check the LCD and the app report it, and that the **side lamps stay as
   they were** — the rear deliberately does not drive them.
8. **Loss of signal.** Unplug the Pico. The lamps should go to their safe state, and the app should report
   the sensors as disconnected rather than clear.
9. **Pull the PC out.** The lamps and the LCD should keep working, because the Pico computes them itself.

## Label the tests honestly

Record which kind each test was, and never present one as another:

| Kind | Means |
|---|---|
| SOFTWARE TEST | automated, no hardware |
| SIMULATED TEST | the digital twin or a scenario |
| RECORDED DATA TEST | a replayed real recording |
| PHYSICAL BENCH TEST | real hardware on a bench |
| CONTROLLED FIELD TEST | real hardware on a vehicle, controlled conditions |

A simulation is never physical validation.
