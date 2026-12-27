"""Stick-figure geometry for a player: pure math, no pygame.

A figure is a set of joints in court feet plus a height above the floor, scaled by the
player's body height. The legs swing along the way he moves (so a defender sliding sideways
shuffles sideways), while the shoulders and head turn to his heading (so you can read where
he is looking). A run cycle comes from a stride phase the renderer advances with the
distance he covers; the faster he goes the longer each stride (phase_step), and standing
still is a relaxed idle stance. The knees bend to keep each leg its length (two-bone IK),
so a lifted foot or a lowered hip folds the knee forward. On top of that:

- `crouch` (0..1) sinks the hips, widens the feet and tips the chest forward: a defender's
  stance, a dribbler's, the dip before a jump and the landing after it;
- `lean` (feet) tips the chest over the hips, the way he accelerates or turns;
- arm poses: up for a jump, both hands at the chest (ball picked up, or not yet dribbled), the right hand low
  (a dribble, pushed out ahead at speed), out wide (a defender in his stance).
"""

import math
from dataclasses import dataclass
from enum import StrEnum

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace

# proportions, as shares of the body height
HIP = 0.52
SHOULDER = 0.80
NECK = 0.85
HEAD_CENTRE = 0.92
HEAD_RADIUS = 0.065
HIP_HALF_WIDTH = 0.07
SHOULDER_HALF_WIDTH = 0.12
STANCE_HALF_WIDTH = 0.09  # feet apart a little wider than the hips at rest
LEG = 1.03 * HIP  # hip to ankle with the knee straight: a standing knee is a touch bent
HAND_DOWN = 0.42  # hand height with the arm hanging
CHEST = 0.70  # hands holding the ball
CHEST_REACH = 0.16  # ... this far in front of the chest
OVERHEAD = 1.12  # hands raised for a shot

# run cycle
RUN_SPEED = 14.0  # feet per second at which the stride is full
WALK_CYCLE = 0.55  # feet covered per full stride cycle, per foot of height, walking ...
RUN_CYCLE = 1.35  # ... and at a full run: faster is longer strides, not only quicker ones
LEG_SWING = 0.24  # foot travel either side of the hip at full stride
FOOT_LIFT = 0.10  # how high the swinging foot rises at full stride
ARM_SWING = 0.16  # hand travel either side of the shoulder at full stride
RUN_FOREARM = 0.10  # at a full run the hands ride this much higher (elbows bent)
LEAN = 0.06  # shoulders forward of the hips at full stride
TWIST = 0.25  # radians the shoulders turn against the hips at full stride

# crouch (at 1)
CROUCH_DROP = 0.14  # the hips sink this much
CROUCH_WIDEN = 0.07  # each foot moves this much further out
CROUCH_LEAN = 0.07  # the chest tips forward this much

DRIBBLE_SECONDS = 0.5  # one bounce: hand to floor and back
DRIBBLE_HAND = 0.40  # hand height while dribbling
DRIBBLE_AHEAD = 0.15  # at a full run the dribble is pushed this much further ahead

NO_LEAN = Point(0.0, 0.0)


class Arms(StrEnum):
    SWING = "swing"  # with the run cycle
    UP = "up"  # shooting
    CHEST = "chest"  # holding the ball
    DRIBBLE = "dribble"  # right hand low and out, the left swinging
    WIDE = "wide"  # a defender's stance


@dataclass(frozen=True)
class Joint:
    at: Point  # floor point under the joint
    z: float  # feet above the floor


@dataclass(frozen=True)
class Figure:
    """Every joint of a stick figure. `left` / `right` are the player's own sides."""

    head: Joint
    head_radius: float  # feet
    neck: Joint
    hips: Joint
    shoulders: tuple[Joint, Joint]  # left, right
    elbows: tuple[Joint, Joint]
    hands: tuple[Joint, Joint]
    hip_joints: tuple[Joint, Joint]
    knees: tuple[Joint, Joint]
    feet: tuple[Joint, Joint]
    ball: Joint  # where a ball held at his chest sits, whatever his arms are doing


def stride_amount(speed: float) -> float:
    """0 standing still .. 1 at a full run."""
    return min(max(speed / RUN_SPEED, 0.0), 1.0)


