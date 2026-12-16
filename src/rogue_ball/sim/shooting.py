"""Shot odds, release and result.

Placeholder model, until item 7 calibrates it:
    p(make) = open-shot rate x shooter's skill x contest factor x facing factor

The open rate of a two falls smoothly with distance (OPEN_TWO: near-certain at the rim,
easing to mid-range), so no zone edge is a cliff; a three's is its zone's.

A dunk: near the rim, a player whose lift (standing reach + vertical, from his height and
burst) clears the rim by enough has his open rate raised toward DUNK_RATE, all the way
for a lift of DUNK_LIFT or more, fading out between DUNK_FULL and DUNK_WITHIN feet. Contest
and facing still apply. Shots inside DUNK_CALL by a player who clears the rim are dunks.

The skill multiplier comes from the shooter's rating for the zone (sim/profile.py): rim,
finishing; mid, mid; threes, three. A short shot (hook, floater, turnaround) blends the two
by distance: all finishing at the rim's edge, all mid-range at the short zone's far edge.
It is 1.0 for an average shooter. Composure
shrinks (or, below average, grows) what a contest costs.

Contest is the nearest defender's effective distance: real distance, less his reach over
the shooter's, stretched when he is behind the shooter (a trailing hand bothers less) and
when he is not set (sim/readiness.py: still running to his spot, or flying at the
shooter): a closeout out of control bothers less.
"""

import math
import random
from dataclasses import dataclass, replace
from itertools import pairwise

from rogue_ball import court
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.events import (
    CommandRejected,
    Event,
    PossessionStarted,
    ShotMade,
    ShotMissed,
    ShotTaken,
)
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.inbound import dead_ball
from rogue_ball.sim.profile import Profile, tilt
from rogue_ball.sim.readiness import readiness
from rogue_ball.sim.rebounding import carom
from rogue_ball.sim.state import BallHeld, BallShot, GameState, Player

# Make rate for an uncontested, squared-up shot by an average shooter: a two by distance,
# (feet, rate) points joined by straight lines and flat beyond the ends; a three by zone.
OPEN_TWO = ((2.0, 0.86), (8.0, 0.48), (14.0, 0.46))
OPEN_THREE = {"corner3": 0.43, "three": 0.40}
RIM_WITHIN = 4.0  # feet: closer than this is a shot at the rim
SHORT_WITHIN = 14.0  # feet: closer than this (and not at the rim) is a short shot
DEEP_THREE_FROM = 26.0  # feet; beyond this each extra foot costs DEEP_PENALTY
DEEP_PENALTY = 0.015
MIN_RATE = 0.02
MAX_RATE = 0.95
DUNK_RATE = 0.99  # an open dunk by a player with lift to spare
DUNK_LIFT = 8.0  # inches over DUNK_CLEARS that earn the full dunk rate
DUNK_CLEARS = 126.0  # inches: the rim (120) plus room to put the ball through
DUNK_FULL = 2.0  # feet from the rim: inside this the dunk counts in full
DUNK_WITHIN = 5.0  # feet: beyond this no dunk
DUNK_CALL = 3.5  # feet: a shot inside this by a player who clears the rim is a dunk
REACH_PER_HEIGHT = 1.33  # standing reach as a multiple of height
AVERAGE_VERTICAL = 28.0  # inches, for a player of AVERAGE_BURST
AVERAGE_BURST = 16.0 * 23.0  # top speed x acceleration of the middle archetype (setup.py)
SHOOTING_K = 0.6  # three at 0.40 open: 0.30 for the worst shooter, 0.54 for the best
FINISHING_K = 0.4  # rim at 0.86 open: 0.70 for the worst finisher ... MAX_RATE for the best
COMPOSURE_K = 0.5
ZONE_SKILL = {"rim": "finishing", "short": "mid", "mid": "mid", "corner3": "three",
              "three": "three"}
CONTESTED_FACTOR = 0.55  # multiplier with a defender on top of the shooter
OPEN_AT = 6.0  # feet; at or beyond this the shot counts as open
REACH_GAIN = 1.0  # feet of contest distance per foot of reach the defender has over the shooter
TRAILING_STRETCH = 1.0  # a defender directly behind contests as if (1 + this) times as far
UNSET_STRETCH = 1.0  # a defender not set at all contests as if (1 + this) times as far
SQUARE_WITHIN = math.radians(30)  # facing this close to the rim costs nothing
BACKWARDS_FACTOR = 0.3  # multiplier when facing directly away
SHOT_HANG = 0.6  # seconds of flight on top of distance / SHOT_SPEED
SHOT_SPEED = 40.0  # feet per second


@dataclass(frozen=True)
class ShotOdds:
    zone: str
    distance: float
    three: bool
    contest: float
    facing_off: float  # radians
    probability: float
    dunk: bool = False


def zone_of(state: GameState, shooter_id: str) -> tuple[str, float, bool]:
    spot = state.player(shooter_id).position
    distance = spot.distance_to(state.basket)
    three = court.is_three_point(spot, state.basket)
    if three:
        along = abs(spot.x - state.basket.x)
        return ("corner3" if along <= court.CORNER_THREE_ALONG else "three"), distance, True
    if distance < RIM_WITHIN:
        return "rim", distance, False
    if distance < SHORT_WITHIN:
        return "short", distance, False
    return "mid", distance, False


