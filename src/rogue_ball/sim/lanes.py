"""Passing-lane reads and steals.

When a pass leaves the passer's hands, every defender who can see the passer asks:
can I get a hand on this ball somewhere along its line before it gets there? He needs his
reaction time to read it, then runs (from rest, with the arrive-steering speed profile)
to within REACH of the ball's path. The earliest such point wins; that defender jumps the
lane. When the ball reaches that point, if he is within REACH he rolls for the steal.
A steal ends the possession; a miss lets the pass through with him out of position.

Profiles (sim/profile.py): the defender's awareness sets his reaction time (REACTION_TICKS
for an average one); the steal odds are STEAL_CHANCE scaled by his hands against the
passer's passing, and by his wingspan against the passer's.

He can only get a hand to the ball where it is within his reach off the floor
(`in_his_reach`): below his standing reach plus LANE_JUMP, and above LOW_HANDS unless it
comes at him (within IN_THE_WAY of where he stands, so it runs into his legs or his
hands as he gets down): a bounce pass beats a defender beside its line, not one on it. How high
the ball is along the lane is its pass type's flight (sim/pass_types.py).

The passer throws his usual pass (sim/passing.py `thrown_as`) unless he sees a defender
would get a hand to it (`sees_the_read`: his awareness and passing); then he throws the
quickest of his other passes nobody can (`throw`): a bounce pass under a defender's hands,
a lob over them. A forecast (no rng) assumes he sees it.

Simplifications (logged in docs/working_plan.md): defenders start from rest, only one
defender jumps each pass, a missed steal never deflects the ball.
"""

import logging
import math
import random

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.events import (
    Event,
    LaneJumped,
    PassStolen,
    PossessionStarted,
    StealMissed,
)
from rogue_ball.sim.pass_types import PassType, height
from rogue_ball.sim.passing import launch_pass, throwable
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.profile import edge, tilt
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, LaneRead, Player, ball_position
from rogue_ball.sim.vision import sees

REACTION_TICKS = 6  # 0.3 s at 20 Hz before an average defender moves on a pass
REACH = 3.0  # feet: arm plus lunge
STEAL_CHANCE = 0.3  # an average defender in reach of an average passer's pass
AWARENESS_K = 1.0  # reaction: 0.6x to 1.6x REACTION_TICKS across the rating range
SKILL_K = 2.0  # hands vs passing
LOW_HANDS = 2.0  # placeholder feet: a ball lower than this is under his hands in the lane
LANE_JUMP = 1.5  # placeholder feet he gets above his standing reach, leaping into a lane
IN_THE_WAY = 1.5  # placeholder feet: a low ball this close to where he stands is his
SEES_THE_READ = 0.6  # placeholder: an average passer sees a defender would jump his pass
SEES_K = 1.0  # awareness and passing each: x0.61 .. x1.65

log = logging.getLogger(__name__)


def travel_ticks(distance: float, player: Player, tick_hz: int) -> float:
    """Ticks to cover `distance` from rest under arrive steering (speed up, then brake)."""
    a, v = player.acceleration, player.max_speed
    if distance <= v * v / a:  # never reaches top speed: triangular profile
        seconds = 2 * math.sqrt(distance / a)
    else:
        seconds = distance / v + v / a
    return seconds * tick_hz


def reaction_ticks(defender: Player) -> int:
    """Ticks before this defender moves on a pass: quicker the more aware he is."""
    return max(1, round(REACTION_TICKS / tilt(defender.profile.awareness, AWARENESS_K)))


def steal_chance(defender: Player, passer: Player) -> float:
    """Odds a defender in reach takes the pass: hands vs passing, length vs length."""
    length = (defender.body.wingspan_in / passer.body.wingspan_in) ** 2
    return min(1.0, STEAL_CHANCE * edge(defender.profile.hands, passer.profile.passing,
                                        SKILL_K) * length)


def in_his_reach(defender: Player, ball: Point, ball_height: float) -> bool:
    """Whether a ball this high off the floor, at `ball`, is one he can get a hand to."""
    if ball_height > defender.body.reach + LANE_JUMP:
        return False
    return ball_height >= LOW_HANDS or defender.position.distance_to(ball) <= IN_THE_WAY


def read_lane(state: GameState, ball: BallInFlight, tick_hz: int) -> LaneRead | None:
    """The earliest point on the pass any defender who sees the passer can get a hand to."""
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
            gap = max(d.position.distance_to(point) - REACH, 0.0)
            if react[d.id] + travel_ticks(gap, d, tick_hz) <= tick - ball.launch_tick:
                return LaneRead(d.id, point, tick)
    return None


def sees_the_read(passer: Player) -> float:
    """Odds he sees that a defender would get a hand to his usual pass."""
    return min(1.0, SEES_THE_READ * tilt(passer.profile.awareness, SEES_K)
               * tilt(passer.profile.passing, SEES_K))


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
    or, if he sees it would be read (`sees_the_read`), one around the read (`around`).
    Without `rng`, as he means it, seeing the read."""
    kind = around(state, cmd, tick_hz)
    if kind is not None and rng is not None and rng.random() >= sees_the_read(
            state.player(cmd.passer)):
        log.debug("tick %d: %s does not see the read", state.tick, cmd.passer)
        kind = None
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


def resolve_steal(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """At the read tick: in reach -> roll for the steal; out of reach -> the read just ends."""
    ball = state.ball
    if not (isinstance(ball, BallInFlight) and ball.read is not None
            and state.tick >= ball.read.tick):
        return state, []
    read = ball.read
    defender = state.player(read.defender)
    state = replace(state, ball=replace(ball, read=None))
    miss_by = defender.position.distance_to(ball_position(state)) - REACH
    if miss_by > 0:
        log.debug("tick %d: %s late on the lane by %.1f ft", state.tick, defender.id, miss_by)
        return state, []
    if rng.random() >= steal_chance(defender, state.player(ball.passer)):
        return state, [StealMissed(state.tick, defender.id)]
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
