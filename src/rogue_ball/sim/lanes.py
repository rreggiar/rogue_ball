"""Passing-lane reads and steals.

When a pass leaves the passer's hands, every defender who can see the passer asks:
can I get a hand on this ball somewhere along its line before it gets there? He needs his
reaction time to read it, then runs (from rest, with the arrive-steering speed profile)
to within his hand's reach of the ball there (sim/hands.py `reach_at`: his arm at that
height, at the top of his jump, and a lunge). When the ball reaches that point he gets a
hand to it as likely as it is deep in his reach (hands.depth: certain through his shoulder,
never at his fingertips). Whether he goes is his gamble (user, 2027-01-01: "discipline
picks the gamble"): he jumps at the earliest point where those odds clear his bar
(`jump_bar`), low for a gambler, who leaves his man for lanes he will likely lose, high for
a disciplined man, who goes only when they favour him. The earliest such point, over
every defender, wins; that defender jumps the lane.
A hand on it is a steal if he holds it (`steal_chance`), else it is tipped loose
(PassDeflected, sim/carom.py `tipped`: the race for it decides whose it is); no hand lets
the pass through with him out of position (StealMissed).

Profiles (sim/profile.py): the defender's awareness sets his reaction time (REACTION_TICKS
for an average one); his discipline, his bar (JUMP_BAR for an average one); holding a pass he has a hand on is CATCH scaled by his hands against
the passer's passing, and less the faster it comes (PASS_SPEED over its speed). His length
is in the geometry: a long arm and a high jump reach more of the lane, and deeper.

He can only get a hand to the ball where it is within his reach off the floor
(`in_his_reach`): below his reach at the top of his jump, and above LOW_HANDS unless it
comes at him (within IN_THE_WAY of where he stands, so it runs into his legs or his
hands as he gets down): a bounce pass beats a defender beside its line, not one on it. How high
the ball is along the lane is its pass type's flight (sim/pass_types.py).

The passer throws his usual pass (sim/passing.py `usual_pass`) unless a defender would get
a hand to it; then he throws the quickest of his other passes nobody can (`throw`): a
bounce pass under a defender's hands, a lob over them, if he has the touch for it
(sim/passing.py `throwable`). The throw is the read he made in deciding to pass
(sim/autopilot.py `lane_risk`): a misread there (`Pass.misread`) throws his usual pass,
so a man who saw no defender is not bailed out by a bounce he saw no need for. A second,
independent miss here threw a pass he had judged safe into the lane he had read
(PassStolen 4.60 -> 5.66 per 100 trips, 2026-12-28). A user's pass is his own read: it
carries no misread and gets the passer's best type.

Simplifications (logged in docs/working_plan.md): defenders start from rest, only one
defender jumps each pass, and he judges his odds as if he ran straight at the point.
"""

import logging
import math
import random

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.carom import tipped
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.events import (
    Event,
    LaneJumped,
    PassStolen,
    PossessionStarted,
    StealMissed,
)
from rogue_ball.sim.hands import depth, lunge, reach_at, top, vertical
from rogue_ball.sim.pass_types import PassType, height
from rogue_ball.sim.passing import PASS_SPEED, launch_pass, throwable, velocity
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.profile import edge, tilt
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, LaneRead, Player, ball_position
from rogue_ball.sim.vision import sees

REACTION_TICKS = 6  # 0.3 s at 20 Hz before an average defender moves on a pass
# an average defender holds an average pass he has a hand on: fit to NBA 7.38 stl/100,
# 2027-01-01 (64 computer games, seeds 0-63, at JUMP_BAR 0.3 / GAMBLE_K 2.0: 6.78 at 0.3,
# 7.90 at 0.4, 8.81 at 0.5, se 0.4-0.5; interpolated 0.354)
CATCH = 0.35
AWARENESS_K = 1.0  # reaction: 0.6x to 1.6x REACTION_TICKS across the rating range
SKILL_K = 2.0  # hands vs passing
LOW_HANDS = 2.0  # placeholder feet: a ball lower than this is under his hands in the lane
IN_THE_WAY = 1.5  # placeholder feet: a low ball this close to where he stands is his
JUMP_BAR = 0.3  # placeholder: the odds of a hand on it an average defender jumps for
# discipline: bar 0.11 at 0.0, 0.16 at 0.2, 0.55 at 0.8, 0.82 at 1.0. Steeper than
# onball.GAMBLE_K (1.0: 0.18 to 0.49, never odds in his favour) so a disciplined man (0.8)
# goes only for better than even odds and a gambler (0.2) for odds he will likely lose.
GAMBLE_K = 2.0

