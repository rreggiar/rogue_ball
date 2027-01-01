"""Screens: the first contact in the sim.

A screener with `screen_for` heads for the spot SCREEN_OFFSET feet beside the defender of
the teammate he screens for, on `screen_side` (left / right of that teammate as he faces
the rim, or behind: the rim side of the defender). A ball screen (for the man with the
ball, left or right) is set off the handler instead, wherever he is: on the line from him
to his defender, no more than SCREEN_REACH from him, and SCREEN_OFFSET to the screen side,
so it sits on his man's top side whether the man plays up or sags, close enough to use
(user, 2026-12-18: the pick and pop's screen never met the ball handler). SCREEN_REACH was
4 feet: a man sagging 6 feet off was screened in the air in front of him (user, 2026-12-29),
and held on 3% of used screens. The handler is
never moved to it; he comes off it when he (or the autopilot) drives (sim/driving.py, off
his screener's hip: `off_the_hip`). A set ball screen the handler has moved away from (its
spot more than RESET off, and him not running at it) is lifted and set again where he is
now: a re-screen. On arrival the screen is set and the screener stands still, his body a
short wall squared across the path he means to block (`screen_facing`): square to the
screened man's defender, who must go through him to follow his man. A
screener short of an average one's screening and awareness turns it off square, up to
SKEW, leaving a seam over the top (`facing`). An opponent
within CONTACT of a set screener whose path (position to target) crosses the wall's line
within its span (the screener's body radius plus his own: shoulder meets shoulder) is
caught (user, 2026-12-25: screen angle; before, any path into a circle around him was);
one moving along its face or around its end slips by. Caught, he is not frozen: the
screener is a braced body (sim/contact.py: STANCE times his weight, more the better his
screening) and the defender is blocked for as long as he pushes into him. He gets free by
going round (`round_screen`: the way round is the geometry, `over_spot`), wider the worse
his `navigation` (awareness to see it and pick his way, on-ball D to fight over it;
sim/profile.py); one who neither sees the screener nor knows of it (`knows_of`) runs
straight into him. A screener catches each defender once per screen (the event), and the
screener's own defender is never caught. `hold_ticks` is the autopilot's estimate of the
time a screen costs a defender (sim/autopilot.py), not a freeze.
Under a hedge or a blitz the screener's defender is up at the level calling it
(`defense.showing`): the ball's defender is warned, and fights over it as if he saw it.
A ball screen is talked through under any man coverage: the screener's defender, if he
sees the screener coming, calls it ("screen left!"), so the ball's defender is warned of it
too (user log steerplus.jsonl, 2026-12-18: drop guards were blindsided by every ball screen,
held a second, and gave up 9-16 ft pull-ups).
A guard going under it (sim/chase.py) steps beneath the screener, so his path does not
cross the wall; a blitz trap (sim/trap.py) sends him at the handler, and whether he meets the
screener on the way is his path. Neither is exempt from the wall: the geometry decides.
"""

import logging
import math
from itertools import pairwise

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import FlipScreen
from rogue_ball.sim.defense import screen_side_angle, showing
from rogue_ball.sim.events import CommandRejected, Event, Screened, ScreenFlipped, ScreenSet
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.gait import run_speed
from rogue_ball.sim.profile import AVERAGE, edge
from rogue_ball.sim.state import BallHeld, GameState, Player
from rogue_ball.sim.vision import sees

log = logging.getLogger(__name__)

SCREEN_OFFSET = 3.0  # feet beside the defender being screened (just out of contact)
CONTACT = 2.5  # feet: body contact with a set screener
SET_WITHIN = 0.75  # feet from the spot counts as arrived
STANDING = 3.0  # feet per second: a body slower than this stands in a way round. Placeholder
SCREEN_HOLD = 8  # ticks a screen costs a defender who saw it coming (`hold_ticks` estimate)
BLINDSIDE_HOLD = 16  # ticks it costs one who never saw it (`hold_ticks` estimate)
SCREEN_K = 2.0  # screening vs navigation: x0.55 to x1.8 for 0.8 / 0.2 against an average
SHOULDER = 1.5  # feet: a run this close by the screener (an average handler's) leaves no way over
ROOM = 2.0  # feet of room past SHOULDER that let the handler's man slide over untouched
SCREEN_REACH = 8.0  # feet from the handler, at most, a ball screen is set (his man sagging deeper). Placeholder
RESET = 3.0  # feet a set ball screen may be off its spot before it is lifted and set again
BERTH = 3.0  # feet wide of his screener's hip a handler with no feel for it comes off (`berth`)
SKEW = math.radians(40.0)  # off square at the worst screener's set, none from an average one up. Placeholder
TOP_SIDE = 1.0  # feet off the handler toward the screen side: his man there has iced the screen. Placeholder
ROUND_WIDE = 1.5  # placeholder feet: the worst navigator's extra berth going round a screener
BACK_LEAD = 0.5  # placeholder seconds: a back screen for a roller is set this far ahead of him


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
    side = _side_angle(state, screener, screened, at)
    return Point(at.x + SCREEN_OFFSET * math.cos(side), at.y + SCREEN_OFFSET * math.sin(side))


