"""Stick-figure geometry for a player: pure math, no pygame.

A figure is a set of joints in court feet plus a height above the floor, scaled by the
player's body height. The legs swing along the way he moves (so a defender sliding sideways
shuffles sideways), while the shoulders and head turn to his heading (so you can read where
he is looking). A run cycle comes from a stride phase the renderer advances with the
distance he covers; standing still is a relaxed idle stance. Poses on top of that: arms up
for a jump (shooter), both hands at the chest (ball picked up), the right hand low (a
dribble), arms out wide (a defender in his stance).
"""

import math
from dataclasses import dataclass
from enum import StrEnum

from rogue_ball.court import Point

# proportions, as shares of the body height
HIP = 0.52
SHOULDER = 0.80
NECK = 0.85
HEAD_CENTRE = 0.92
HEAD_RADIUS = 0.065
HIP_HALF_WIDTH = 0.07
SHOULDER_HALF_WIDTH = 0.12
STANCE_HALF_WIDTH = 0.09  # feet apart a little wider than the hips at rest
HAND_DOWN = 0.42  # hand height with the arm hanging
CHEST = 0.70  # hands holding the ball
CHEST_REACH = 0.16  # ... this far in front of the chest
OVERHEAD = 1.12  # hands raised for a shot

# run cycle
RUN_SPEED = 14.0  # feet per second at which the stride is full
CYCLE_FT_PER_HEIGHT = 1.1  # feet covered per full stride cycle, per foot of height
LEG_SWING = 0.24  # foot travel either side of the hip at full stride
FOOT_LIFT = 0.10  # how high the swinging foot rises at full stride
ARM_SWING = 0.16  # hand travel either side of the shoulder at full stride
KNEE_BEND = 0.05  # knees forward of the hip-foot line even at rest
LEAN = 0.06  # shoulders forward of the hips at full stride

DRIBBLE_SECONDS = 0.5  # one bounce: hand to floor and back
DRIBBLE_HAND = 0.40  # hand height while dribbling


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


def phase_step(distance: float, height_ft: float) -> float:
    """Radians the stride phase advances for `distance` feet covered."""
    return 2 * math.pi * distance / (CYCLE_FT_PER_HEIGHT * height_ft)


def dribble_height(seconds: float, hand: float) -> float:
    """Feet above the floor of a dribbled ball: in the hand at whole bounces, a sharp bounce
    off the floor half way."""
    return hand * abs(math.cos(math.pi * seconds / DRIBBLE_SECONDS))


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


def figure(floor: Point, heading: float, move_heading: float, height_ft: float,
           phase: float, amount: float, lift: float = 0.0, arms: Arms = Arms.SWING) -> Figure:
    """The joints of a figure standing on `floor`, facing `heading`, moving along
    `move_heading` at stride `amount` (0..1) and stride `phase` (radians), lifted `lift`
    feet off the floor (a jump)."""
    h = height_ft
    bob = 0.015 * h * amount * abs(math.cos(phase))  # down on each footfall
    hip_z = HIP * h + lift - bob
    hips = Joint(floor, hip_z)
    torso_top = _at(floor, LEAN * h * amount, 0.0, move_heading)
    neck = Joint(torso_top, NECK * h + lift - bob)
    head = Joint(_at(torso_top, 0.01 * h, 0.0, heading), HEAD_CENTRE * h + lift - bob)

    swing = math.sin(phase)
    lifting = max(0.0, math.cos(phase))  # the left foot travels forward (in the air)
    hip_joints, knees, feet = [], [], []
    for side, sign in ((1.0, 1.0), (-1.0, -1.0)):  # left leg in phase, right opposite
        hip = Joint(_at(floor, 0.0, side * HIP_HALF_WIDTH * h, heading), hip_z)
        reach = sign * swing * LEG_SWING * h * amount
        up = (lifting if sign > 0 else max(0.0, -math.cos(phase))) * FOOT_LIFT * h * amount
        foot = Joint(_at(_at(floor, 0.0, side * STANCE_HALF_WIDTH * h, heading), reach, 0.0,
                         move_heading), lift + up)
        hip_joints.append(hip)
        feet.append(foot)
        knees.append(_bent(hip, foot, move_heading, KNEE_BEND * h * (1.0 + amount)))

    shoulders, elbows, hands = [], [], []
    for i, side in enumerate((1.0, -1.0)):
        shoulder = Joint(_at(torso_top, 0.0, side * SHOULDER_HALF_WIDTH * h, heading),
                         SHOULDER * h + lift - bob)
        hand = _hand(arms, i, torso_top, side, heading, h, lift, swing, amount)
        shoulders.append(shoulder)
        hands.append(hand)
        elbows.append(_bent(shoulder, hand, heading, -0.04 * h, 0.0 if arms is not Arms.UP else 0.05 * h))
    return Figure(head=head, head_radius=HEAD_RADIUS * h, neck=neck, hips=hips,
                  shoulders=tuple(shoulders), elbows=tuple(elbows), hands=tuple(hands),
                  hip_joints=tuple(hip_joints), knees=tuple(knees), feet=tuple(feet),
                  ball=Joint(_at(torso_top, CHEST_REACH * h, 0.0, heading), CHEST * h + lift))


def _hand(arms: Arms, i: int, torso_top: Point, side: float, heading: float, h: float,
          lift: float, swing: float, amount: float) -> Joint:
    """Where hand `i` (0 left, 1 right) is for this arm pose."""
    if arms is Arms.UP:
        return Joint(_at(torso_top, 0.08 * h, side * 0.06 * h, heading), OVERHEAD * h + lift)
    if arms is Arms.CHEST:
        return Joint(_at(torso_top, CHEST_REACH * h, side * 0.06 * h, heading), CHEST * h + lift)
    if arms is Arms.WIDE:
        return Joint(_at(torso_top, 0.08 * h, side * 0.30 * h, heading), 0.55 * h + lift)
    if arms is Arms.DRIBBLE and i == 1:
        return Joint(dribble_point(torso_top, heading, h), DRIBBLE_HAND * h + lift)
    # swinging: opposite the leg on the same side (the left arm with the right leg)
    reach = (-1.0 if i == 0 else 1.0) * swing * ARM_SWING * h * amount
    return Joint(_at(torso_top, reach, side * (SHOULDER_HALF_WIDTH + 0.03) * h, heading),
                 HAND_DOWN * h + lift + abs(reach) * 0.3)


def dribble_point(floor: Point, heading: float, height_ft: float) -> Point:
    """Floor point of the dribble: in front of the right hip."""
    return _at(floor, 0.15 * height_ft, -0.2 * height_ft, heading)