log = logging.getLogger(__name__)


def travel_ticks(distance: float, player: Player, tick_hz: int) -> float:
    """Ticks to cover `distance` from rest under arrive steering (speed up, then brake)."""
    a, v = player.acceleration, player.max_speed
    if distance <= v * v / a:  # never reaches top speed: triangular profile
        seconds = 2 * math.sqrt(distance / a)
    else:
        seconds = distance / v + v / a
    return seconds * tick_hz


def run_in(ticks: float, player: Player, tick_hz: int) -> float:
    """Feet he covers from rest in `ticks` under arrive steering (`travel_ticks` inverted)."""
    a, v = player.acceleration, player.max_speed
    seconds = max(ticks, 0.0) / tick_hz
    if seconds <= 2 * v / a:  # never reaches top speed: triangular profile
        return a * seconds * seconds / 4
    return v * (seconds - v / a)


def jump_bar(defender: Player) -> float:
    """The odds of a hand on the ball this defender needs to leave his man for it: lower
    the less disciplined he is (a gambler jumps lanes he will likely lose)."""
    return JUMP_BAR / tilt(defender.profile.discipline, -GAMBLE_K)


def reaction_ticks(defender: Player) -> int:
    """Ticks before this defender moves on a pass: quicker the more aware he is."""
    return max(1, round(REACTION_TICKS / tilt(defender.profile.awareness, AWARENESS_K)))


def steal_chance(defender: Player, passer: Player, speed: float = PASS_SPEED) -> float:
    """Odds a defender with a hand on the pass holds it: hands vs passing, and less the
    faster it comes (`speed`, feet per second)."""
    return min(1.0, CATCH * edge(defender.profile.hands, passer.profile.passing, SKILL_K)
               * PASS_SPEED / max(speed, 1.0))


def leap(defender: Player) -> float:
    """Feet he rises leaping into a lane: the top of his jump (sim/hands.py `vertical`)."""
    return vertical(defender) / 12.0


def in_his_reach(defender: Player, ball: Point, ball_height: float) -> bool:
    """Whether a ball this high off the floor, at `ball`, is one he can get a hand to."""
    if ball_height > top(defender, leap(defender)):
        return False
    return ball_height >= LOW_HANDS or defender.position.distance_to(ball) <= IN_THE_WAY


def read_lane(state: GameState, ball: BallInFlight, tick_hz: int) -> LaneRead | None:
    """The earliest point on the pass where a defender who sees the passer would get a hand
    to it at odds that clear his bar (`jump_bar`): the lane he jumps."""
    passer = state.player(ball.passer)
    watchers = [p for p in state.players
                if p.team is not passer.team and sees(p, passer.position)]
    if not watchers:
        return None
    flight = ball.arrival_tick - ball.launch_tick
    react = {d.id: reaction_ticks(d) for d in watchers}
    seconds = flight / tick_hz
    for tick in range(ball.launch_tick + min(react.values()), ball.arrival_tick):
        frac = (tick - ball.launch_tick) / flight
        point = Point(ball.start.x + (ball.end.x - ball.start.x) * frac,
                      ball.start.y + (ball.end.y - ball.start.y) * frac)
        up = height(ball.pass_type, frac, seconds)
        for d in watchers:
            if not in_his_reach(d, point, up):
                continue
            gap = max(d.position.distance_to(point) - reach_at(d, up, leap(d), lunge(d)), 0.0)
            if react[d.id] + travel_ticks(gap, d, tick_hz) > tick - ball.launch_tick:
                continue
            out = max(d.position.distance_to(point)
                      - run_in(tick - ball.launch_tick - react[d.id], d, tick_hz), 0.0)
            if depth(d, out, up, leap(d), lunge(d)) >= jump_bar(d):
                return LaneRead(d.id, point, tick)
    return None


def around(state: GameState, cmd: Pass, tick_hz: int) -> PassType | None:
    """The quickest pass to `cmd.receiver` no defender would get a hand to, when his usual
    one would be read (None: his usual one, read or not). Thrown as he means it."""
    usual, _ = launch_pass(state, cmd, tick_hz)
    if not isinstance(usual.ball, BallInFlight) or read_lane(usual, usual.ball, tick_hz) is None:
        return None
    safe = []
    passer = state.player(cmd.passer)
    for kind in throwable(passer, usual.ball.start.distance_to(usual.ball.end)):
        if kind is usual.ball.pass_type:
            continue
        other, _ = launch_pass(state, cmd, tick_hz, kind=kind)
        if read_lane(other, other.ball, tick_hz) is None:
            safe.append((other.ball.arrival_tick, kind))
    return min(safe)[1] if safe else None