def _side_angle(state: GameState, screener: Player, screened: Player, at: Point) -> float:
    """The way from the screened man's defender (at `at`) to the screen: the rim side for a
    screen behind, else square to the screened man's line to the rim, on the screen side."""
    if screener.screen_side == "behind":
        return at.angle_to(state.basket)
    return screen_side_angle(state, screened, screener.screen_side)


def square_to(state: GameState, screener: Player) -> float:
    """The way a squared screen walls a defender off: from the screened man's defender to
    the screener (he squares up to the man he screens), or with no defender apart from
    him, the screen side (`_side_angle`)."""
    screened = state.player(screener.screen_for)
    defender = guarding(state, screened)
    at = defender.position if defender is not None else screened.position
    if at.distance_to(screener.position) > 0.0:
        return at.angle_to(screener.position)
    return _side_angle(state, screener, screened, at)


def facing(state: GameState, screener: Player) -> float:
    """How he sets his screen (`square_to`), turned off square by up to SKEW, by how far
    his screening and awareness fall short of an average screener's. He turns his face
    away from the man he screens for, so it runs along the defender's way over the top
    (between them): a poor screener leaves that seam."""
    square = square_to(state, screener)
    craft = (screener.profile.screening + screener.profile.awareness) / 2
    off = SKEW * max(0.0, AVERAGE - craft) / AVERAGE
    toward = screener.position.angle_to(state.player(screener.screen_for).position)
    return square - math.copysign(off, wrap_angle(toward - square))


def wall_facing(screener: Player, state: GameState) -> float:
    """The way his set screen walls: as he set it, or (a screen set by hand) square."""
    if screener.screen_facing is not None:
        return screener.screen_facing
    return square_to(state, screener)


def set_ball_screen(state: GameState, holder: Player) -> Player | None:
    """The teammate with a ball screen set for `holder` that he has not yet come level
    with (no nearer the rim than the screener): one he can still come off."""
    rim = state.basket
    return next((s for s in state.team(holder.team)
                 if s.screen_set and s.screen_for == holder.id and ball_screen(state, s)
                 and holder.position.distance_to(rim) > s.position.distance_to(rim)), None)


def iced(state: GameState, handler: Player, screener: Player) -> bool:
    """The handler's own man has jumped the screen: he stands top side, more than TOP_SIDE
    feet off the handler toward the screen side, so the way to the screener runs through
    him. Wherever the call put him, a man there takes the screen away."""
    guard = guarding(state, handler)
    if guard is None or screener.screen_side not in ("left", "right"):
        return False
    a = screen_side_angle(state, handler, screener.screen_side)
    off = guard.position.x - handler.position.x, guard.position.y - handler.position.y
    return off[0] * math.cos(a) + off[1] * math.sin(a) > TOP_SIDE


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


def blocks(screener: Player, d: Player, to: Point) -> bool:
    """The screener's body stands on `d`'s line to `to`: he is between them, and the line
    passes within their two body radii of him."""
    ax, ay = d.position.x, d.position.y
    bx, by = to.x - ax, to.y - ay
    length2 = bx * bx + by * by
    if length2 == 0.0:
        return False
    sx, sy = screener.position.x - ax, screener.position.y - ay
    along = (sx * bx + sy * by) / length2
    if not 0.0 < along < 1.0:
        return False
    return abs(bx * sy - by * sx) / math.sqrt(length2) < screener.body.radius + d.body.radius


def round_spots(screener: Player, d: Player) -> tuple[Point, Point]:
    """The two ways round the screener for `d`: beside him, square off `d`'s line to him,
    one each side, clear of his body by a berth that a poor navigator swings up to
    ROUND_WIDE wider (`navigation`)."""
    rx, ry = screener.position.x - d.position.x, screener.position.y - d.position.y
    r = math.hypot(rx, ry) or 1.0
    px, py = -ry / r, rx / r  # square to his line to the screener
    clear = screener.body.radius + d.body.radius + ROUND_WIDE * (1.0 - navigation(d))
    at = screener.position
    return (Point(at.x + px * clear, at.y + py * clear),
            Point(at.x - px * clear, at.y - py * clear))


