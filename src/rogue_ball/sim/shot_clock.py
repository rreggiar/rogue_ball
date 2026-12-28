"""The shot clock (NBA rule 7): the offense must get a shot up within SHOT_CLOCK_SECONDS of
having the ball, else it is a violation and the other team takes it out.

The clock is `GameState.shot_clock_ends`, the tick it runs out, or None while it is off.
It starts when a team first holds a live ball (the catch of a throw-in, a rebound, a
steal; rule 7-II.2, a throw-in starts it on the touch): SHOT_CLOCK_SECONDS on a change of
possession (7-IV.3.a), OREB_SECONDS when the offense keeps its own miss off the rim
(7-IV.4.a), or what `GameState.shot_clock_next` holds over a whistle that leaves the
offense the ball. It runs through passes and drives, keeps running while a shot is in the
air (a shot up before it runs out is good), and goes off when the ball comes off the rim,
goes through the net or goes dead. A ball that goes loose without touching the rim (a
pass nobody caught, a blocked shot, a ball stripped loose) does not touch it: the clock
runs on, and the offense coming up with it has only what is left (7-IV.4.a resets only off
the rim), a violation if nothing is; the defense coming up with it starts a new one.

A defensive whistle that leaves the offense the ball in its frontcourt (in the sim,
defensive three seconds) holds the clock at what was left, or OREB_SECONDS if that is more
(7-IV.5: "remain the same ... or reset to 14 seconds, whichever is greater"; `held_over`).

The clock is off when the game clock is shorter than the shot clock would show (7-II.9;
user, 2026-12-28, replacing an earlier off-under-24 simplification): a full 24 after a
change of possession with 20 left on the game clock does not start, but 14 after an
offensive rebound does, and runs.

On a violation the ball goes dead where it was held. The other team's man nearest it picks
it up and takes it out on the sideline nearest where play stopped (7-III), no nearer the
baseline than the free-throw line extended (sim/inbound.py, `sideline_spot`).
"""

import math

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import Event, PossessionStarted, ShotClockViolation
from rogue_ball.sim.handlers import receiver_for
from rogue_ball.sim.inbound import sideline_spot
from rogue_ball.sim.periods import game_seconds_left
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.state import BallDead, BallHeld, BallInFlight, BallLoose, BallShot, GameState

SHOT_CLOCK_SECONDS = 24.0
OREB_SECONDS = 14.0  # the clock after the offense rebounds its own miss, and the least it
# keeps over a defensive whistle in its frontcourt (NBA rule 7-IV.4, 7-IV.5)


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
    game = game_seconds_left(after, tick_hz)
    left = remaining(after, tick_hz)
    if game is not None and left is not None and game < left:
        return replace(after, shot_clock_ends=None, shot_clock_next=None), []
    if not isinstance(ball, BallHeld | BallInFlight):
        if isinstance(ball, BallShot) or _off_no_rim(ball):
            return after, []
        return replace(after, shot_clock_ends=None), []
    if after.shot_clock_ends is None:
        if not isinstance(ball, BallHeld):
            return after, []  # a throw-in in the air: the clock starts on the catch
        seconds = _starts_at(before, after)
        if game is not None and game < seconds:
            return replace(after, shot_clock_next=None), []  # the game clock runs out first
        return replace(after, shot_clock_ends=after.tick + math.ceil(seconds * tick_hz),
                       shot_clock_next=None), []
    if isinstance(ball, BallHeld) and after.tick >= after.shot_clock_ends:
        return violation(after)
    return after, []


def _off_no_rim(ball) -> bool:
    """A ball loose without having touched the rim: a pass nobody caught, a blocked shot,
    a strip."""
    return isinstance(ball, BallLoose) and (ball.race or ball.blocked_by is not None)


def _starts_at(before: GameState, after: GameState) -> float:
    """Seconds the clock starts with on this catch: what a whistle held over, OREB_SECONDS
    off the offense's own miss off the rim, else a full clock."""
    if after.shot_clock_next is not None:
        return after.shot_clock_next
    oreb = (isinstance(before.ball, BallLoose) and not _off_no_rim(before.ball)
            and before.possession == after.possession)
    return OREB_SECONDS if oreb else SHOT_CLOCK_SECONDS


def held_over(state: GameState, tick_hz: int) -> float:
    """What the offense keeps over a defensive whistle in its frontcourt: what was left, or
    OREB_SECONDS if that is more (NBA rule 7-IV.5)."""
    left = remaining(state, tick_hz)
    return max(OREB_SECONDS, SHOT_CLOCK_SECONDS if left is None else left)


def violation(state: GameState) -> tuple[GameState, list[Event]]:
    """Time ran out on `state.offense` holding the ball: the other team takes it out."""
    holder = state.player(state.ball.holder)
    called = ShotClockViolation(state.tick, str(state.offense), holder.id)
    spot = sideline_spot(holder.position, state.basket)  # rule 7-III
    state, started = dead_ball_turnover(state, holder.position, spot)
    return state, [called, started]


def dead_ball_turnover(state: GameState, at: Point,
                       spot: Point) -> tuple[GameState, PossessionStarted]:
    """A violation on `state.offense` with the ball at `at`: it goes dead there, and the
    other team's man nearest it picks it up and takes it out at `spot`, the throw-in spot
    the rule gives (sim/inbound.py), the referee handing it to him there (the five-second
    count starts at his spot)."""
    offense = state.offense.opponent
    inbounder = min(state.team(offense), key=lambda p: p.position.distance_to(at))
    to = receiver_for(state, offense, inbounder.id)
    state = change_possession(state, offense, inbounder.id)
    ball = BallDead(at, at, state.tick, state.tick + 1, inbounder.id, to, spot, handed=True)
    state = replace(state, ball=ball, shot_clock_ends=None)
    return state, PossessionStarted(state.tick, str(offense), state.possession)


def dead_ball_kept(state: GameState, at: Point, spot: Point, clock: float | None) -> GameState:
    """The ball is dead at `at` and the offense keeps it: its man nearest it takes it out at
    `spot`, the throw-in spot the rule gives (sim/inbound.py), the shot clock starting on
    the catch with `clock` seconds (`held_over` after a defensive whistle, what was left
    after a ball out off the defense), or a full one if None."""
    offense = state.offense
    inbounder = min(state.team(offense), key=lambda p: p.position.distance_to(at))
    ball = BallDead(at, at, state.tick, state.tick + 1, inbounder.id,
                    receiver_for(state, offense, inbounder.id), spot)
    return replace(state, ball=ball, play=None, shot_clock_ends=None, shot_clock_next=clock)
