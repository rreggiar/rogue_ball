"""Timeouts (NBA rule 5, section VI; official.nba.com).

How many: TIMEOUTS charged timeouts a team in regulation, no more than FOURTH_PERIOD in the
4th period and no more than LATE of them after the 3:00 mark of the 4th (VI.1; the NBA
says after the later of that mark and the second mandatory timeout: the sim has no
mandatory, television, timeouts); OVERTIME in each overtime, unused ones not carried over
(VI.2). The counts are the NBA's; the 3:00 mark scales with the quarter's length, as
every late-game window does (`periods.late_seconds`; user, 2026-12-28): 0:30 of a
two-minute quarter. `timeouts_left`.

When: a request is granted with the ball dead, by either team, or with the ball live in
control of a player of the team asking (VI.4): in the sim, held by one of its men and
not in his shot (`can_call`). The game clock stops (sim/periods.py, WHISTLES). A request
past the limit is not granted (`CommandRejected`); the NBA grants it and charges a
technical foul (VI.11), a punishment no coach seeks on purpose.

Where it is thrown in: a timeout called with the ball live puts it out on the sideline
nearest where play stopped (section VII.4), the shot clock held at what was left (VI.7:
the game and shot clocks stay as they were); one called with the ball dead keeps the
spot, and the five-second count starts over when the ball is handed to the inbounder.
In the last two minutes of the 4th and of overtime (scaled: `periods.late_in_game`), a
team charged a timeout with the ball out of bounds in its backcourt, or holding it there
not yet advanced (a rebound, a steal), may instead throw it in from the 28-ft hash in its frontcourt (VI.7, `advance`;
`can_advance`); from there it may go anywhere (rule 8-III.5, sim/bounds.py). The sim
reads "not yet advanced" as no frontcourt status this possession.

During a timeout the players do not walk off: the next throw-in's men go to their spots
as after any whistle, with the game clock stopped. The app pauses on the call so the
user can make his calls (app.py); the sim does not wait.
"""

import logging

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import CallTimeout
from rogue_ball.sim.events import CommandRejected, Event, TimeoutCalled
from rogue_ball.sim.inbound import hash_spot, inbound_pair, sideline_spot
from rogue_ball.sim.periods import PERIODS, late_in_game, late_seconds
from rogue_ball.sim.shot_clock import remaining
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallFreeThrow,
    BallHeld,
    BallOut,
    GameState,
    Team,
    ball_position,
)

log = logging.getLogger(__name__)

TIMEOUTS = 7  # a team's charged timeouts in regulation (rule 5-VI.1)
FOURTH_PERIOD = 4  # no more than this many in the 4th period
LATE = 2  # and no more than this many after LATE_SECONDS left in the 4th
LATE_SECONDS = 180.0  # the NBA's 3:00 mark, scaled by `late_seconds`
OVERTIME = 2  # a team's timeouts in each overtime (rule 5-VI.2)
DEAD = (BallDead, BallOut, BallAtLine, BallFreeThrow)


def timeouts_left(state: GameState, team: Team, tick_hz: int) -> int:
    """Charged timeouts `team` may still call in this period (none without a game clock)."""
    game = state.game
    if game is None or game.final:
        return 0
    taken = state.timeouts[team]
    if game.period > PERIODS:
        return max(0, OVERTIME - sum(1 for period, _ in taken if period == game.period))
    left = TIMEOUTS - sum(1 for period, _ in taken if period <= PERIODS)
    if game.period == PERIODS:
        fourth = [at for period, at in taken if period == PERIODS]
        left = min(left, FOURTH_PERIOD - len(fourth))
        mark = late_seconds(LATE_SECONDS) * tick_hz
        if game.left <= mark:
            left = min(left, LATE - sum(1 for at in fourth if at <= mark))
    return max(0, left)


def can_call(state: GameState, team: Team, tick_hz: int) -> bool:
    """`team` has a timeout left and the referees would grant it now (rule 5-VI.4)."""
    if timeouts_left(state, team, tick_hz) == 0:
        return False
    ball = state.ball
    if isinstance(ball, DEAD):
        return True
    return isinstance(ball, BallHeld) and state.player(ball.holder).team is team \
        and ball.shot_at is None


def can_advance(state: GameState, team: Team, tick_hz: int) -> bool:
    """A timeout `team` called now could move its throw-in up to the 28-ft hash (rule
    5-VI.7): the last two minutes of the 4th or overtime, `team` has the ball, and it is
    out of bounds in its backcourt or held there not yet advanced."""
    if not can_call(state, team, tick_hz) or team is not state.offense \
            or not late_in_game(state.game, tick_hz):
        return False
    ball = state.ball
    if isinstance(ball, BallDead | BallOut):
        return _in_backcourt(state, ball.spot)
    if isinstance(ball, BallHeld):
        return state.frontcourt != state.possession \
            and _in_backcourt(state, state.player(ball.holder).position)
    return False


def _in_backcourt(state: GameState, at: Point) -> bool:
    toward = -1.0 if state.basket.x < court.HALF_LENGTH else 1.0
    return (at.x - court.HALF_LENGTH) * toward < 0.0


def apply_timeout_call(state: GameState, cmd: CallTimeout,
                       tick_hz: int) -> tuple[GameState, Event]:
    """Grant and charge the timeout, and set up the throw-in that follows it."""
    if not can_call(state, cmd.team, tick_hz):
        why = "no timeouts left" if timeouts_left(state, cmd.team, tick_hz) == 0 \
            else "the ball is live and not in your hands"
        return state, CommandRejected(state.tick, repr(cmd), why)
    advance = cmd.advance and can_advance(state, cmd.team, tick_hz)
    if isinstance(state.ball, BallHeld):
        state = _stop_play(state, tick_hz)
    elif isinstance(state.ball, BallDead | BallOut):
        state = _hand_it_over(state, state.ball.spot)
    if advance:
        state = _hand_it_over(state, hash_spot(state.basket, state.ball.spot))
    game = state.game
    state = replace(state, timeouts=state.timeouts.charge(cmd.team, game.period, game.left))
    left = timeouts_left(state, cmd.team, tick_hz)
    log.debug("tick %d timeout %s%s, %d left", state.tick, cmd.team,
              " (advance)" if advance else "", left)
    return state, TimeoutCalled(state.tick, str(cmd.team), advance, left)


def _stop_play(state: GameState, tick_hz: int) -> GameState:
    """A timeout with the ball live: dead where it is, the offense throwing it in from the
    sideline nearest it (rule 5-VII.4) with its shot clock as it was (5-VI.7)."""
    at = ball_position(state)
    held = remaining(state, tick_hz)
    state = _hand_it_over(state, sideline_spot(at))
    return replace(state, shot_clock_ends=None, shot_clock_next=held, play=None,
                   helping=None, trapping=None)


def _hand_it_over(state: GameState, spot: Point) -> GameState:
    """The offense's inbounder (its inbound call, else the man nearest `spot`) goes to the
    line there, where the referee hands him the ball at `spot`: the five-second count
    starts over once he is out at it."""
    inbounder, receiver = inbound_pair(state, state.offense, spot)
    line = court.keep_inside(spot, 0.0)
    ball = BallDead(line, line, state.tick, state.tick + 1, inbounder.id, receiver.id, spot,
                    handed=True)
    return replace(state, ball=ball)