def cycle_length(height_ft: float, amount: float) -> float:
    """Feet covered per full stride cycle at stride `amount`."""
    return (WALK_CYCLE + (RUN_CYCLE - WALK_CYCLE) * amount) * height_ft


def phase_step(distance: float, height_ft: float, amount: float = 1.0) -> float:
    """Radians the stride phase advances for `distance` feet covered at stride `amount`."""
    return 2 * math.pi * distance / cycle_length(height_ft, amount)


def dribble_bounce(phase: float, hand: float) -> float:
    """Feet above the floor of a dribbled ball at dribble `phase` (radians): in the hand
    at whole turns, a sharp bounce off the floor half way."""
    return hand * abs(math.cos(phase / 2))


def dribble_height(seconds: float, hand: float) -> float:
    """The same bounce on the standing rhythm, `seconds` into the dribble."""
    return dribble_bounce(2 * math.pi * seconds / DRIBBLE_SECONDS, hand)


def _at(base: Point, forward: float, side: float, heading: float) -> Point:
    """`base` moved `forward` along `heading` and `side` to the left of it."""
    c, s = math.cos(heading), math.sin(heading)
    return Point(base.x + forward * c - side * s, base.y + forward * s + side * c)


def _mid(a: Joint, b: Joint) -> Joint:
    return Joint(Point((a.at.x + b.at.x) / 2, (a.at.y + b.at.y) / 2), (a.z + b.z) / 2)


def _bent(a: Joint, b: Joint, heading: float, forward: float, up: float = 0.0) -> Joint:
    """The middle joint of a limb from `a` to `b`, pushed `forward` along `heading`."""
    m = _mid(a, b)
    return Joint(_at(m.at, forward, 0.0, heading), m.z + up)


def knee(hip: Joint, foot: Joint, leg: float, toward: float) -> Joint:
    """The knee of a leg `leg` feet long (two equal bones) from `hip` to `foot`, bent out
    toward heading `toward`: the closer the foot to the hip, the further it sticks out."""
    gap = math.dist((hip.at.x, hip.at.y, hip.z), (foot.at.x, foot.at.y, foot.z))
    out = math.sqrt(max(0.0, (leg / 2) ** 2 - (gap / 2) ** 2))
    return _bent(hip, foot, toward, out)


def _knee_heading(heading: float, move_heading: float, amount: float) -> float:
    """Knees point where he faces when set, where he runs when running."""
    x = amount * math.cos(move_heading) + (1 - amount) * math.cos(heading)
    y = amount * math.sin(move_heading) + (1 - amount) * math.sin(heading)
    return math.atan2(y, x) if math.hypot(x, y) > 1e-6 else heading


