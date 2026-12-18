"""Screens: the first contact in the sim.

A screener with `screen_for` heads for the spot SCREEN_OFFSET feet beside the defender of
the teammate he screens for, on `screen_side` (left / right of that teammate as he faces
the rim, or behind: the rim side of the defender). On arrival the screen is set and the screener stands still. An opponent
who moves into a set screener (within CONTACT, his target beyond him) is held: he cannot move for SCREEN_HOLD
ticks if he saw the screener, BLINDSIDE_HOLD if he did not, for an average screener on a
defender his own weight. A heavier screener holds longer (weight ratio), and the screener's
screening against the defender's awareness (sim/profile.py) moves it either way. Then he
is past it: a screener catches each defender once per screen, and a held defender meets
no other screen until he moves again (two screens side by side used to trade him back
and forth every tick and pin him for seconds). The screener's own defender is never held.
Under a hedge or a blitz the screener's defender is up at the level calling it
(`defense.showing`): the ball's defender is warned, and fights over it as if he saw it.
Once a blitz trap is on (sim/trap.py), the screen is jumped: the guard is not caught by it.
"""

import math
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.defense import showing
from rogue_ball.sim.events import Event, Screened, ScreenSet
from rogue_ball.sim.profile import edge, tilt
from rogue_ball.sim.state import GameState, Player
from rogue_ball.sim.vision import sees

SCREEN_OFFSET = 3.0  # feet beside the defender being screened (just out of contact)
CONTACT = 2.5  # feet: body contact with a set screener
SET_WITHIN = 0.75  # feet from the spot counts as arrived
SCREEN_HOLD = 8  # 0.4 s at 20 Hz: he saw it coming and fights through
BLINDSIDE_HOLD = 16  # 0.8 s: he never saw it
SCREEN_K = 1.0  # screening vs awareness
CHASE_K = 1.5  # off-ball screens: hold x1.57 to x0.64 by the chaser's on_ball_d, 0.2 to 0.8


def guarding(state: GameState, player: Player) -> Player | None:
    """The opponent guarding `player`: his man defender, else the nearest opponent."""
    opponents = state.team(player.team.opponent)
    assigned = [d for d in opponents if d.assignment == player.id]
    if assigned:
        return assigned[0]
    return min(opponents, key=lambda d: d.position.distance_to(player.position), default=None)


def screen_spot(state: GameState, screener: Player) -> Point:
    """Beside the defender of the screened player, on the screen side; an off-ball screen
    at a spot (`screen_at`) is set there, for the screened man to run his man into it."""
    if screener.screen_at is not None:
        return screener.screen_at
    screened = state.player(screener.screen_for)
    defender = guarding(state, screened)
    at = defender.position if defender is not None else screened.position
    if screener.screen_side == "behind":
        side = at.angle_to(state.basket)
    else:
        sign = 1 if screener.screen_side == "right" else -1
        side = screened.position.angle_to(state.basket) - sign * math.pi / 2
    return Point(at.x + SCREEN_OFFSET * math.cos(side), at.y + SCREEN_OFFSET * math.sin(side))


def hold_ticks(defender: Player, screener: Player, warned: bool = False) -> int:
    """How long a screen holds `defender`: longer when he does not see the screener (and
    was not `warned` of it, nor is chasing his man off it), when the screener outweighs him, and when the screener's
    craft beats his awareness; off the ball (a screen at a spot), shorter the better his
    on_ball_d, chasing through it."""
    chasing = defender.chase is not None  # reading it off the ball (sim/chase.py): he knows
    base = SCREEN_HOLD if warned or chasing or sees(defender, screener.position) else BLINDSIDE_HOLD
    weight = screener.body.weight_lb / defender.body.weight_lb
    craft = edge(screener.profile.screening, defender.profile.awareness, SCREEN_K)
    if screener.screen_at is not None:  # off the ball he is chasing: legs and feet get him through
        craft /= tilt(defender.profile.on_ball_d, CHASE_K)
    return max(1, round(base * weight * craft))


def warned(state: GameState, defender: Player, screener: Player) -> bool:
    """`defender` guards the man `screener` screens for, and the screener's defender is
    showing on it (hedge, blitz), calling it out."""
    return defender.assignment == screener.screen_for and any(
        b.assignment == screener.id and showing(state, b) for b in state.team(defender.team))


def jumped(state: GameState, defender: Player, screener: Player) -> bool:
    """A blitz has jumped the screen: the screener's defender is trapping the man it is
    for, with `defender`, that man's guard, so he is on the ball, not going round it."""
    t = state.trapping
    return (t is not None and not t.double and t.holder == screener.screen_for
            and defender.assignment == t.holder and t.trapper is not None
            and state.player(t.trapper).assignment == screener.id)


def _moving_into(d: Player, at: Point) -> bool:
    """Within CONTACT of `at` and trying to go through it: his target lies beyond it.
    (Intent, not velocity: body contact has already stopped him running into it.)"""
    dx, dy = at.x - d.position.x, at.y - d.position.y
    tx, ty = d.target.x - d.position.x, d.target.y - d.position.y
    return d.position.distance_to(at) <= CONTACT and dx * tx + dy * ty > 0.0


def set_screens(state: GameState) -> tuple[GameState, list[Event]]:
    """Screeners head for their spot; one who reaches it sets the screen and stands still."""
    events: list[Event] = []
    players = []
    for s in state.players:
        if s.screen_for is not None and not s.screen_set:
            spot = screen_spot(state, s)
            if s.position.distance_to(spot) <= SET_WITHIN:
                s = replace(s, screen_set=True, target=s.position, velocity=Point(0.0, 0.0))
                events.append(ScreenSet(state.tick, s.id, s.screen_for))
            else:
                s = replace(s, target=spot)
        players.append(s)
    return replace(state, players=tuple(players)), events


def catch_on_screens(state: GameState) -> tuple[GameState, list[Event]]:
    """Defenders running into a set screen are held (once per screen each).
    Runs after switches, so a defender who switched it is never caught by it."""
    events: list[Event] = []
    players = {p.id: p for p in state.players}
    for s in state.players:
        if not s.screen_set:
            continue
        for d in state.team(s.team.opponent):
            d = players[d.id]
            if d.assignment == s.id or s.id in d.screened_by or d.held_until > state.tick \
                    or jumped(state, d, s):
                continue
            if _moving_into(d, s.position):
                hold = hold_ticks(d, s, warned(state, d, s))
                players[d.id] = replace(d, held_until=state.tick + hold,
                                        screened_by=d.screened_by + (s.id,),
                                        velocity=Point(0.0, 0.0))
                events.append(Screened(state.tick, d.id, s.id, hold))
    return replace(state, players=tuple(players[p.id] for p in state.players)), events


def end_screen(state: GameState, screener_id: str) -> GameState:
    """The screener leaves the screen; defenders it caught can be caught by him again later."""
    players = []
    for p in state.players:
        if p.id == screener_id:
            p = replace(p, screen_for=None, screen_set=False, screen_at=None)
        elif screener_id in p.screened_by:
            p = replace(p, screened_by=tuple(i for i in p.screened_by if i != screener_id))
        players.append(p)
    return replace(state, players=tuple(players))
