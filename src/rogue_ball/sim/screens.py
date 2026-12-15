"""Screens: the first contact in the sim.

A screener with `screen_for` heads for the spot SCREEN_OFFSET feet beside the defender of
the teammate he screens for, on `screen_side` (left / right of that teammate as he faces
the rim, or behind: the rim side of the defender). On arrival the screen is set and the screener stands still. An opponent
who moves into a set screener (within CONTACT, moving toward him) is held: he cannot move for SCREEN_HOLD
ticks if he saw the screener, BLINDSIDE_HOLD if he did not. Then he is past it: a screener
catches each defender once per screen. The screener's own defender is never held.
"""

import math
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.events import Event, Screened, ScreenSet
from rogue_ball.sim.state import GameState, Player
from rogue_ball.sim.vision import sees

SCREEN_OFFSET = 3.0  # feet beside the defender being screened (just out of contact)
CONTACT = 2.5  # feet: body contact with a set screener
SET_WITHIN = 0.75  # feet from the spot counts as arrived
SCREEN_HOLD = 8  # 0.4 s at 20 Hz: he saw it coming and fights through
BLINDSIDE_HOLD = 16  # 0.8 s: he never saw it


def guarding(state: GameState, player: Player) -> Player | None:
    """The opponent guarding `player`: his man defender, else the nearest opponent."""
    opponents = state.team(player.team.opponent)
    assigned = [d for d in opponents if d.assignment == player.id]
    if assigned:
        return assigned[0]
    return min(opponents, key=lambda d: d.position.distance_to(player.position), default=None)


def screen_spot(state: GameState, screener: Player) -> Point:
    """Beside the defender of the screened player, on the screen side."""
    screened = state.player(screener.screen_for)
    defender = guarding(state, screened)
    at = defender.position if defender is not None else screened.position
    if screener.screen_side == "behind":
        side = at.angle_to(state.basket)
    else:
        sign = 1 if screener.screen_side == "right" else -1
        side = screened.position.angle_to(state.basket) - sign * math.pi / 2
    return Point(at.x + SCREEN_OFFSET * math.cos(side), at.y + SCREEN_OFFSET * math.sin(side))


def hold_ticks(defender: Player, screener_at: Point) -> int:
    """How long a screen holds `defender`: longer when he does not see the screener."""
    return SCREEN_HOLD if sees(defender, screener_at) else BLINDSIDE_HOLD


def _moving_into(d: Player, at: Point) -> bool:
    """Within CONTACT of `at` and moving toward it."""
    dx, dy = at.x - d.position.x, at.y - d.position.y
    return (d.position.distance_to(at) <= CONTACT
            and dx * d.velocity.x + dy * d.velocity.y > 0.0)


def update_screens(state: GameState) -> tuple[GameState, list[Event]]:
    """Screeners head for their spot and set; defenders in contact with a set screen are held."""
    events: list[Event] = []
    players = {p.id: p for p in state.players}
    for s in state.players:
        if s.screen_for is None or s.screen_set:
            continue
        spot = screen_spot(state, s)
        if s.position.distance_to(spot) <= SET_WITHIN:
            players[s.id] = replace(s, screen_set=True, target=s.position,
                                     velocity=Point(0.0, 0.0))
            events.append(ScreenSet(state.tick, s.id, s.screen_for))
        else:
            players[s.id] = replace(s, target=spot)
    for s in list(players.values()):
        if not s.screen_set:
            continue
        for d in state.team(s.team.opponent):
            d = players[d.id]
            if d.assignment == s.id or d.screened_by == s.id:
                continue
            if _moving_into(d, s.position):
                hold = hold_ticks(d, s.position)
                players[d.id] = replace(d, held_until=state.tick + hold, screened_by=s.id,
                                        velocity=Point(0.0, 0.0))
                events.append(Screened(state.tick, d.id, s.id, hold))
    return replace(state, players=tuple(players[p.id] for p in state.players)), events


def end_screen(state: GameState, screener_id: str) -> GameState:
    """The screener leaves the screen; defenders it caught can be caught by him again later."""
    players = []
    for p in state.players:
        if p.id == screener_id:
            p = replace(p, screen_for=None, screen_set=False)
        elif p.screened_by == screener_id:
            p = replace(p, screened_by=None)
        players.append(p)
    return replace(state, players=tuple(players))
