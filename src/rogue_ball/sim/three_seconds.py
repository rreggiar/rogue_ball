"""Offensive three seconds (NBA rule 10, section VII): no offensive player may stay in the
lane more than THREE_SECONDS while his team controls the ball in its frontcourt.

His count runs while he stands in the lane (`in_lane`) and his team has the ball held or
passed in its frontcourt (`Player.in_lane_since`). It starts over when he steps out, and
for everyone when a shot goes up or the ball goes loose, dead or over. A man gathering his
shot when the count runs out is in the act of shooting: no call. Otherwise it is a
turnover, the ball dead where it is (sim/shot_clock.py, `dead_ball_turnover`).

Players keep the count themselves. Off the ball, a man in the lane for `clear_after`
seconds gets out of it (`clear_the_lane`): CLEAR_AFTER for an average player, sooner the
more disciplined he is (discipline, CLEAR_K: x1.28 to x0.82). With the ball, the same
count is the holder's to act on: the computer's (sim/autopilot.py) moves it on then,
shoot or pass, as off a dead dribble; the user's is up to the user.
"""

import logging
import math
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.events import Event, ThreeSeconds
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.shot_clock import dead_ball_turnover
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Player, ball_position

log = logging.getLogger(__name__)

THREE_SECONDS = 3.0
CLEAR_AFTER = 1.0  # seconds in the lane after which an average man gets out: stepping out
# of a paint packed with help takes him ~2 s (5.5 ft/s mean, 2026-12-17). 1.5 called 0.78 a
# team per 12 min, 1.0 0.36, 0.5 0.29 (NBA 2019-22: 0.06-0.09 per 48)
CLEAR_K = 0.5  # discipline: clear_after = CLEAR_AFTER / tilt(discipline, CLEAR_K)
STEP_OUT = 1.5  # feet past the lane line he steps out to


def in_lane(state: GameState, at: Point) -> bool:
    """Inside the lane at the offense's end: 16 ft wide, baseline to the free-throw line."""
    baseline = 0.0 if state.basket.x < court.HALF_LENGTH else court.LENGTH
    return (abs(at.x - baseline) < court.FREE_THROW_LINE_FROM_BASELINE
            and abs(at.y - state.basket.y) < court.LANE_WIDTH / 2)


def _controlled(state: GameState) -> bool:
    """The offense has the ball held, or passed, in its frontcourt (not a throw-in)."""
    ball = state.ball
    if not isinstance(ball, BallHeld | BallInFlight):
        return False
    if isinstance(ball, BallInFlight) and state.player(ball.passer).team is not state.offense:
        return False
    return (ball_position(state).x < court.HALF_LENGTH) == (state.basket.x < court.HALF_LENGTH)


def lane_seconds(state: GameState, p: Player, tick_hz: int) -> float:
    """How long his count has run (0: not counting)."""
    return 0.0 if p.in_lane_since is None else (state.tick - p.in_lane_since) / tick_hz


def clear_after(p: Player) -> float:
    """Seconds into his count at which he acts on it."""
    return CLEAR_AFTER / tilt(p.profile.discipline, CLEAR_K)


def run_three_seconds(state: GameState, tick_hz: int) -> tuple[GameState, list[Event]]:
    """Run every offensive man's count one tick, and call the violation."""
    control = _controlled(state)
    players = []
    for p in state.players:
        counting = control and p.team is state.offense and in_lane(state, p.position)
        since = (state.tick if p.in_lane_since is None else p.in_lane_since) if counting else None
        players.append(p if since == p.in_lane_since else replace(p, in_lane_since=since))
    state = replace(state, players=tuple(players))
    limit = math.ceil(THREE_SECONDS * tick_hz)
    shooting = state.ball.holder if isinstance(state.ball, BallHeld) and state.ball.shot_at is not None else None
    for p in state.team(state.offense):
        if p.in_lane_since is not None and state.tick - p.in_lane_since >= limit and p.id != shooting:
            log.debug("tick %d three seconds on %s", state.tick, p.id)
            called = ThreeSeconds(state.tick, str(state.offense), p.id)
            state, started = dead_ball_turnover(state, ball_position(state))
            return replace(state, players=tuple(replace(q, in_lane_since=None) for q in state.players)), [called, started]
    return state, []


def clear_the_lane(state: GameState, tick_hz: int) -> GameState:
    """Off-ball men whose count has reached `clear_after` step out of the lane, to the
    nearer of its sides and its top, dropping whatever kept them there (a roll, a cut, a
    screen gone stale)."""
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    players = []
    for p in state.players:
        if (p.in_lane_since is not None and p.id != holder and in_lane(state, p.target)
                and lane_seconds(state, p, tick_hz) >= clear_after(p)):
            out = _step_out(state, p.position)
            log.debug("tick %d %s clears the lane to (%.1f, %.1f)", state.tick, p.id, out.x, out.y)
            p = replace(p, target=out, route=(), rolling=False, screen_for=None, screen_set=False)
        players.append(p)
    return replace(state, players=tuple(players))


def _step_out(state: GameState, at: Point) -> Point:
    """The nearest spot just outside the lane: off its side, or above the free-throw line."""
    rim = state.basket
    side = 1.0 if at.y >= rim.y else -1.0
    off_side = Point(at.x, rim.y + side * (court.LANE_WIDTH / 2 + STEP_OUT))
    toward = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    baseline = 0.0 if toward > 0 else court.LENGTH
    off_top = Point(baseline + toward * (court.FREE_THROW_LINE_FROM_BASELINE + STEP_OUT), at.y)
    return min(off_side, off_top, key=at.distance_to)
