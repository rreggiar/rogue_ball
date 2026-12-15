"""Breaks: getting the ball up the floor after it changes hands.

Outlet. While a teammate holds the ball in the backcourt in transition (a defensive
rebounder, say), the 1 releases to the outlet spot: the free-throw line extended on the
ball's side, near the sideline, at the end where the ball is. Once he has the ball, or the
ball is over half court, he heads for his alignment spot. If the 1 rebounds, he brings it
up himself. The outlet pass is the holder's decision (a `Pass` like any other).

The outlet man is the 1 for now; it will be tunable and assignable by player aptitude.
"""

from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.possession import in_frontcourt, spot_for
from rogue_ball.sim.setup import BASKETS
from rogue_ball.sim.state import BallHeld, GameState, Team

OUTLET_FROM_SIDELINE = 4.0  # feet in from the sideline


def outlet_man(team: Team) -> str:
    return f"{team}-1"


def outlet_spot(state: GameState, side_y: float) -> Point:
    """The outlet spot at the offense's backcourt end, on the side of `side_y`."""
    rim = BASKETS[state.offense.opponent]  # the end the offense is coming from
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    baseline = rim.x - court.RIM_FROM_BASELINE * toward_center
    x = baseline + court.FREE_THROW_LINE_FROM_BASELINE * toward_center
    near = side_y < court.WIDTH / 2
    y = OUTLET_FROM_SIDELINE if near else court.WIDTH - OUTLET_FROM_SIDELINE
    return Point(x, y)


def wants_outlet(state: GameState) -> bool:
    """A teammate of the outlet man holds the ball in the backcourt, in transition."""
    ball = state.ball
    if not (state.transition and isinstance(ball, BallHeld)):
        return False
    holder = state.player(ball.holder)
    return holder.id != outlet_man(state.offense) and not in_frontcourt(state, holder)


def outlet_targets(state: GameState) -> GameState:
    """The outlet man goes to the outlet spot while the outlet is on, else (if he was
    there for it) on to his alignment spot. A running play leaves him alone."""
    if state.play is not None:
        return state
    man = state.player(outlet_man(state.offense))
    if wants_outlet(state):
        target = outlet_spot(state, state.player(state.ball.holder).position.y)
    elif man.target in (outlet_spot(state, 0.0), outlet_spot(state, court.WIDTH)):
        target = spot_for(state, man)
    else:
        return state
    if target == man.target:
        return state
    return replace(state, players=tuple(replace(p, target=target) if p.id == man.id else p
                                        for p in state.players))
