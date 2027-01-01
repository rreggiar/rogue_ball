"""Hands: where a man can get a hand to the ball, read from his body.

One model for every arm in the sim: a block, a contest, a hand in a passing lane, a hand-off,
a hand on a rebound (sim/rebounding.py `depth`).

His arm (`arm`) is half his wingspan, chest to fingertips. His shoulder (`shoulder`) is his
standing reach (Body.reach, 0.8 x height + 0.5 x wingspan) less his arm: 0.8 x his height,
so his fingertips straight up are his standing reach. His hand can be anywhere within an
arm of his shoulder, and his shoulder goes where his body takes it in time:

- up, by a jump (`lift`, feet): at most his vertical (`vertical`), falling back under
  gravity after the top of it (`lift_at`);
- out, by a lunge (`step`, feet): the step and lean he gets in LUNGE_TIME from a stand at
  his acceleration (`lunge`), so a quick man gets farther into a lane or at a shot.

A ball below his shoulder he reaches by bending, at his full arm out (what is too low for
his hands is the caller's: sim/lanes.py LOW_HANDS). So wingspan acts both ways at once,
farther out and higher up, and his height raises the whole of it: a long man blocks from
farther and higher, and a short one cannot get a hand to a release over his head.

How far his hand is from a ball (`hand_gap`), how deep inside his reach it is (`depth`: 1 at
his shoulder, 0 at his fingertips) and how far out his hand gets at a height (`reach_at`) are
all the same sphere. Where it is the geometry that gives a man the chance, his ratings set
whether he makes the play (the callers' odds).

Hand fouls read this sphere too. The reach-in (sim/onball.py `swipe_foul`): a swipe at a
dribble whose handler's body stands between the hand and the ball meets the body as deep
as it is inside his reach (`depth`). Hand contact on the shooter's arm is not built.

His vertical (`vertical`) is a standing, gathered jump, the half court's: AVERAGE_VERTICAL
at AVERAGE_HEIGHT, a little less per inch taller (VERTICAL_PER_INCH, the combine's slope),
and more as his burst (top speed x acceleration) beats what is usual for his size
(VERTICAL_PER_BURST): athleticism, not size, makes the leaper. On the break he has a run-up
(RUN_UP). (Moved from sim/shooting.py with the hands, 2026-12-31.)
"""

import math

from rogue_ball.sim.state import Player

G = 32.17  # feet per second squared (ball_path.G)
LUNGE_TIME = 0.25  # placeholder seconds: his last step and lean at the ball, from a stand
AVERAGE_VERTICAL = 28.0  # inches, standing: a player of AVERAGE_HEIGHT and the usual burst for it
AVERAGE_HEIGHT = 79.0  # inches: the middle archetype (setup.py)
AVERAGE_BURST = 16.0 * 23.0  # top speed x acceleration of the middle archetype (setup.py)
BURST_PER_INCH = 0.066  # the archetypes' log burst falls this much per inch of height
VERTICAL_PER_INCH = -0.26  # combine standing vertical vs height, all positions
VERTICAL_PER_BURST = 26.0  # inches per unit of log burst over his size's usual: one SD of
# athleticism (about 12% burst) is about 3 in, the combine's spread within a position
RUN_UP = 1.15  # his jump on the break, with a run-up, over his standing one (combine max /
# standing vertical 1.19; fit a little under it to the NBA's fast-break dunk share)


def arm(p: Player) -> float:
    """Feet from his chest to his fingertips: half his wingspan."""
    return p.body.wingspan_in / 24.0


def shoulder(p: Player) -> float:
    """Feet off the floor of his shoulder, standing: his standing reach less his arm."""
    return p.body.reach - arm(p)


def lunge(p: Player) -> float:
    """Feet his last step and lean carry his shoulder at the ball: LUNGE_TIME from a stand."""
    return 0.5 * p.acceleration * LUNGE_TIME * LUNGE_TIME


def hand_reach(p: Player) -> float:
    """Feet out over the floor his hand gets at his shoulder's height: his arm and a lunge."""
    return arm(p) + lunge(p)


def vertical(p: Player) -> float:
    """Inches he jumps standing: less the taller he is, more as his burst (top speed x
    acceleration) beats the usual for his height."""
    taller = p.body.height_in - AVERAGE_HEIGHT
    burst = p.max_speed * p.acceleration
    athletic = math.log(burst / AVERAGE_BURST) + BURST_PER_INCH * taller
    return AVERAGE_VERTICAL + VERTICAL_PER_INCH * taller + VERTICAL_PER_BURST * athletic


def jump_reach(p: Player, running: bool = False) -> float:
    """Inches: his standing reach (Body.reach: height and wingspan, as at the combine) plus
    his vertical; `running`: on the break, with a run-up. The one reach a dunk, a block and a
    poster all read."""
    return 12.0 * p.body.reach + vertical(p) * (RUN_UP if running else 1.0)


def lift_at(p: Player, after_top: float) -> float:
    """Feet his shoulder is up `after_top` seconds from the top of his jump (either side:
    he rises into it as he falls out of it)."""
    return max(0.0, vertical(p) / 12.0 - 0.5 * G * after_top * after_top)


def _off_shoulder(p: Player, out: float, z: float, lift: float, step: float) -> float:
    """Feet from his shoulder to a ball `out` feet from him over the floor and `z` up, his
    shoulder up `lift` (he rises only as far as he needs) and out `step` toward it; a ball
    under his shoulder he bends for."""
    return math.hypot(max(0.0, out - step), max(0.0, z - shoulder(p) - lift))


def hand_gap(p: Player, out: float, z: float, lift: float = 0.0, step: float = 0.0) -> float:
    """Feet from his nearest fingertip to a ball `out` feet from him over the floor and `z`
    feet up (0: he can touch it)."""
    return max(0.0, _off_shoulder(p, out, z, lift, step) - arm(p))


def depth(
    p: Player, out: float, z: float, lift: float = 0.0, step: float = 0.0, ball: float = 0.0
) -> float:
    """How deep inside his reach that ball is: 1 at his shoulder, 0 at his fingertips or
    beyond; `ball`: its radius, when it is his fingertips on its near side that count."""
    off = max(0.0, _off_shoulder(p, out, z, lift, step) - ball)
    return max(0.0, 1.0 - off / arm(p))


def reach_at(p: Player, z: float, lift: float = 0.0, step: float = 0.0) -> float:
    """Feet out over the floor his hand gets at `z` feet up (0: too high for him)."""
    up = max(0.0, z - shoulder(p) - lift)
    if up >= arm(p):
        return 0.0
    return step + math.sqrt(arm(p) ** 2 - up * up)


def top(p: Player, lift: float = 0.0) -> float:
    """Feet: the highest his fingertips get, up `lift`."""
    return p.body.reach + lift
