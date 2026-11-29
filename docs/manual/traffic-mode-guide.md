# Traffic Mode and the audible warning

## The problem both of these solve

A proximity warning that beeps continuously at a wall you parked next to teaches you to ignore it. That is
worse than no warning. Everything on this page is about staying useful without nagging — and about the lines
that are never crossed to achieve it.

## What can never be suppressed

| | |
|---|---|
| A measured CRITICAL | **never** held, never slowed, never quietened |
| A measured level | never lowered by a mode, a model or a cooldown |
| Detection and tracking | never stopped |
| The lamps and the display | never affected by muting the sound |
| A newly approaching object | never hidden |

Muting the sound changes the sound. It does not touch the measured level, the risk output, the lamps, the
LCD or the alert history.

## Four things shape the cadence

### 1. The level

Each level has its own repeat interval, configurable under Settings → Audible warning. Higher level, faster
repeat.

### 2. The cooldown — this is the "stop nagging" part

A level that has held the **same value on the same sides** for 8 seconds gets its repeat interval multiplied
and capped. Repeats become **rarer, never silent**: a standing hazard stays audible.

Four things reset it immediately:

- the level changes,
- anything escalates,
- it is CRITICAL (which never cools down at all),
- **a new side reaches the same level** — a second object is a new situation and does not inherit the first
  one's quiet.

The cooldown applies whether or not Traffic Mode is on. It is the part that always helps.

### 3. Risk urgency

When risk is higher than the measured level — something closing fast at a warning distance — the sound takes
the **faster** of the two cadences. Risk can only ever speed the sound up. It still cannot change the
measured level or invent a CRITICAL.

### 4. Traffic Mode itself

A switch you throw. On top of the cooldown, it holds back repeats of non-critical levels while the scene is
**calm**. Any of these breaks the hold at once:

- something approaching,
- a new obstacle,
- a threshold crossing,
- a path entering the vehicle's corridor.

Traffic Mode does not change how often a sound plays once it does play, and it never holds a CRITICAL.

### Why it is manual

There is no GPS, wheel encoder, IMU or speed input, so the app cannot tell that the vehicle is stopped. It
reports its own movement as **UNKNOWN** and never guesses. That is why you throw the switch.

## Why it went quiet

The Live page says which rule is in force, in words:

| Reason | Means |
|---|---|
| `WARNING` | playing normally |
| `WARNING · risk DANGER` | sped up because risk is higher than the level |
| `slowed: scene unchanged` | the cooldown is active |
| `held by Traffic Mode (stable, not critical)` | Traffic Mode is holding repeats |
| `waiting for the previous beep to finish` | two beeps never overlap |

A quiet system is always explainable.

## The five scenarios it was built against

| Scenario | What should happen |
|---|---|
| A pedestrian walking past a stopped vehicle | keep measuring and showing the distance; stop repeating; never call ordinary walking CRITICAL |
| A vehicle stopped at a stable distance | keep monitoring; reduce repeats; escalate if the distance or movement changes |
| A vehicle approaching from a side | measure closing speed, escalate, light the correct lamp |
| Passing a parked car | keep detecting; no repeated danger alerts; escalate if a real risk develops |
| A pedestrian entering the path | track them, evaluate the path, **show uncertainty** rather than claim a collision prediction |

Each is covered by an automated test asserting both halves: that the repeats stop, *and* that the
measurement, the level and the reported distance survive the quiet.

## Testing the sound

Settings → Audible warning has a test button per level. It plays one pattern without touching the alert
state.
