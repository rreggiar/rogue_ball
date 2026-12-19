"""Rebounds on the floor: a miss caroms to a landing spot and players race to it.

On a miss the ball comes off the rim toward a landing spot (BallLoose). Longer shots
carom longer, and most go long: on through the rim, away from the shooter. Players near
the spot crash it, and each team's nearest player always goes for it.

Once the ball is down and someone is within GRAB_RANGE of it, the board is rolled among
everyone within CONTEST_RANGE. Each contender's weight halves every DIST_HALF feet of grab
distance (a long reach counts as being closer). A defender's weight is multiplied by
DEFENSIVE_EDGE, which stands for the inside position the defense holds on a shot. That
edge is calibrated so a balanced glass call gives about a quarter of misses back to the
offense, as in the NBA. A missed free throw gets FREE_THROW_EDGE instead: there the defense
really stands inside, on the low lane spots (sim/fouls.py), with no edge at all the offense
got .139 of them, with 1.15 .107 (1024 games); the NBA's is .118 (2022-23, team rebounds
included). Statistics rather than a footrace: a pure race made one early
crasher win a third of all misses. A contender's weight is also scaled by his body weight
against an average body (boxing out), and by his rebounding and motor ratings
(sim/profile.py); all three are 1.0 for an average player.

The shooting team's safeties do not crash, however near the ball: the glass call
(sim/glass.py) has sent them back.

An offensive rebound keeps the possession and the rest of the offense spreads out again;
a defensive rebound changes possession where the rebounder stands.
"""

import math
import random

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import Event, PossessionStarted, Rebound
from rogue_ball.sim.glass import glass_roles
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import (
    BallFreeThrow,
    BallHeld,
    BallLoose,
    BallShot,
    Body,
    GameState,
    Player,
)

CAROM_BASE = (3.0, 7.0)  # feet from the rim, before shot length adds to it
CAROM_PER_FOOT = 0.25  # extra carom per foot of shot distance
CAROM_SPREAD = 1.0  # radians: sd of the carom's direction around the long side
CAROM_HANG = 0.4  # seconds off the rim before it comes down, on top of distance / speed
CAROM_SPEED = 20.0  # feet per second
CRASH_RANGE = 15.0  # feet from the landing spot: players this close crash it
GRAB_RANGE = 2.5  # feet: once an average-reach player is this close, the board is decided
CONTEST_RANGE = 6.0  # feet: grab distance within which a player is in the roll
DIST_HALF = 1.5  # feet of grab distance that halve a contender's weight
DEFENSIVE_EDGE = 4.5  # a defender's weight multiplier: balanced glass -> ~25% ORB
FREE_THROW_EDGE = 1.15  # the same off a missed free throw, the lane spots already inside
REACH_GAIN = 1.0  # feet of grab distance per foot of reach over average
AVERAGE_REACH = Body().reach
AVERAGE_WEIGHT = Body().weight_lb
REBOUNDING_K = 1.0
MOTOR_K = 0.5
EDGE = 1.0  # feet: a carom stays this far inside the lines


def carom(state: GameState, shot: BallShot | BallFreeThrow, rng: random.Random, tick_hz: int) -> BallLoose:
    """Where a miss (a shot or a free throw) comes down, and when."""
    rim = shot.end
    length = rng.uniform(*CAROM_BASE) + CAROM_PER_FOOT * shot.start.distance_to(rim)
    long_side = math.atan2(rim.y - shot.start.y, rim.x - shot.start.x)
    angle = long_side + rng.gauss(0.0, CAROM_SPREAD)
    end = Point(min(max(rim.x + length * math.cos(angle), EDGE), court.LENGTH - EDGE),
                min(max(rim.y + length * math.sin(angle), EDGE), court.WIDTH - EDGE))
    hang = CAROM_HANG + rim.distance_to(end) / CAROM_SPEED
    return BallLoose(rim, end, state.tick, state.tick + max(1, round(hang * tick_hz)), shot.shooter,
                     shot.start.distance_to(rim), free_throw=isinstance(shot, BallFreeThrow),
                     dunk=isinstance(shot, BallShot) and shot.dunk)


def grab_distance(p: Player, spot: Point) -> float:
    """How far `p` is from the ball, less what his reach gives him."""
    return p.position.distance_to(spot) - REACH_GAIN * (p.body.reach - AVERAGE_REACH)


def crashers(state: GameState, spot: Point) -> set[str]:
    """Who goes for the ball: everyone near it, and each team's nearest player; never the
    shooting team's safeties, who are getting back (sim/glass.py), so a team all getting
    back sends nobody."""
    back = set() if not isinstance(state.ball, BallLoose) else \
        {p.id for p in glass_roles(state, state.ball.shooter, state.ball.shot_distance)[1]}
    free = [p for p in state.players if p.id not in back]
    near = {p.id for p in free if p.position.distance_to(spot) <= CRASH_RANGE}
    for team in (state.offense, state.offense.opponent):
        nearest = min((p for p in free if p.team is team),
                      key=lambda p: p.position.distance_to(spot), default=None)
        if nearest is not None:
            near.add(nearest.id)
    return near


def crash_boards(state: GameState) -> GameState:
    """Send the crashers to the landing spot (after the scheme has set targets)."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return state
    going = crashers(state, ball.end)
    players = tuple(replace(p, target=ball.end, route=()) if p.id in going else p
                    for p in state.players)
    return replace(state, players=players)


def board_weight(state: GameState, p: Player, spot: Point) -> float:
    """How strongly `p` contends for a ball at `spot` (relative; see the module notes)."""
    weight = 0.5 ** (grab_distance(p, spot) / DIST_HALF)
    weight *= (p.body.weight_lb / AVERAGE_WEIGHT) * tilt(p.profile.rebounding, REBOUNDING_K) \
        * tilt(p.profile.motor, MOTOR_K)
    if p.team is state.offense:
        return weight
    free_throw = isinstance(state.ball, BallLoose) and state.ball.free_throw
    return weight * (FREE_THROW_EDGE if free_throw else DEFENSIVE_EDGE)


def resolve_rebound(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Once the ball is down and someone is within GRAB_RANGE, roll the board among
    everyone within CONTEST_RANGE."""
    ball = state.ball
    if not (isinstance(ball, BallLoose) and state.tick >= ball.arrival_tick):
        return state, []
    if not any(grab_distance(p, ball.end) <= GRAB_RANGE for p in state.players):
        return state, []
    contenders = [p for p in state.players if grab_distance(p, ball.end) <= CONTEST_RANGE]
    weights = [board_weight(state, p, ball.end) for p in contenders]
    rebounder = rng.choices(contenders, weights=weights)[0]
    offensive = rebounder.team is state.offense
    events: list[Event] = [Rebound(state.tick, rebounder.id, offensive)]
    if offensive:
        players = tuple(replace(p, target=spot_for(state, p)) if p.team is state.offense
                        and p.id != rebounder.id else p for p in state.players)
        return replace(state, players=players, ball=BallHeld(rebounder.id)), events
    state = change_possession(state, state.offense.opponent, rebounder.id)
    events.append(PossessionStarted(state.tick, str(state.offense), state.possession))
    return state, events
