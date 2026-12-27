"""Initial formations."""

import math
import random
from dataclasses import dataclass

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.alignments import ALIGNMENTS, DEFAULT_ALIGNMENT
from rogue_ball.sim.defense import man_target
from rogue_ball.sim.profile import sample_profile
from rogue_ball.sim.referees import seat_crew
from rogue_ball.sim.state import BallHeld, Body, GameState, Player, Team

STILL = Point(0.0, 0.0)


@dataclass(frozen=True)
class Archetype:
    """Body and movement: a lineup slot's average (rough NBA position averages), or one
    player's, sampled around it (`sample_body`)."""

    body: Body
    max_speed: float  # ft/s
    acceleration: float  # ft/s^2
    turn_rate: float  # radians per second


# Slot 1 small and quick ... slot 5 tall, heavy and slow. Mean speed stays at the old 16 ft/s.
ARCHETYPES = {
    1: Archetype(Body(74.0, 192.0, 79.0), 17.5, 28.0, math.radians(300)),
    2: Archetype(Body(77.0, 205.0, 81.0), 16.75, 25.5, math.radians(285)),
    3: Archetype(Body(79.0, 220.0, 83.0), 16.0, 23.0, math.radians(270)),
    4: Archetype(Body(81.0, 235.0, 85.0), 15.25, 20.5, math.radians(255)),
    5: Archetype(Body(83.5, 252.0, 88.0), 14.5, 18.0, math.radians(240)),
}

# Sampled bodies (`sample_body`): spread around the slot's archetype.
HEIGHT_SD = 2.5  # inches
WEIGHT_PER_INCH = 6.0  # lb per inch of height over the archetype's
WEIGHT_SD = 10.0  # lb, beyond what height explains
WINGSPAN_SD = 1.5  # inches, beyond what height explains
SPEED_ATHLETICISM, SPEED_SIZE = 0.04, -0.015  # top speed: share per SD of each
BURST_ATHLETICISM, BURST_SIZE = 0.08, -0.04  # acceleration: share per SD of each

# Each team always attacks the same rim (no halves/quarters yet).
BASKETS = {Team.HOME: court.LEFT_RIM, Team.AWAY: court.RIGHT_RIM}

# The opening formation: five-out spots as (feet from the rim, degrees; 0 = toward half court).
FIVE_OUT = ALIGNMENTS[DEFAULT_ALIGNMENT]


def spot_from_rim(rim: Point, distance: float, angle_deg: float) -> Point:
    """A spot `distance` feet out from `rim` at `angle_deg`: 0 toward half court, +90 the
    attacker's right as he faces the rim. The ends are rotations of each other (not
    mirror images), so a spot is on the same hand at either end."""
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    a = math.radians(angle_deg)
    return Point(rim.x + distance * math.cos(a) * toward_center,
                 rim.y + distance * math.sin(a) * toward_center)


def sample_body(rng: random.Random, slot: int) -> Archetype:
    """One player's body and movement for `slot`: height around the slot's, weight and
    wingspan following height, speed and burst from an athleticism draw, a little less
    for each extra inch."""
    kind = ARCHETYPES[slot]
    size, athleticism = rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0)
    extra = HEIGHT_SD * size  # inches over the archetype
    body = Body(height_in=kind.body.height_in + extra,
                weight_lb=kind.body.weight_lb + WEIGHT_PER_INCH * extra
                + rng.gauss(0.0, WEIGHT_SD),
                wingspan_in=kind.body.wingspan_in + extra + rng.gauss(0.0, WINGSPAN_SD))
    return replace(kind, body=body,
                   max_speed=kind.max_speed
                   * (1 + SPEED_ATHLETICISM * athleticism + SPEED_SIZE * size),
                   acceleration=kind.acceleration
                   * (1 + BURST_ATHLETICISM * athleticism + BURST_SIZE * size))


def with_sampled_bodies(state: GameState, rng: random.Random) -> GameState:
    """Give every player a body sampled around his slot's archetype (in player order, so
    a seed gives one roster)."""
    def fit(p: Player) -> Player:
        kind = sample_body(rng, _slot(p))
        return replace(p, body=kind.body, max_speed=kind.max_speed,
                       acceleration=kind.acceleration, turn_rate=kind.turn_rate)
    return replace(state, players=tuple(fit(p) for p in state.players))


def _player(pid: str, team: Team, slot: int, pos: Point, facing: float,
            assignment: str | None = None) -> Player:
    kind = ARCHETYPES[slot]
    return Player(id=pid, team=team, position=pos, heading=facing, target_heading=facing,
                  turn_rate=kind.turn_rate, target=pos, velocity=STILL,
                  max_speed=kind.max_speed, acceleration=kind.acceleration,
                  assignment=assignment, body=kind.body)


def five_out_vs_man(offense: Team = Team.HOME) -> GameState:
    """Five-out offense vs settled man-to-man defense; ball with the top player; an
    average crew of referees on the floor (sim/referees.py)."""
    basket = BASKETS[offense]
    defense = offense.opponent
    spots = [spot_from_rim(basket, d, a) for d, a in FIVE_OUT]
    ball_spot = spots[0]
    players = []
    for i, spot in enumerate(spots, start=1):
        facing = spot.angle_to(basket) if i == 1 else spot.angle_to(ball_spot)
        players.append(_player(f"{offense}-{i}", offense, i, spot, facing))
    for i, spot in enumerate(spots, start=1):
        pos = man_target(spot, ball_spot, basket)
        facing = pos.angle_to(ball_spot) if i != 1 else pos.angle_to(spot)
        players.append(_player(f"{defense}-{i}", defense, i, pos, facing,
                               assignment=f"{offense}-{i}"))
    state = GameState(tick=0, players=tuple(players), ball=BallHeld(f"{offense}-1"),
                      offense=offense, basket=basket)
    return seat_crew(state)


def with_sampled_profiles(state: GameState, rng: random.Random) -> GameState:
    """Give every player a sampled profile leaned to his slot's position (in player
    order, so a seed gives one roster)."""
    return replace(state, players=tuple(replace(p, profile=sample_profile(rng, _slot(p)))
                                        for p in state.players))


def _slot(player: Player) -> int:
    return int(player.id.split("-")[1])


def roster_lines(state: GameState) -> list[str]:
    """One line per player: id, his ratings, then his body, for the log at the start of
    a game."""
    return [p.id + " " + " ".join(f"{k}={v:.2f}" for k, v in vars(p.profile).items())
            + f" | {p.body.height_in:.1f} in {p.body.weight_lb:.0f} lb"
            f" {p.body.wingspan_in:.1f} in span {p.max_speed:.1f} ft/s {p.acceleration:.1f} ft/s2"
            for p in state.players]
