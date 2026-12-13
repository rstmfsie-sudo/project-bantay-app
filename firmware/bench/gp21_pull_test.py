"""Is green actually connected to the LiDAR's TX? No jumper, no soldering, no extra parts.

Run in Thonny on the Pico (COM5), with PROJECT B.A.N.T.A.Y. closed. LEAVE THE WIRING ALONE: green on
GP21, yellow on GP20, LiDAR powered from the HW-131. Paste the whole output.

WHAT WE KNOW (2026-12-13). Yellow is good: A5 60 on GP20 started the motor, twice. Green is not: GP21
gave 5 B/s of random bytes with the motor off and 79 B/s with it spinning, no AA 55 and no valid packet
either time. A connected wire does not get noisier when a motor starts; a floating one does, because it
picks up the motor's switching.

HOW THIS TEST WORKS. The RP2040's internal pull-up and pull-down are weak, about 50-80 kohm. A real
driven output beats them without effort. A UART line sitting idle is held HIGH by its transmitter.

  pull-down reads 0  -> nothing drives GP21. Green is OPEN, at the LiDAR pad or at GP21.
  pull-down reads 1  -> something strong holds it high, so green IS connected and the fault is
                        elsewhere. Say so and I will look again.
  pull-up reads 0    -> GP21 is shorted to ground. A solder bridge, not a broken wire.

It also proves the pin itself still works: a dead pin cannot follow both pulls.

For comparison the script reads GP9 the same way, the RIGHT TF-Luna's receive pin, which is known to
have a live transmitter on it. GP9 should refuse the pull-down. That is the control: if GP9 also
collapses, the method is lying and nothing here should be believed.
"""
import time
from machine import Pin

GREEN, CONTROL = 21, 9


def sample(gp, pull, n=400):
    """Returns how many of n reads came back 1. A driven line gives 0 or n; a floating one wanders."""
    p = Pin(gp, Pin.IN, pull)
    time.sleep_ms(20)
    ones = 0
    for _ in range(n):
        ones += p.value()
    return ones


print("pin  pull-up (of 400)   pull-down (of 400)")
res = {}
for gp, name in ((GREEN, "GP%d green" % GREEN), (CONTROL, "GP%d control" % CONTROL)):
    up = sample(gp, Pin.PULL_UP)
    down = sample(gp, Pin.PULL_DOWN)
    res[gp] = (up, down)
    print("%-13s %5d              %5d" % (name, up, down))
    Pin(gp, Pin.IN, None)

up, down = res[GREEN]
cup, cdown = res[CONTROL]

print("\n================ VERDICT ================")
if cdown < cup * 0.5:
    print("CONTROL FAILED: GP%d also collapsed under the pull-down (%d vs %d), yet it has a live"
          % (CONTROL, cdown, cup))
    print("TF-Luna transmitter on it. The method is not trustworthy on this board. Ignore the rest.")
elif up < 40:
    print("GP%d IS SHORTED TO GROUND: it reads 0 even with the pull-up (%d of 400)." % (GREEN, up))
    print("That is a solder bridge at GP21, not a broken wire. Find it before powering the LiDAR again.")
elif down < 40:
    print("GREEN IS OPEN. GP%d followed the pull-down to 0 (%d of 400), so nothing is driving it."
          % (GREEN, down))
    print("A powered LiDAR holds its TX idle-high and would beat a 50-80 kohm pull-down easily.")
    print("Re-solder green at BOTH ends, the LiDAR's TX pad first: GP20 has worked twice, GP21 never.")
else:
    print("GREEN IS HELD HIGH: it stayed at 1 under the pull-down (%d of 400)." % down)
    print("So it IS connected to something driving it, and open circuit is the wrong diagnosis.")
    print("Tell me this number and I will work out what else makes the stream unreadable.")
print("=========================================")
