"""Pass types: how a pass is thrown, and so how it flies. Pure physics, no game state.

A pass leaves the hand at a release speed and angle and falls under gravity. Its time in
the air, the height a defender must get a hand to along the lane (sim/lanes.py) and the
arc the renderer draws all come from that. Over the floor each type flies at a constant
speed, so the ball is on its thrown line where it was before (state.ball_position); the
type sets how long it takes and how high it is on the way.

A passer throws at his release speed (sim/passing.py) times the type's `speed`, on the
flattest angle that carries the ball the distance (the low root: d = V^2 sin 2a / g),
no steeper than `max_angle`. A pass beyond that reach is thrown at `max_angle` and as
hard as it needs. A lob has a fixed angle: thrown up, as hard as the distance needs. A
bounce pass is not a parabola: it is thrown down to the floor `BOUNCE_AT` of the way and
comes up into the catcher's hands, slower over the floor than a chest pass.

For the angle the release and the catch are taken as one height; the height along the
flight is then the exact parabola between the release and catch heights over the
flight's real (whole-tick) time.

No published release speeds or angles by pass type were found (working plan, pass types,
2026-12-28): every number in STYLES and the heights here are placeholders.
"""

import math
from dataclasses import dataclass
from enum import StrEnum

G = 32.2  # ft/s^2
BOUNCE_AT = 0.65  # placeholder: a bounce pass hits the floor this share of the way to him


class PassType(StrEnum):
    CHEST = "chest"  # two hands from the chest: the default inside its reach
    OVERHEAD = "overhead"  # two hands from over the head: longer and harder, the skip
    BOUNCE = "bounce"  # off the floor, under a defender's hands: slower, and short
    LOB = "lob"  # thrown up, over a defender: slow and high
    TOSS = "toss"  # the one-hand baseball pass: long and hard, a specialist's


@dataclass(frozen=True)
class Style:
    speed: float  # x the passer's release speed (sim/passing.py `pass_speed`)
    release: float  # feet off the floor where it leaves his hands
    catch: float  # feet off the floor where the receiver takes it
    max_angle: float  # degrees: the steepest he throws it on the flat root (a lob: always)
    placement: float  # x the passer's placement error (sim/passing.py `placement_sd`)
    longest: float = math.inf  # feet: the longest pass of this type he would throw
    skill: float = 0.0  # passing he needs to throw it around a read (sim/passing.py)
    touch: float = 0.0  # placement error / tilt(passing, this): the touch it takes


STYLES = {  # placeholders, all of them
    PassType.CHEST: Style(speed=1.0, release=4.0, catch=4.0, max_angle=20.0, placement=1.0),
    PassType.OVERHEAD: Style(speed=1.15, release=7.5, catch=5.0, max_angle=45.0,
                             placement=1.25),
    PassType.BOUNCE: Style(speed=0.75, release=3.5, catch=3.0, max_angle=0.0, placement=1.0,
                           longest=25.0, skill=0.35, touch=1.5),  # speed: over the floor
    PassType.LOB: Style(speed=1.0, release=7.5, catch=8.0, max_angle=55.0, placement=1.25,
                        longest=45.0, skill=0.45, touch=1.5),  # caught overhead, reaching up
    PassType.TOSS: Style(speed=1.4, release=7.5, catch=5.0, max_angle=45.0, placement=1.5),
}


def reach(kind: PassType, speed: float) -> float:
    """Feet a `kind` pass carries at the passer's release `speed` without being forced."""
    style = STYLES[kind]
    v = speed * style.speed
    return v * v * math.sin(2 * math.radians(style.max_angle)) / G


def flight_seconds(kind: PassType, distance: float, speed: float) -> float:
    """Seconds a `kind` pass at the passer's release `speed` takes to cover `distance`."""
    style = STYLES[kind]
    v = speed * style.speed
    if kind is PassType.BOUNCE:
        return distance / v
    top = math.radians(style.max_angle)
    if kind is not PassType.LOB and distance <= reach(kind, speed):
        angle = 0.5 * math.asin(G * distance / (v * v))
    else:  # a lob, or beyond his reach: at the steepest angle, as hard as it needs
        angle = top
        v = math.sqrt(G * distance / math.sin(2 * top))
    return distance / (v * math.cos(angle))


def height(kind: PassType, f: float, seconds: float) -> float:
    """Feet off the floor `f` (0..1) of the way through a `kind` pass `seconds` long. A
    bounce pass goes straight down to the floor and straight back up."""
    style = STYLES[kind]
    if kind is PassType.BOUNCE:
        if f <= BOUNCE_AT:
            return style.release * (1 - f / BOUNCE_AT)
        return style.catch * (f - BOUNCE_AT) / (1 - BOUNCE_AT)
    line = style.release + (style.catch - style.release) * f
    return line + G * seconds * seconds / 2 * f * (1 - f)


def lift(kind: PassType, f: float, seconds: float) -> float:
    """Feet the ball is above (- below) the straight line from release to catch, at `f`:
    what the renderer adds to its hands-to-hands line."""
    style = STYLES[kind]
    return height(kind, f, seconds) - (style.release + (style.catch - style.release) * f)
