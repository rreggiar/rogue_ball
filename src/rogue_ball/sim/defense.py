"""Defensive calls and positioning.

Each scheme is a function (state, defenders) -> {defender id: target}, registered in SCHEMES;
adding a scheme means adding a function, not editing `update_defense_targets`.
"""

import math
from collections.abc import Callable
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.commands import SetDefense
from rogue_ball.sim.events import DefenseSet, Event
from rogue_ball.sim.state import GameState, Player, Scheme, ball_position

GUARD_DISTANCE = 3.0  # feet goal-side of the assignment
# Ball-you-man sag: beyond SAG_START feet from the ball, a defender slides toward the ball,
# reaching MAX_SAG (fraction of the way to the ball) at SAG_START + SAG_SPAN feet. Placeholder.
SAG_START = 12.0
SAG_SPAN = 40.0
MAX_SAG = 0.4


def goal_side(man: Point, rim: Point, distance: float) -> Point:
    a = man.angle_to(rim)
    return Point(man.x + distance * math.cos(a), man.y + distance * math.sin(a))


def man_target(man: Point, ball: Point, rim: Point) -> Point:
    """Goal-side of `man`, pulled toward the help line the farther `man` is from the ball.

    The pull aims at the midpoint of ball and rim, not the ball itself, so the defender
    stands off the ball-man line (a flat triangle) and can keep both in view.
    """
    base = goal_side(man, rim, GUARD_DISTANCE)
    sag = min(max((man.distance_to(ball) - SAG_START) / SAG_SPAN, 0.0), MAX_SAG)
    help_x, help_y = (ball.x + rim.x) / 2, (ball.y + rim.y) / 2
    return Point(base.x + (help_x - base.x) * sag, base.y + (help_y - base.y) * sag)


def man_targets(state: GameState, defenders: tuple[Player, ...]) -> dict[str, Point]:
    ball = ball_position(state)
    return {d.id: man_target(d.man_seen or state.player(d.assignment).position, ball, state.basket)
            for d in defenders if d.assignment is not None}


# 2-3 zone home spots by defender number: (feet out from the rim toward half court, feet across).
# Guards at the elbows, forwards at the short corners, centre in front of the rim. Placeholder.
ZONE_2_3_SPOTS = {1: (12.0, 7.0), 2: (12.0, -7.0), 3: (4.0, -10.0), 4: (4.0, 10.0), 5: (5.0, 0.0)}
ZONE_SHIFT = 0.3  # fraction of the way each zone spot slides toward the ball


def zone_spot(rim: Point, out: float, across: float) -> Point:
    toward_half = 1.0 if rim.x < 47 else -1.0
    return Point(rim.x + out * toward_half, rim.y + across)


def zone_2_3_targets(state: GameState, defenders: tuple[Player, ...]) -> dict[str, Point]:
    """Shift every spot toward the ball; the defender nearest the ball steps out onto it."""
    ball = ball_position(state)
    targets = {}
    for d in defenders:
        home = zone_spot(state.basket, *ZONE_2_3_SPOTS[int(d.id.split("-")[1])])
        targets[d.id] = Point(home.x + (ball.x - home.x) * ZONE_SHIFT,
                              home.y + (ball.y - home.y) * ZONE_SHIFT)
    on_ball = min(targets, key=lambda pid: targets[pid].distance_to(ball))
    targets[on_ball] = goal_side(ball, state.basket, GUARD_DISTANCE)
    return targets


SchemeTargets = Callable[[GameState, tuple[Player, ...]], dict[str, Point]]
SCHEMES: dict[Scheme, SchemeTargets] = {Scheme.MAN: man_targets, Scheme.ZONE_2_3: zone_2_3_targets}


def apply_defense_call(state: GameState, cmd: SetDefense) -> tuple[GameState, Event]:
    state = replace(state, calls=state.calls.set(cmd.team, cmd.scheme))
    return state, DefenseSet(state.tick, str(cmd.team), str(cmd.scheme))


def update_defense_targets(state: GameState) -> GameState:
    """Set each defender's target from its team's current call."""
    defending = state.offense.opponent
    targets = SCHEMES[state.calls[defending]](state, state.team(defending))
    players = tuple(replace(p, target=targets[p.id]) if p.id in targets else p
                    for p in state.players)
    return replace(state, players=players)