def over_spot(state: GameState, screener: Player, d: Player, to: Point) -> Point:
    """The way round the screener `d` takes to `to`: the shorter of the two (`round_spots`)
    that no other body stands in (one on the move will be gone: STANDING); if a body stands in both, the shorter (he meets it).
    Where he is going is his technique's (`to`: sim/chase.py); the way round is the
    geometry: a stacked second screener or a teammate shuts a side."""
    def length(spot: Point) -> float:
        return d.position.distance_to(spot) + spot.distance_to(to)

    def free(spot: Point) -> bool:
        return all(spot.distance_to(o.position) >= o.body.radius + d.body.radius
                   for o in state.players if o.id not in (d.id, screener.id)
                   and math.hypot(o.velocity.x, o.velocity.y) < STANDING)

    ways = sorted(round_spots(screener, d), key=length)
    return next((w for w in ways if free(w)), ways[0])


def round_screen(state: GameState, p: Player) -> Point:
    """Where `p` heads this tick: round the nearest set screen of the other side's that
    stands on his line to his target (`blocks`) and that he sees or knows is there
    (`knows_of`), the shorter free way (`over_spot`) to where he is going: his man, if he
    is fighting over it on his man's path (his technique, sim/chase.py: anything but
    under), else his target; with no screen in his way, his target. One he does not know of
    he runs into (sim/contact.py)."""
    walls = [s for s in state.players
             if s.screen_set and s.team is not p.team and blocks(s, p, p.target)
             and (sees(p, s.position) or knows_of(state, p, s))]
    if not walls:
        return p.target
    s = min(walls, key=lambda s: s.position.distance_to(p.position))
    over = p.chase not in (None, "under") and p.assignment is not None
    return over_spot(state, s, p, state.player(p.assignment).position if over else p.target)

def knows_of(state: GameState, defender: Player, screener: Player) -> bool:
    """`defender` knows a set screen of `screener` is there though he may not see it: he
    was warned of it (`warned`) or is reading it off the ball (sim/chase.py)."""
    return (screener.screen_set and screener.team is not defender.team
            and (defender.chase is not None or warned(state, defender, screener)))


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


def walled(d: Player, screener: Player, facing: float) -> bool:
    """Within CONTACT of the screener and trying to go through his wall: the line from `d`
    toward his target (intent, not velocity: body contact has already stopped him running
    into it) crosses the wall, the line through the screener square to `facing`, ahead of
    him and within the screener's body radius plus his own of its middle."""
    at = screener.position
    if d.position.distance_to(at) > CONTACT:
        return False
    nx, ny = math.cos(facing), math.sin(facing)
    tx, ty = d.target.x - d.position.x, d.target.y - d.position.y
    dx, dy = at.x - d.position.x, at.y - d.position.y
    closing = tx * nx + ty * ny  # his run across the wall's line
    if abs(closing) < 1e-9:
        return False  # along its face
    ahead = (dx * nx + dy * ny) / closing  # runs (target - position) to reach the line
    if ahead < 0.0:
        return False  # moving away from it
    hx, hy = d.position.x + ahead * tx - at.x, d.position.y + ahead * ty - at.y
    return abs(-ny * hx + nx * hy) <= screener.body.radius + d.body.radius


def catches(state: GameState, d: Player, screener: Player, path: list[Point]) -> bool:
    """Whether `screener`'s screen catches `d` running `path` (from where he stands, each
    point his target in turn), as `catch_on_screens` plays it: one it has caught already
    is caught while the screener stands on his way (`blocks`); else the first point of
    his run within CONTACT of the screener, running at the end of that leg, meets the
    wall (`walled`). He runs a leg the screener stands on round him, the shorter free way
    (`over_spot`), if he sees the screener or knows of the screen (`round_screen`).
    The autopilot's estimate (user, 2027-01-01: it priced every screen as catching its
    man; hand-offs caught 35%, off-ball reads 21%)."""
    if screener.id in d.screened_by:
        return blocks(screener, d, path[-1])
    wall = wall_facing(screener, state)
    aware = sees(d, screener.position) or knows_of(state, d, screener)
    for a, b in pairwise([d.position, *path]):
        legs = [a, b]
        runner = replace(d, position=a, target=b)
        if aware and blocks(screener, runner, b):
            legs = [a, over_spot(state, screener, runner, b), b]
        for p, q in pairwise(legs):
            at = _meets(p, q, screener.position, CONTACT)
            if at is not None:
                return walled(replace(d, position=at, target=b), screener, wall)
    return False


