"""The shot clock: the offense must get a shot up within SHOT_CLOCK_SECONDS of having the
ball, else it is a violation and the other team takes it out.

The clock is `GameState.shot_clock_ends`, the tick it runs out, or None while it is off.
It starts when a team first holds a live ball (the catch of a throw-in, a rebound, a
steal): SHOT_CLOCK_SECONDS, or OREB_SECONDS when the offense keeps it off its own miss.
It runs through passes and drives, keeps running while a shot is in the air (a shot up
before it runs out is good), and goes off when the ball comes off the rim, goes through
the net or goes dead.

On a violation the ball goes dead where it was held. The other team's man nearest it picks
it up and takes it out under the rim the violating offense was attacking (sim/inbound.py),
as after a make.
"""

import math

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import Event, PossessionStarted, ShotClockViolation
from rogue_ball.sim.handlers import receiver_for
from rogue_ball.sim.inbound import inbound_spot
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.state import BallDead, BallHeld, BallInFlight, BallLoose, BallShot, GameState

SHOT_CLOCK_SECONDS = 24.0
OREB_SECONDS = 14.0  # the clock after the offense rebounds its own miss


def remaining(state: GameState, tick_hz: int) -> float | None:
    """Seconds left on the shot clock, or None while it is off."""
    if state.shot_clock_ends is None:
        return None
    return max(0.0, (state.shot_clock_ends - state.tick) / tick_hz)


def run_shot_clock(before: GameState, after: GameState,
                   tick_hz: int) -> tuple[GameState, list[Event]]:
    """Advance the clock over one step from `before` to `after`: start it, turn it off, or
    call the violation once it has run out with the ball held."""
    ball = after.ball
    if not isinstance(ball, BallHeld | BallInFlight):
        return (after if isinstance(ball, BallShot) else replace(after, shot_clock_ends=None)), []
    if after.shot_clock_ends is None:
        if not isinstance(ball, BallHeld):
            return after, []  # a throw-in in the air: the clock starts on the catch
        oreb = isinstance(before.ball, BallLoose) and before.possession == after.possession
        seconds = OREB_SECONDS if oreb else SHOT_CLOCK_SECONDS
        return replace(after, shot_clock_ends=after.tick + math.ceil(seconds * tick_hz)), []
    if isinstance(ball, BallHeld) and after.tick >= after.shot_clock_ends:
        return violation(after)
    return after, []


def violation(state: GameState) -> tuple[GameState, list[Event]]:
    """Time ran out on `state.offense` holding the ball: the other team takes it out."""
    holder = state.player(state.ball.holder)
    called = ShotClockViolation(state.tick, str(state.offense), holder.id)
    state, started = dead_ball_turnover(state, holder.position)
    return state, [called, started]


def dead_ball_turnover(state: GameState, at: Point) -> tuple[GameState, PossessionStarted]:
    """A violation on `state.offense` with the ball at `at`: it goes dead there, and the
    other team's man nearest it takes it out under the rim the offense was attacking,
    the referee handing it to him there (the five-second count starts at his spot)."""
    rim, offense = state.basket, state.offense.opponent
    inbounder = min(state.team(offense), key=lambda p: p.position.distance_to(at))
    to = receiver_for(state, offense, inbounder.id)
    side = 1.0 if at.y >= rim.y else -1.0
    state = change_possession(state, offense, inbounder.id)
    ball = BallDead(at, at, state.tick, state.tick + 1, inbounder.id, to, inbound_spot(rim, side),
                    handed=True)
    state = replace(state, ball=ball, shot_clock_ends=None)
    return state, PossessionStarted(state.tick, str(offense), state.possession)
