"""Initial formations."""

import math
from dataclasses import dataclass, replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.defense import man_target
from rogue_ball.sim.state import BallHeld, Body, GameState, Player, Team

STILL = Point(0.0, 0.0)


@dataclass(frozen=True)
class Archetype:
    """Body and movement for a lineup slot. Placeholders (rough NBA position averages)
    until sampled players exist (item 7)."""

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

# Each team always attacks the same rim (no halves/quarters yet).
BASKETS = {Team.HOME: court.LEFT_RIM, Team.AWAY: court.RIGHT_RIM}

# Five-out spots as (distance from rim in feet, angle in degrees; 0 = toward half court).
FIVE_OUT = [(25.0, 0.0), (24.5, 45.0), (24.5, -45.0), (23.0, 90.0), (23.0, -90.0)]


def spot_from_rim(rim: Point, distance: float, angle_deg: float) -> Point:
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    a = math.radians(angle_deg)
    return Point(rim.x + distance * math.cos(a) * toward_center, rim.y + distance * math.sin(a))


def _player(pid: str, team: Team, slot: int, pos: Point, facing: float,
            assignment: str | None = None) -> Player:
    kind = ARCHETYPES[slot]
    return Player(id=pid, team=team, position=pos, heading=facing, target_heading=facing,
                  turn_rate=kind.turn_rate, target=pos, velocity=STILL,
                  max_speed=kind.max_speed, acceleration=kind.acceleration,
                  assignment=assignment, body=kind.body)


def five_out_vs_man(offense: Team = Team.HOME) -> GameState:
    """Five-out offense vs settled man-to-man defense; ball with the top player."""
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
    return GameState(tick=0, players=tuple(players), ball=BallHeld(f"{offense}-1"),
                     offense=offense, basket=basket)


def new_possession(state: GameState, offense: Team) -> GameState:
    """Reset to the half-court formation for `offense`, keeping clock, score, count and calls."""
    fresh = five_out_vs_man(offense)
    return replace(fresh, tick=state.tick, score=state.score, possession=state.possession + 1,
                   calls=state.calls)