def throw(state: GameState, cmd: Pass, tick_hz: int,
          rng: random.Random | None = None) -> tuple[GameState, Event]:
    """Launch `cmd` as the passer reads it (sim/passing.py `launch_pass`): his usual pass,
    or, if it would be read, one around the read (`around`), unless he misread the lanes
    deciding it (`Pass.misread`: he saw no need for one). Placed off his aim when `rng` is
    given."""
    kind = None if cmd.misread else around(state, cmd, tick_hz)
    if kind is not None:
        log.debug("tick %d: %s throws a %s pass around the read", state.tick, cmd.passer, kind)
    return launch_pass(state, cmd, tick_hz, rng, kind)


def lane_risk(state: GameState, passer: str, receiver: str, tick_hz: int) -> LaneRead | None:
    """The read a defender would make if `passer` had the ball and threw it to `receiver`
    now, the pass he would throw (`throw`) (None: safe). Asked for the holder, or for an
    inbounder out of bounds."""
    thrown, _ = throw(replace(state, ball=BallHeld(passer)), Pass(passer, receiver), tick_hz)
    return read_lane(thrown, thrown.ball, tick_hz) if isinstance(thrown.ball, BallInFlight) else None


def chase_lane(state: GameState) -> GameState:
    """The jumping defender overrides his scheme: he holds while reading the pass (his
    reaction time), then runs at his read point."""
    ball = state.ball
    if not (isinstance(ball, BallInFlight) and ball.read is not None):
        return state
    read = ball.read
    reacted = state.tick >= ball.launch_tick + reaction_ticks(state.player(read.defender))
    players = tuple(replace(p, target=read.point if reacted else p.position)
                    if p.id == read.defender else p for p in state.players)
    return replace(state, players=players)


def resolve_steal(state: GameState, rng: random.Random,
                  tick_hz: int) -> tuple[GameState, list[Event]]:
    """At the read tick: a hand on the ball as it is deep in his reach -> he holds it (a
    steal) or tips it loose; no hand -> the pass goes on. See the module notes."""
    ball = state.ball
    if not (isinstance(ball, BallInFlight) and ball.read is not None
            and state.tick >= ball.read.tick):
        return state, []
    read = ball.read
    defender = state.player(read.defender)
    passer = state.player(ball.passer)
    state = replace(state, ball=replace(ball, read=None))
    at = ball_position(state)
    flight = ball.arrival_tick - ball.launch_tick
    seconds = flight / tick_hz
    frac = (state.tick - ball.launch_tick) / flight
    up = height(ball.pass_type, frac, seconds)
    out = defender.position.distance_to(at)
    deep = depth(defender, out, up, leap(defender), lunge(defender)) \
        if in_his_reach(defender, at, up) else 0.0
    if deep <= 0.0:
        log.debug("tick %d: %s late on the lane, %.1f ft off", state.tick, defender.id, out)
        return state, []
    if rng.random() >= deep:
        return state, [StealMissed(state.tick, defender.id)]
    v = velocity(ball, frac, seconds)
    if rng.random() >= steal_chance(defender, passer, math.hypot(v[0], v[1])):
        log.debug("tick %d: %s tips %s's pass (%.2f deep)", state.tick, defender.id, passer.id, deep)
        return tipped(state, passer.id, defender.id, up, v, rng)
    stolen = PassStolen(state.tick, defender.id, ball.passer)
    state = change_possession(state, defender.team, defender.id)
    return state, [stolen, PossessionStarted(state.tick, str(state.offense), state.possession)]


def jump_lane(state: GameState, tick_hz: int) -> tuple[GameState, list[Event]]:
    """Attach a lane read to a pass launched this tick, if any defender can make one."""
    ball = state.ball
    if not (isinstance(ball, BallInFlight) and ball.launch_tick == state.tick):
        return state, []
    read = read_lane(state, ball, tick_hz)
    if read is None:
        return state, []
    return replace(state, ball=replace(ball, read=read)), [LaneJumped(state.tick, read.defender)]
