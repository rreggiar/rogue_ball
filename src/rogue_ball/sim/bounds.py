"""The lines: out of bounds (NBA rule 8) and the backcourt (NBA rule 10, section VIII).

Out of bounds: the lines are out. A holder with a foot on or over a sideline or baseline
(his centre within court.FOOT of it, or past it) is out of bounds with the ball: a
turnover (OutOfBounds), the ball dead where he stands (sim/shot_clock.py,
`dead_ball_turnover`). A pass caught by a man standing out is the same call. The
inbounder taking the ball out is not holding it (BallDead, BallOut). Players mind the
lines as they move (sim/movement.py), so the call comes from a bump (contact.py) or a
holder steered out by the user.

Backcourt: once the offense has the ball in its frontcourt (its holder with both feet
past the half-court line: his centre more than FOOT past it), it may not have it in its
backcourt again: a holder with a foot on the line or behind it, dribbling back or
catching a pass there, turns it over (Backcourt). The status holds while the offense
holds or passes the ball (`GameState.frontcourt`, the possession that has it); a shot,
a loose ball or a dead one ends it. The NBA also keeps it through a deflection by the
offense; the sim does not track touches, so a loose ball always ends it.

A loose pass (sim/passing.py) that rolls over a line is out off the passing team: the
same turnover, charged to the passer.

The other team throws it in: out of bounds, from the line nearest where it went out (rule
10-I); a backcourt violation, from the midcourt line (10-IX), and that throw-in must go
into the frontcourt. Any throw-in from the frontcourt or the midcourt line gives the
offense its frontcourt status at once (8-III.5: it may not be thrown into the backcourt),
except in the last two minutes of the 4th and of overtime (scaled to the quarter), when
it may go anywhere (sim/periods.py, `late_in_game`). There is no eight-second count.
"""

import logging

from rogue_ball import court
from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import Backcourt, Event, OutOfBounds
from rogue_ball.sim.inbound import midcourt_spot, nearest_line_spot
from rogue_ball.sim.periods import late_in_game
from rogue_ball.sim.shot_clock import dead_ball_turnover
from rogue_ball.sim.state import (
    BallHeld,
    BallInFlight,
    BallLoose,
    BallOut,
    GameState,
    ball_position,
)

log = logging.getLogger(__name__)


def past_half(state: GameState, x: float) -> float:
    """Feet `x` lies past the half-court line into the offense's frontcourt (negative:
    in its backcourt)."""
    toward = -1.0 if state.basket.x < court.HALF_LENGTH else 1.0
    return (x - court.HALF_LENGTH) * toward


def in_backcourt(state: GameState, x: float) -> bool:
    """A man whose centre is at `x` has a foot on the half-court line or behind it."""
    return past_half(state, x) <= court.FOOT


def has_frontcourt(state: GameState) -> bool:
    """The offense has had the ball in its frontcourt this possession."""
    return state.frontcourt == state.possession


def _status(state: GameState, tick_hz: int) -> GameState:
    """Frontcourt status: gained by a holder with both feet in the frontcourt, or by an
    inbounder out at a spot level with the frontcourt or the midcourt line (rule 8-III.5:
    that throw-in may not go into the backcourt; not in the last two minutes), kept while
    the offense holds or passes the ball, lost to anything else."""
    ball = state.ball
    if isinstance(ball, BallOut):
        late = state.game is not None and late_in_game(state.game, tick_hz)
        if not late and past_half(state, ball.spot.x) >= 0.0:
            return _with_frontcourt(state, state.possession)
        return _with_frontcourt(state, None)
    if isinstance(ball, BallHeld):
        holder = state.player(ball.holder)
        if holder.team is state.offense and past_half(state, holder.position.x) > court.FOOT:
            return _with_frontcourt(state, state.possession)
        return state
    if isinstance(ball, BallInFlight) and state.player(ball.passer).team is state.offense:
        return state
    return _with_frontcourt(state, None)


def _with_frontcourt(state: GameState, possession: int | None) -> GameState:
    return state if state.frontcourt == possession else replace(state, frontcourt=possession)


def call_the_lines(state: GameState, tick_hz: int) -> tuple[GameState, list[Event]]:
    """Call a holder out of bounds, or back in the backcourt, or a loose pass rolled out;
    keep frontcourt status."""
    ball = state.ball
    if isinstance(ball, BallLoose) and ball.passed_by is not None and ball.path is None:
        at = ball_position(state)  # on a path it is out where it touches (sim/rebounding.py)
        if court.out_of_bounds(at):
            log.debug("tick %d loose pass from %s out at (%.1f, %.1f)", state.tick,
                      ball.passed_by, at.x, at.y)
            called = OutOfBounds(state.tick, str(state.offense), ball.passed_by)
            at = court.keep_inside(at, court.FOOT)
            state, started = dead_ball_turnover(state, at, nearest_line_spot(at))
            return _with_frontcourt(state, None), [called, started]
    if isinstance(ball, BallHeld):
        holder = state.player(ball.holder)
        called: Event | None = None
        if court.out_of_bounds(holder.position):
            called = OutOfBounds(state.tick, str(state.offense), holder.id)
        elif has_frontcourt(state) and in_backcourt(state, holder.position.x):
            called = Backcourt(state.tick, str(state.offense), holder.id)
        if called is not None:
            log.debug("tick %d %s on %s at (%.1f, %.1f)", state.tick, called.kind, holder.id,
                      holder.position.x, holder.position.y)
            at = holder.position
            spot = midcourt_spot(at) if called.kind == "Backcourt" else nearest_line_spot(at)
            state, started = dead_ball_turnover(state, at, spot)
            return _with_frontcourt(state, None), [called, started]
    return _status(state, tick_hz), []
