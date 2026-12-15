"""Shot odds, release and result.

Placeholder model until player ratings exist:
    p(make) = open-shot rate for the zone x contest factor x facing factor

Contest is the nearest defender's effective distance: real distance, less his reach over
the shooter's, stretched when he is behind the shooter (a trailing hand bothers less).
"""

import math
import random
from dataclasses import dataclass, replace

from rogue_ball import court
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.events import (
    CommandRejected,
    Event,
    PossessionStarted,
    Rebound,
    ShotMade,
    ShotMissed,
    ShotTaken,
)
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.state import BallHeld, BallShot, GameState, Player

# Make rate for an uncontested, squared-up shot, by zone.
OPEN_RATE = {"rim": 0.70, "short": 0.48, "mid": 0.46, "corner3": 0.43, "three": 0.40}
DEEP_THREE_FROM = 26.0  # feet; beyond this each extra foot costs DEEP_PENALTY
DEEP_PENALTY = 0.015
MIN_RATE = 0.02
CONTESTED_FACTOR = 0.55  # multiplier with a defender on top of the shooter
OPEN_AT = 6.0  # feet; at or beyond this the shot counts as open
REACH_GAIN = 1.0  # feet of contest distance per foot of reach the defender has over the shooter
TRAILING_STRETCH = 1.0  # a defender directly behind contests as if (1 + this) times as far
SQUARE_WITHIN = math.radians(30)  # facing this close to the rim costs nothing
BACKWARDS_FACTOR = 0.3  # multiplier when facing directly away
SHOT_HANG = 0.6  # seconds of flight on top of distance / SHOT_SPEED
SHOT_SPEED = 40.0  # feet per second
OFFENSIVE_REBOUND_RATE = 0.25  # placeholder; spatial rebounding comes later


@dataclass(frozen=True)
class ShotOdds:
    zone: str
    distance: float
    three: bool
    contest: float
    facing_off: float  # radians
    probability: float


def zone_of(state: GameState, shooter_id: str) -> tuple[str, float, bool]:
    spot = state.player(shooter_id).position
    distance = spot.distance_to(state.basket)
    three = court.is_three_point(spot, state.basket)
    if three:
        along = abs(spot.x - state.basket.x)
        return ("corner3" if along <= court.CORNER_THREE_ALONG else "three"), distance, True
    if distance < 4.0:
        return "rim", distance, False
    if distance < 14.0:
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
    return reach * (1.0 + TRAILING_STRETCH * behind)


def shot_odds(state: GameState, shooter_id: str) -> ShotOdds:
    shooter = state.player(shooter_id)
    zone, distance, three = zone_of(state, shooter_id)
    rate = OPEN_RATE[zone] - DEEP_PENALTY * max(0.0, distance - DEEP_THREE_FROM)

    defenders = state.team(shooter.team.opponent)
    contest = min(contest_distance(shooter, d, state.basket) for d in defenders)
    contest_factor = CONTESTED_FACTOR + (1 - CONTESTED_FACTOR) * min(contest / OPEN_AT, 1.0)

    off = abs(wrap_angle(shooter.heading - shooter.position.angle_to(state.basket)))
    over = max(0.0, off - SQUARE_WITHIN) / (math.pi - SQUARE_WITHIN)
    facing_factor = 1.0 - (1.0 - BACKWARDS_FACTOR) * over

    p = max(MIN_RATE, rate * contest_factor * facing_factor)
    return ShotOdds(zone, distance, three, contest, off, p)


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
                      round(odds.probability, 4), made, arrival)
    return replace(state, ball=ball), event


def resolve_shot(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """On arrival: a make scores and hands the ball over in place; a miss goes to a rebound."""
    ball = state.ball
    if not (isinstance(ball, BallShot) and state.tick >= ball.arrival_tick):
        return state, []
    if ball.made:
        score = state.score.add(state.offense, ball.points)
        made = ShotMade(state.tick, ball.shooter, ball.points, score.home, score.away)
        # minimal rules: no inbound pass; whoever is nearest the rim takes it from there
        taker = min(state.team(state.offense.opponent),
                    key=lambda p: p.position.distance_to(state.basket))
        state = change_possession(replace(state, score=score), state.offense.opponent, taker.id)
        return state, [made, PossessionStarted(state.tick, str(state.offense), state.possession)]
    return rebound(state, ball.shooter, rng)


def rebound(state: GameState, shooter: str, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Placeholder: team chosen by a fixed rate; that team's player nearest the rim gets it.

    An offensive rebound keeps the possession alive; a defensive rebound changes it. Either
    way the rebounder holds the ball where he stands.
    """
    offensive = rng.random() < OFFENSIVE_REBOUND_RATE
    team = state.offense if offensive else state.offense.opponent
    rebounder = min(state.team(team), key=lambda p: p.position.distance_to(state.basket))
    events: list[Event] = [ShotMissed(state.tick, shooter),
                           Rebound(state.tick, rebounder.id, offensive)]
    if offensive:
        return replace(state, ball=BallHeld(rebounder.id)), events
    state = change_possession(state, state.offense.opponent, rebounder.id)
    events.append(PossessionStarted(state.tick, str(state.offense), state.possession))
    return state, events