def _meets(a: Point, b: Point, centre: Point, radius: float) -> Point | None:
    """The first point of the run from `a` to `b` within `radius` of `centre`, if any."""
    dx, dy = b.x - a.x, b.y - a.y
    fx, fy = a.x - centre.x, a.y - centre.y
    far = fx * fx + fy * fy - radius * radius
    if far <= 0.0:
        return a
    length2 = dx * dx + dy * dy
    half = fx * dx + fy * dy
    disc = half * half - length2 * far
    if length2 == 0.0 or disc < 0.0:
        return None
    t = (-half - math.sqrt(disc)) / length2
    return Point(a.x + t * dx, a.y + t * dy) if 0.0 <= t <= 1.0 else None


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
            s = replace(s, screen_set=False, screen_facing=None)
        if s.screen_for is not None and not s.screen_set:
            spot = screen_spot(state, s)
            if waits_for_roll(state, s, spot):
                s = replace(s, target=s.position)
            elif s.position.distance_to(spot) <= SET_WITHIN:
                wall = facing(state, s)
                s = replace(s, screen_set=True, screen_facing=wall, target=s.position,
                            velocity=Point(0.0, 0.0))
                log.debug("tick %d %s sets for %s facing %.0f deg (square %.0f)", state.tick,
                          s.id, s.screen_for, math.degrees(wall),
                          math.degrees(square_to(state, s)))
                events.append(ScreenSet(state.tick, s.id, s.screen_for))
            else:
                s = replace(s, target=spot)
        players.append(s)
    return replace(state, players=tuple(players)), events


def waits_for_roll(state: GameState, screener: Player, spot: Point) -> bool:
    """A back screen for a roller (`behind`, the man he screens for rolling) is timed to the
    roll: the screener waits where he is, outside the lane and so with no three-second
    count running, until his run to the spot takes no more than BACK_LEAD less than the
    roller's dive there at his pace. Then he steps in and is set as the roll arrives, the
    roller's big turning to chase him into it. Gone at once (Spain vs drop, seed 1,
    fix/deeper-arc-spots, 2026-12-29), he stood in the lane from tick 90, set at 101 and
    cleared the lane at 109 (`three_seconds.clear_the_lane`), before the roller came by
    at 112. One already in the lane goes straight on."""
    runner = state.player(screener.screen_for)
    if screener.screen_side != "behind" or not runner.rolling:
        return False
    if court.foot_in_paint(screener.position, state.basket):
        return False
    mine = screener.position.distance_to(spot) / run_speed(screener)
    his = runner.position.distance_to(spot) / runner.max_speed
    return his - mine > BACK_LEAD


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
            if d.assignment == s.id or s.id in d.screened_by or d.held_until > state.tick:
                continue
            if walled(d, s, wall_facing(s, state)):  # he met the wall: the contact is the screen
                players[d.id] = replace(d, screened_by=d.screened_by + (s.id,))
                events.append(Screened(state.tick, d.id, s.id))
    return replace(state, players=tuple(players[p.id] for p in state.players)), events


def squeeze(state: GameState, screener: Player) -> float:
    """How much of the hold the screened man's run leaves his defender: all of it when he
    comes off shoulder to shoulder (his line runs within SHOULDER of the screener), less
    the more room he leaves between them to go over the top, none past SHOULDER + ROOM.
    His line is his run to his target (intent, as `walled`), wherever he runs it,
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


FLIPPED_SIDE = {"left": "right", "right": "left"}


def flip_screen(state: GameState, cmd: FlipScreen) -> tuple[GameState, Event]:
    """The `FlipScreen` command: his ball screen comes off its spot and goes to the
    handler's other side, to be set there (`set_screens`). Once per screen."""
    s = state.player(cmd.screener)
    if not ball_screen(state, s) or s.screen_side not in FLIPPED_SIDE:
        return state, CommandRejected(state.tick, repr(cmd), "he sets no ball screen to flip")
    if s.screen_flipped:
        return state, CommandRejected(state.tick, repr(cmd), "he has flipped this screen")
    side = FLIPPED_SIDE[s.screen_side]
    flipped = replace(s, screen_side=side, screen_set=False, screen_facing=None,
                      screen_flipped=True)
    log.debug("tick %d %s flips his screen for %s to the %s", state.tick, s.id, s.screen_for, side)
    players = tuple(flipped if p.id == s.id else p for p in state.players)
    return replace(state, players=players), ScreenFlipped(state.tick, s.id, s.screen_for, side)


def end_screen(state: GameState, screener_id: str) -> GameState:
    """The screener leaves the screen; defenders it caught can be caught by him again later."""
    players = []
    for p in state.players:
        if p.id == screener_id:
            p = replace(p, screen_for=None, screen_set=False, screen_at=None, screen_facing=None,
                        screen_flipped=False)
        elif screener_id in p.screened_by:
            p = replace(p, screened_by=tuple(i for i in p.screened_by if i != screener_id))
        elif p.came_off == screener_id:
            p = replace(p, came_off=None)
        players.append(p)
    return replace(state, players=tuple(players))
