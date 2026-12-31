"""The referees as drawn: where each stands this frame, and the signals of a call.

Pure: no pygame. The crew's spots come from the sim (GameState.crew, sim/referees.py); the
renderer smooths them like players and poses the calling ref through his signals.

A call is a short sequence of poses, CALL_SECONDS in all, that never holds up play:

- a foul: the whistle (hand to mouth, the other arm up), a fist raised, then the arm
  chopped down toward the spot (a shooting foul);
- three seconds (either end): the whistle with an open hand raised, then the arm held
  out level toward the lane;
- out of bounds or backcourt: the whistle, then the arm pointed level the way the ball
  goes: toward the basket of the team that now has it.

The calling ref is the event's `ref` where the sim names one; otherwise (fouls and line
violations the crew does not judge yet) the ref nearest the spot. A missed call
(`CallMissed`) shows nothing.
"""

import math
from dataclasses import dataclass, replace
from enum import StrEnum

from rogue_ball.court import Point
from rogue_ball.render.figure import Figure, Joint
from rogue_ball.sim.events import (
    Backcourt,
    Charge,
    DefensiveThreeSeconds,
    Event,
    OutOfBounds,
    ShootingFoul,
    TeamRebound,
    ThreeSeconds,
)
from rogue_ball.sim.setup import BASKETS
from rogue_ball.sim.state import Crew, GameState, Ref, Team

REF_HEIGHT = 6.0  # feet
WHISTLE_SECONDS = 0.4
SIGNAL_SECONDS = 0.9  # each signal after the whistle is held this long
ARM = 0.42  # shoulder to hand, a straight arm, per foot of height


class Signal(StrEnum):
    WHISTLE = "whistle"  # hand to mouth, the other arm up
    FIST = "fist"  # a foul: fist straight up
    CHOP = "chop"  # a shooting foul: arm down toward the spot
    LEVEL = "level"  # arm out level toward `toward`: three seconds, or the way the ball goes


@dataclass(frozen=True)
class Call:
    ref: str
    signals: tuple[Signal, ...]
    label: str
    start: float  # visual tick the whistle blew
    toward: Point  # the floor point his signals point at


def call_seconds(call: Call) -> float:
    return WHISTLE_SECONDS + SIGNAL_SECONDS * (len(call.signals) - 1)


def signal_at(call: Call, seconds: float) -> Signal | None:
    """The pose `seconds` after the whistle; None once the call is over."""
    if seconds < 0 or seconds >= call_seconds(call):
        return None
    if seconds < WHISTLE_SECONDS:
        return call.signals[0]
    return call.signals[1 + int((seconds - WHISTLE_SECONDS) // SIGNAL_SECONDS)]


def _who(name: str) -> str:
    return name.replace("-", " ").upper()  # "away-3" -> "AWAY 3"


def _nearest(crew: Crew, at: Point) -> Ref:
    return min(crew.refs, key=lambda r: r.position.distance_to(at))


def call_for(event: Event, state: GameState, start: float) -> Call | None:
    """The call `event` shows, or None for an event no ref signals."""
    if state.crew is None:
        return None
    match event:
        case ThreeSeconds() | DefensiveThreeSeconds():
            label = "DEFENSIVE THREE SECONDS" if isinstance(event, DefensiveThreeSeconds) \
                else "THREE SECONDS"
            spot = _spot(event, state, event.player)
            signals = (Signal.WHISTLE, Signal.LEVEL)
            label = f"{label}  {_who(event.player)}"
        case ShootingFoul():
            spot = _spot(event, state, event.defender)
            signals = (Signal.WHISTLE, Signal.FIST, Signal.CHOP)
            label = f"SHOOTING FOUL  {_who(event.defender)}"
        case Charge():
            spot = _spot(event, state, event.holder)
            signals = (Signal.WHISTLE, Signal.FIST)
            label = f"CHARGE  {_who(event.holder)}"
        case OutOfBounds() | Backcourt():
            spot = state.player(event.player).position
            ref = _nearest(state.crew, spot)
            basket = BASKETS[Team(event.team).opponent]  # where the ball goes now
            name = "OUT OF BOUNDS" if isinstance(event, OutOfBounds) else "BACKCOURT"
            return Call(ref.id, (Signal.WHISTLE, Signal.LEVEL), name, start,
                        Point(basket.x, ref.position.y))
        case TeamRebound():
            spot = Point(event.x, event.y)
            ref = _nearest(state.crew, spot)
            return Call(ref.id, (Signal.WHISTLE, Signal.LEVEL), "OUT OF BOUNDS", start,
                        Point(BASKETS[Team(event.team)].x, ref.position.y))
        case _:
            return None
    ref = getattr(event, "ref", None) or _nearest(state.crew, spot).id
    return Call(ref, signals, label, start, spot)


def _spot(event: Event, state: GameState, player: str) -> Point:
    x, y = getattr(event, "x", None), getattr(event, "y", None)
    return Point(x, y) if x is not None and y is not None else state.player(player).position


def signal_arms(fig: Figure, signal: Signal | None, toward: Point, height: float) -> Figure:
    """`fig` with straight arms posed for `signal` (the right arm signals, the left helps);
    unchanged for None."""
    if signal is None:
        return fig
    left, right = fig.shoulders
    arm = ARM * height
    if signal is Signal.WHISTLE:
        mouth = Joint(_ahead(fig.head.at, fig.neck.at, 0.06 * height), fig.head.z - 0.05 * height)
        hands = (_up(left, arm), mouth)
    elif signal is Signal.FIST:
        hands = (fig.hands[0], _up(right, arm))
    elif signal is Signal.CHOP:
        hands = (fig.hands[0], _reach(right, toward, arm, -0.5))
    else:
        hands = (fig.hands[0], _reach(right, toward, arm, 0.0))
    elbows = tuple(_mid(s, h) for s, h in zip(fig.shoulders, hands, strict=True))
    return replace(fig, hands=hands, elbows=elbows)


def _mid(a: Joint, b: Joint) -> Joint:
    return Joint(Point((a.at.x + b.at.x) / 2, (a.at.y + b.at.y) / 2), (a.z + b.z) / 2)


def _up(shoulder: Joint, arm: float) -> Joint:
    return Joint(shoulder.at, shoulder.z + arm)


def _ahead(at: Point, back: Point, feet: float) -> Point:
    """`at` moved `feet` further from `back` (the head forward of the neck), or `at`."""
    d = at.distance_to(back)
    if d < 1e-6:
        return at
    return Point(at.x + (at.x - back.x) * feet / d, at.y + (at.y - back.y) * feet / d)


def _reach(shoulder: Joint, toward: Point, arm: float, slope: float) -> Joint:
    """A straight arm from `shoulder` toward the floor point `toward`, `slope` (-1 down ..
    0 level) below the horizontal, as a share of a right angle."""
    angle = math.atan2(toward.y - shoulder.at.y, toward.x - shoulder.at.x)
    tilt = slope * math.pi / 2
    out = arm * math.cos(tilt)
    return Joint(Point(shoulder.at.x + out * math.cos(angle), shoulder.at.y + out * math.sin(angle)),
                 shoulder.z + arm * math.sin(tilt))


def ref_floor(prev: Crew | None, cur: Crew, ref: Ref, alpha: float) -> Point:
    """Where `ref` stands this frame, between the last tick and this one."""
    was = next((r for r in prev.refs if r.id == ref.id), ref) if prev is not None else ref
    return Point(was.position.x + (ref.position.x - was.position.x) * alpha,
                 was.position.y + (ref.position.y - was.position.y) * alpha)
