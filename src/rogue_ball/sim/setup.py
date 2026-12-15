"""Initial formations."""

import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.state import BallHeld, GameState, Player, Team

DEFAULT_TURN_RATE = math.radians(270)  # placeholder until player ratings exist
GUARD_DISTANCE = 3.0  # feet a man defender sits goal-side of their assignment

# Five-out spots as (distance from rim in feet, angle in degrees; 0 = toward half court).
FIVE_OUT = [(25.0, 0.0), (24.5, 45.0), (24.5, -45.0), (23.0, 90.0), (23.0, -90.0)]


def spot_from_rim(rim: Point, distance: float, angle_deg: float) -> Point:
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    a = math.radians(angle_deg)
    return Point(rim.x + distance * math.cos(a) * toward_center, rim.y + distance * math.sin(a))


def goal_side(man: Point, rim: Point, distance: float) -> Point:
    a = man.angle_to(rim)
    return Point(man.x + distance * math.cos(a), man.y + distance * math.sin(a))


def five_out_vs_man(offense: Team = Team.HOME, basket: Point = court.LEFT_RIM) -> GameState:
    """Five-out offense, each defender goal-side of their assignment; ball with the top player."""
    defense = offense.opponent
    spots = [spot_from_rim(basket, d, a) for d, a in FIVE_OUT]
    ball_spot = spots[0]
    players = []
    for i, spot in enumerate(spots, start=1):
        facing = spot.angle_to(basket) if i == 1 else spot.angle_to(ball_spot)
        players.append(Player(f"{offense}-{i}", offense, spot, facing, facing, DEFAULT_TURN_RATE))
    for i, spot in enumerate(spots, start=1):
        pos = goal_side(spot, basket, GUARD_DISTANCE)
        facing = pos.angle_to(ball_spot) if i != 1 else pos.angle_to(spot)
        players.append(Player(f"{defense}-{i}", defense, pos, facing, facing, DEFAULT_TURN_RATE))
    return GameState(tick=0, players=tuple(players), ball=BallHeld(f"{offense}-1"),
                     offense=offense, basket=basket)
