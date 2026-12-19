"""Screens: the first contact in the sim.

A screener with `screen_for` heads for the spot SCREEN_OFFSET feet beside the defender of
the teammate he screens for, on `screen_side` (left / right of that teammate as he faces
the rim, or behind: the rim side of the defender). A ball screen (for the man with the
ball, left or right) is set off the handler instead, wherever he is: on the line from him
to his defender, no more than SCREEN_REACH from him, and SCREEN_OFFSET to the screen side,
so it sits on his man's top side whether the man plays up or sags, close enough to use
(user, 2026-12-18: the pick and pop's screen never met the ball handler). The handler is
never moved to it; he comes off it when he (or the autopilot) drives (sim/driving.py, off
his screener's hip: `off_the_hip`). A set ball screen the handler has moved away from (its
spot more than RESET off, and him not running at it) is lifted and set again where he is
now: a re-screen. On arrival the screen is set and the screener stands still. An opponent
who moves into a set screener (within CONTACT, his target beyond him) is held: he cannot move for SCREEN_HOLD
ticks if he saw the screener, BLINDSIDE_HOLD if he did not, for an average screener on a
defender his own weight. A heavier screener holds longer (weight ratio), and the screener's
screening against the defender's navigation (`navigation`: awareness to see it and pick
his way, on-ball D to fight over it; sim/profile.py) moves it either way: a good defender
loses a step on an average screen, a poor one loses his man. Then he
is past it: a screener catches each defender once per screen, and a held defender meets
no other screen until he moves again (two screens side by side used to trade him back
and forth every tick and pin him for seconds). The screener's own defender is never held.
Under a hedge or a blitz the screener's defender is up at the level calling it
(`defense.showing`): the ball's defender is warned, and fights over it as if he saw it.
A ball screen is talked through under any man coverage: the screener's defender, if he
sees the screener coming, calls it ("screen left!"), so the ball's defender is warned of it
too (user log steerplus.jsonl, 2026-12-18: drop guards were blindsided by every ball screen,
held a second, and gave up 9-16 ft pull-ups).
Once a blitz trap is on (sim/trap.py), the screen is jumped: the guard is not caught by it.
"""

import logging
import math

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.defense import showing
from rogue_ball.sim.events import Event, Screened, ScreenSet
from rogue_ball.sim.profile import edge
from rogue_ball.sim.state import BallHeld, GameState, Player
from rogue_ball.sim.vision import sees

log = logging.getLogger(__name__)

SCREEN_OFFSET = 3.0  # feet beside the defender being screened (just out of contact)
CONTACT = 2.5  # feet: body contact with a set screener
SET_WITHIN = 0.75  # feet from the spot counts as arrived
SCREEN_HOLD = 8  # 0.4 s at 20 Hz: he saw it coming and fights through
BLINDSIDE_HOLD = 16  # 0.8 s: he never saw it
SCREEN_K = 2.0  # screening vs navigation: x0.55 to x1.8 for 0.8 / 0.2 against an average
SHOULDER = 1.5  # feet: a run this close by the screener (an average handler's) leaves no way over
ROOM = 2.0  # feet of room past SHOULDER that let the handler's man slide over untouched
SCREEN_REACH = 4.0  # feet from the handler, at most, a ball screen is set (his man sagging deeper)
RESET = 3.0  # feet a set ball screen may be off its spot before it is lifted and set again
BERTH = 3.0  # feet wide of his screener's hip a handler with no feel for it comes off (`berth`)


def guarding(state: GameState, player: Player) -> Player | None:
    """The opponent guarding `player`: his man defender, else the nearest opponent."""
    opponents = state.team(player.team.opponent)
    assigned = [d for d in opponents if d.assignment == player.id]
    if assigned:
        return assigned[0]
    return min(opponents, key=lambda d: d.position.distance_to(player.position), default=None)