def contest_distance(shooter: Player, defender: Player, rim: court.Point) -> float:
    """How far off the shot the defender effectively is, in feet (see module docstring)."""
    gap = defender.position.distance_to(shooter.position)
    reach = max(0.0, gap - REACH_GAIN * (defender.body.reach - shooter.body.reach))
    if gap == 0.0:
        return reach
    to_rim = shooter.position.angle_to(rim)
    to_defender = shooter.position.angle_to(defender.position)
    behind = (1.0 - math.cos(to_defender - to_rim)) / 2.0  # 0 in front ... 1 directly behind
    return reach * (1.0 + TRAILING_STRETCH * behind) \
        * (1.0 + UNSET_STRETCH * (1.0 - readiness(defender, shooter)))


def skill_factor(profile: Profile, zone: str, distance: float) -> float:
    """The shooter's odds multiplier for the zone; see the module docstring."""
    finishing = tilt(profile.finishing, FINISHING_K)
    if zone == "rim":
        return finishing
    shooting = tilt(getattr(profile, ZONE_SKILL[zone]), SHOOTING_K)
    if zone != "short":
        return shooting
    w = min(1.0, max(0.0, (distance - RIM_WITHIN) / (SHORT_WITHIN - RIM_WITHIN)))
    return finishing ** (1 - w) * shooting ** w


def shot_odds(state: GameState, shooter_id: str) -> ShotOdds:
    shooter = state.player(shooter_id)
    zone, distance, three = zone_of(state, shooter_id)
    if three:
        rate = OPEN_THREE[zone] - DEEP_PENALTY * max(0.0, distance - DEEP_THREE_FROM)
    else:
        rate = open_two(distance)
    rate *= skill_factor(shooter.profile, zone, distance)
    lift = lift_over_rim(shooter)
    rate += (DUNK_RATE - rate) * dunk_share(lift, distance)
    dunk = lift > 0 and distance < DUNK_CALL

    defenders = state.team(shooter.team.opponent)
    contest = min(contest_distance(shooter, d, state.basket) for d in defenders)
    cost = (1 - CONTESTED_FACTOR) * (1 - min(contest / OPEN_AT, 1.0))
    contest_factor = max(0.0, 1 - cost * tilt(shooter.profile.composure, -COMPOSURE_K))

    off = abs(wrap_angle(shooter.heading - shooter.position.angle_to(state.basket)))
    over = max(0.0, off - SQUARE_WITHIN) / (math.pi - SQUARE_WITHIN)
    facing_factor = 1.0 - (1.0 - BACKWARDS_FACTOR) * over

    cap = DUNK_RATE if dunk else MAX_RATE
    p = min(cap, max(MIN_RATE, rate * contest_factor * facing_factor))
    return ShotOdds(zone, distance, three, contest, off, p, dunk)


def open_two(distance: float) -> float:
    """OPEN_TWO at `distance` feet: straight lines between its points."""
    (near, high), *_ = OPEN_TWO
    if distance <= near:
        return high
    for (d0, r0), (d1, r1) in pairwise(OPEN_TWO):
        if distance <= d1:
            return r0 + (r1 - r0) * (distance - d0) / (d1 - d0)
    return OPEN_TWO[-1][1]


def lift_over_rim(player: Player) -> float:
    """Inches his reach at the top of his jump clears DUNK_CLEARS by (negative: short)."""
    burst = player.max_speed * player.acceleration
    vertical = AVERAGE_VERTICAL * math.sqrt(burst / AVERAGE_BURST)
    return REACH_PER_HEIGHT * player.body.height_in + vertical - DUNK_CLEARS


def dunk_share(lift: float, distance: float) -> float:
    """How far the open rate moves toward DUNK_RATE: by lift, faded out with distance."""
    by_lift = min(1.0, max(0.0, lift / DUNK_LIFT))
    near = min(1.0, max(0.0, (DUNK_WITHIN - distance) / (DUNK_WITHIN - DUNK_FULL)))
    return by_lift * near


def launch_shot(state: GameState, cmd: Shoot, rng: random.Random,
                tick_hz: int) -> tuple[GameState, Event]:
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.shooter):
        return state, CommandRejected(state.tick, repr(cmd), "shooter does not hold the ball")
    odds = shot_odds(state, cmd.shooter)
    made = rng.random() < odds.probability
    hang = SHOT_HANG + odds.distance / SHOT_SPEED
    arrival = state.tick + max(1, math.ceil(hang * tick_hz))
    start = state.player(cmd.shooter).position
    ball = BallShot(cmd.shooter, start, state.basket, state.tick, arrival, made,
                    3 if odds.three else 2)
    event = ShotTaken(state.tick, cmd.shooter, odds.zone, round(odds.distance, 2),
                      round(odds.contest, 2), round(math.degrees(odds.facing_off), 1),
                      round(odds.probability, 4), made, arrival, odds.dunk)
    return replace(state, ball=ball), event


def resolve_shot(state: GameState, rng: random.Random,
                 tick_hz: int) -> tuple[GameState, list[Event]]:
    """On arrival: a make scores and goes dead for the other team to throw in (sim/inbound.py);
    a miss comes off the rim."""
    ball = state.ball
    if not (isinstance(ball, BallShot) and state.tick >= ball.arrival_tick):
        return state, []
    if ball.made:
        score = state.score.add(state.offense, ball.points)
        made = ShotMade(state.tick, ball.shooter, ball.points, score.home, score.away)
        state = dead_ball(replace(state, score=score), tick_hz)
        return state, [made, PossessionStarted(state.tick, str(state.offense), state.possession)]
    return replace(state, ball=carom(state, ball, rng, tick_hz)), [ShotMissed(state.tick, ball.shooter)]