def figure(floor: Point, heading: float, move_heading: float, height_ft: float,
           phase: float, amount: float, lift: float = 0.0, arms: Arms = Arms.SWING,
           crouch: float = 0.0, lean: Point = NO_LEAN) -> Figure:
    """The joints of a figure standing on `floor`, facing `heading`, moving along
    `move_heading` at stride `amount` (0..1) and stride `phase` (radians), lifted `lift`
    feet off the floor (a jump), sunk into a `crouch` (0..1), chest tipped by `lean`
    (feet, on top of the lean of running)."""
    h = height_ft
    bob = 0.015 * h * amount * abs(math.cos(phase))  # down on each footfall
    drop = CROUCH_DROP * h * crouch + bob
    hip_z = HIP * h + lift - drop
    hips = Joint(floor, hip_z)
    torso_top = _at(_at(floor, LEAN * h * amount, 0.0, move_heading),
                    CROUCH_LEAN * h * crouch, 0.0, heading)
    torso_top = Point(torso_top.x + lean.x, torso_top.y + lean.y)
    neck = Joint(torso_top, NECK * h + lift - drop)
    head = Joint(_at(torso_top, 0.01 * h, 0.0, heading), HEAD_CENTRE * h + lift - drop)

    swing = math.sin(phase)
    knees_to = _knee_heading(heading, move_heading, amount)
    hip_joints, knees, feet = [], [], []
    for side, sign in ((1.0, 1.0), (-1.0, -1.0)):  # left leg in phase, right opposite
        hip = Joint(_at(floor, 0.0, side * HIP_HALF_WIDTH * h, heading), hip_z)
        reach = sign * swing * LEG_SWING * h * amount
        up = max(0.0, sign * math.cos(phase)) * FOOT_LIFT * h * amount  # the forward foot
        width = (STANCE_HALF_WIDTH + CROUCH_WIDEN * crouch) * h
        foot = Joint(_at(_at(floor, 0.0, side * width, heading), reach, 0.0, move_heading),
                     lift + up)
        hip_joints.append(hip)
        feet.append(foot)
        knees.append(knee(hip, foot, LEG * h, knees_to))

    shoulder_turn = heading - TWIST * swing * amount  # against the hips, with the arms
    shoulders, elbows, hands = [], [], []
    for i, side in enumerate((1.0, -1.0)):
        shoulder = Joint(_at(torso_top, 0.0, side * SHOULDER_HALF_WIDTH * h, shoulder_turn),
                         SHOULDER * h + lift - drop)
        hand = _hand(arms, i, torso_top, side, heading, move_heading, h, lift - drop, swing,
                     amount)
        shoulders.append(shoulder)
        hands.append(hand)
        back = -(0.04 + 0.06 * amount) * h if arms in (Arms.SWING, Arms.DRIBBLE) else -0.04 * h
        elbows.append(_bent(shoulder, hand, heading, back, 0.0 if arms is not Arms.UP else 0.05 * h))
    return Figure(head=head, head_radius=HEAD_RADIUS * h, neck=neck, hips=hips,
                  shoulders=tuple(shoulders), elbows=tuple(elbows), hands=tuple(hands),
                  hip_joints=tuple(hip_joints), knees=tuple(knees), feet=tuple(feet),
                  ball=Joint(_at(torso_top, CHEST_REACH * h, 0.0, heading), CHEST * h + lift - drop))


def _hand(arms: Arms, i: int, torso_top: Point, side: float, heading: float,
          move_heading: float, h: float, rise: float, swing: float, amount: float) -> Joint:
    """Where hand `i` (0 left, 1 right) is for this arm pose; `rise` is how far the
    shoulders are above where they stand (a jump, less a crouch)."""
    if arms is Arms.UP:
        return Joint(_at(torso_top, 0.08 * h, side * 0.06 * h, heading), OVERHEAD * h + rise)
    if arms is Arms.CHEST:
        return Joint(_at(torso_top, CHEST_REACH * h, side * 0.06 * h, heading), CHEST * h + rise)
    if arms is Arms.WIDE:
        return Joint(_at(torso_top, 0.08 * h, side * 0.30 * h, heading), 0.55 * h + rise)
    if arms is Arms.DRIBBLE and i == 1:
        at = _at(dribble_point(torso_top, heading, h), DRIBBLE_AHEAD * h * amount, 0.0, move_heading)
        return Joint(at, DRIBBLE_HAND * h + rise)
    # swinging: opposite the leg on the same side (the left arm with the right leg)
    reach = (-1.0 if i == 0 else 1.0) * swing * ARM_SWING * h * amount
    return Joint(_at(torso_top, reach, side * (SHOULDER_HALF_WIDTH + 0.03) * h, heading),
                 (HAND_DOWN + RUN_FOREARM * amount) * h + rise + abs(reach) * 0.3)


def raise_arms(chest: Figure, up: Figure, t: float) -> Figure:
    """`chest` with its elbows and hands `t` (0..1) of the way to `up`'s: a set shot
    carrying the ball from the chest over the head (the two figures alike but the arms)."""

    def toward(a: Joint, b: Joint) -> Joint:
        return Joint(Point(a.at.x + (b.at.x - a.at.x) * t, a.at.y + (b.at.y - a.at.y) * t),
                     a.z + (b.z - a.z) * t)

    return replace(chest, elbows=tuple(map(toward, chest.elbows, up.elbows)),
                   hands=tuple(map(toward, chest.hands, up.hands)))


def dribble_point(floor: Point, heading: float, height_ft: float) -> Point:
    """Floor point of the dribble: in front of the right hip."""
    return _at(floor, 0.15 * height_ft, -0.2 * height_ft, heading)