def ball_screen(state: GameState, screener: Player) -> bool:
    """He screens, left or right, for the man holding the ball (a hand-off giver's screen
    is set behind, and stands where the exchange was)."""
    ball = state.ball
    return (screener.screen_for is not None and screener.screen_side != "behind"
            and isinstance(ball, BallHeld) and ball.holder == screener.screen_for)


def screen_spot(state: GameState, screener: Player) -> Point:
    """Beside the defender of the screened player, on the screen side; for a ball screen,
    measured from the handler (no farther from him than SCREEN_REACH, toward his man); an
    off-ball screen at a spot (`screen_at`) is set there, for the screened man to run his
    man into it."""
    if screener.screen_at is not None:
        return screener.screen_at
    screened = state.player(screener.screen_for)
    defender = guarding(state, screened)
    at = defender.position if defender is not None else screened.position
    if ball_screen(state, screener):
        me = screened.position
        gap = me.distance_to(at)
        if gap == 0.0:
            at, gap = state.basket, me.distance_to(state.basket) or 1.0
        reach = min(gap, SCREEN_REACH)
        at = Point(me.x + (at.x - me.x) / gap * reach, me.y + (at.y - me.y) / gap * reach)
    if screener.screen_side == "behind":
        side = at.angle_to(state.basket)
    else:
        sign = 1 if screener.screen_side == "right" else -1
        side = screened.position.angle_to(state.basket) - sign * math.pi / 2
    return Point(at.x + SCREEN_OFFSET * math.cos(side), at.y + SCREEN_OFFSET * math.sin(side))


def set_ball_screen(state: GameState, holder: Player) -> Player | None:
    """The teammate with a ball screen set for `holder` that he has not yet come level
    with (no nearer the rim than the screener): one he can still come off."""
    rim = state.basket
    return next((s for s in state.team(holder.team)
                 if s.screen_set and s.screen_for == holder.id and ball_screen(state, s)
                 and holder.position.distance_to(rim) > s.position.distance_to(rim)), None)


def berth(handler: Player) -> float:
    """Feet wide of his screener's hip the handler comes off: shoulder to shoulder for a
    handler with the handle to turn the corner tight and the feel to set his man up for it,
    BERTH wide for one with neither, a lane his man goes over the top through untouched."""
    use = (handler.profile.handle + handler.profile.awareness) / 2
    return BERTH * min(1.0, max(0.0, 1.0 - use))


def off_the_hip(state: GameState, handler: Player, screener: Player) -> Point:
    """Where the handler passes his screener: `berth` feet to the side of him, square to
    his run, on the side away from his own defender (the side the screen walls him off)."""
    at, me = screener.position, handler.position
    run = me.distance_to(at)
    guard = next((d for d in state.team(handler.team.opponent)
                  if d.assignment == handler.id), None)
    if guard is None or run == 0.0:
        return at
    nx, ny = -(at.y - me.y) / run, (at.x - me.x) / run  # square to his run
    if nx * (at.x - guard.position.x) + ny * (at.y - guard.position.y) < 0.0:
        nx, ny = -nx, -ny
    wide = berth(handler)
    return Point(at.x + nx * wide, at.y + ny * wide)


def _running_at(runner: Player, screener: Player) -> bool:
    """His run (position to target) heads toward the screener: he is coming off it."""
    tx, ty = runner.target.x - runner.position.x, runner.target.y - runner.position.y
    sx, sy = screener.position.x - runner.position.x, screener.position.y - runner.position.y
    return math.hypot(tx, ty) > SET_WITHIN and tx * sx + ty * sy > 0.0


def hold_ticks(defender: Player, screener: Player, warned: bool = False) -> int:
    """How long a screen holds `defender`: longer when he does not see the screener (and
    was not `warned` of it, nor is chasing his man off it: sim/chase.py), when the screener
    outweighs him, and when the screener's craft beats his `navigation`."""
    chasing = defender.chase is not None  # reading it off the ball (sim/chase.py): he knows
    base = SCREEN_HOLD if warned or chasing or sees(defender, screener.position) else BLINDSIDE_HOLD
    weight = screener.body.weight_lb / defender.body.weight_lb
    craft = edge(screener.profile.screening, navigation(defender), SCREEN_K)
    return max(1, round(base * weight * craft))


def navigation(defender: Player) -> float:
    """How well `defender` gets through a screen, 0..1: his awareness (seeing it, picking
    the way round) and his on-ball D (fighting over it, staying attached), equally."""
    return (defender.profile.awareness + defender.profile.on_ball_d) / 2


def warned(state: GameState, defender: Player, screener: Player) -> bool:
    """`defender` guards the man `screener` screens for, and the screener's defender is
    showing on it (hedge, blitz), calling it out."""
    if defender.assignment != screener.screen_for:
        return False
    return any(b.assignment == screener.id and (showing(state, b) or talks(state, b, screener))
               for b in state.team(defender.team))


def talks(state: GameState, big: Player, screener: Player) -> bool:
    """`big` guards `screener`, who is screening for the ball, and sees him: he calls it out."""
    ball = state.ball
    return (isinstance(ball, BallHeld) and ball.holder == screener.screen_for
            and sees(big, screener.position))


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
    """Screeners head for their spot; one who reaches it sets the screen and stands still.
    A set ball screen the handler has left behind (RESET off its spot, him not running at
    it) is lifted, and the screener follows him to set it again."""
    events: list[Event] = []
    players = []
    for s in state.players:
        if s.screen_set and ball_screen(state, s) \
                and s.position.distance_to(screen_spot(state, s)) > RESET \
                and not _running_at(state.player(s.screen_for), s):
            log.debug("tick %d %s re-screens for %s", state.tick, s.id, s.screen_for)
            s = replace(s, screen_set=False)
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
                ball = state.ball
                if (d.assignment == s.screen_for and isinstance(ball, BallHeld)
                        and ball.holder == s.screen_for):  # a ball screen: tight or wide
                    hold = max(1, round(hold * squeeze(state, s)))
                players[d.id] = replace(d, held_until=state.tick + hold,
                                        screened_by=d.screened_by + (s.id,),
                                        velocity=Point(0.0, 0.0))
                events.append(Screened(state.tick, d.id, s.id, hold))
    return replace(state, players=tuple(players[p.id] for p in state.players)), events


def squeeze(state: GameState, screener: Player) -> float:
    """How much of the hold the screened man's run leaves his defender: all of it when he
    comes off shoulder to shoulder (his line runs within SHOULDER of the screener), less
    the more room he leaves between them to go over the top, none past SHOULDER + ROOM.
    His line is his run to his target (intent, as `_moving_into`), wherever he runs it,
    but no tighter than his `berth`: a steer cannot give a handler feel he lacks."""
    runner = state.player(screener.screen_for)
    at, to = runner.position, runner.target
    length = at.distance_to(to)
    if length == 0.0:
        return 1.0
    across = abs((to.x - at.x) * (screener.position.y - at.y)
                 - (to.y - at.y) * (screener.position.x - at.x)) / length
    across = max(across, berth(runner))  # however tight he is steered, his feel sets his line
    return max(0.0, 1.0 - max(0.0, across - SHOULDER) / ROOM)


def end_screen(state: GameState, screener_id: str) -> GameState:
    """The screener leaves the screen; defenders it caught can be caught by him again later."""
    players = []
    for p in state.players:
        if p.id == screener_id:
            p = replace(p, screen_for=None, screen_set=False, screen_at=None)
        elif screener_id in p.screened_by:
            p = replace(p, screened_by=tuple(i for i in p.screened_by if i != screener_id))
        elif p.came_off == screener_id:
            p = replace(p, came_off=None)
        players.append(p)
    return replace(state, players=tuple(players))
