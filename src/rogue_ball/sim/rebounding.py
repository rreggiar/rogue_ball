"""Rebounds on the floor: a miss comes off the rim on its path and players race to it.

On a miss the ball comes off the rim and the board on a path (sim/ball_path.py, made in
sim/carom.py): off the rim, through the air, bouncing and rolling. Longer shots come off
faster and carom longer; a miss from the side mostly goes on to the far side, a straight
one mostly comes back. `end` (the landing spot below) is where an average man could first
take it (sim/carom.py). Every loose ball, a miss, a block, a strip, a tip or a missed pass,
is on a path, and goes to the first hand on it. Each man runs to meet it (`meet_spot`): the
first tick ahead it is down within his fingertips on a jump and his run, at his effort
(sim/gait.py), gets him under it, so he runs ahead of a ball rolling away. If it touches
the floor out of bounds first, it is out off whoever touched it last: a miss is the other
team's ball, a block the shooting team's (a team rebound either way), a strip or a tip
the offense's, a missed pass the defense's (`out_of_bounds`).

Who goes for it is each player's own read of the carom (`crashers`), not a radius around
the landing spot (that sent four or five a side). A man goes if he is near where it comes
down: the back half of its flight, from DROP_FROM of the way out to the landing spot,
within PATH_RANGE (stretched by his rebounding and motor). A man under the rim is under
the ball only while it is still above everyone's reach. A big (glass.BIGS) also goes for
any paint board (PAINT_BOARD). Once he goes, he keeps going. The rest have other jobs:

- the shooting team: only the crashers under its glass call (sim/glass.py) read the
  carom; the call's lever is how many are in close when it comes off. The shooter
  follows his shot if the call has him crash. A crasher the carom is not coming to gets
  back with the safeties;
- the defending team: its nearest man always goes. Of the rest, the outlet man
  (sim/breaks.py) releases to the outlet spot on the ball's side, and on a push the 2 and
  3 leak for their corner lanes at the other end; anyone else stays with the scheme,
  between his man and the rim.

Every loose ball is the board: whoever's hands it comes to. Each tick it is playable,
anyone who has read it (`reads_it`: a miss from when the shot went up; anything else once
he has seen it come loose, sim/miss_read.py) with a hand on it (`depth`: his arm, half his
wingspan, from his shoulder, his shoulder up as far as his vertical) tries to secure it,
the deeper inside his reach the surer, by his hands, and on a board (a miss or a block)
by his rebounding (`secure_chance`); one of those who do gets it, the surer the likelier.
Taken on the run, he pulls up. So position is the bodies': who is under it, in front
(sim/boxout.py), long and up when it comes down. On a board a defender's chance is
multiplied by BOARD_EDGE, the inside position the bodies do not yet carry, a residual fit
to the NBA (docs/working_plan.md, geometric boards): about a quarter of live misses, and
.10-.12 off a missed free throw, where the defense stands on the low lane spots
(sim/fouls.py) and boxes out from them. (It replaced a roll among everyone within
CONTEST_RANGE with DEFENSIVE_EDGE 4.5; until feature/loose-hands blocks, strips, tips and
loose passes were still rolled that way, among everyone within GRAB_RANGE 2.5 ft once the
ball was down.)

An offensive rebound keeps the possession and the rest of the offense spreads out again;
a defensive rebound changes possession where the rebounder stands.

A race (BallLoose `passed_by`, a missed pass, sim/passing.py; `stripped_by`, a strip or a
tip, sim/carom.py) has no inside position (no BOARD_EDGE) and nobody boxes out. Each
team's nearest man who has read it goes for it, and anyone it is coming to
(`goes_for_it`); the rest stay with their jobs. A defender who gets a loose pass is a
turnover (LooseBallRecovered); one who gets a strip or a tip is the steal (BallStripped,
credited to the stripper whoever picks it up); the offense getting it keeps the ball and
the shot clock running (sim/shot_clock.py).
"""

import logging
import math
import random

from rogue_ball.court import FOOT, Point, keep_inside
from rogue_ball.fastcopy import replace
from rogue_ball.sim import hands
from rogue_ball.sim.ball_path import BALL_RADIUS, BallPath
from rogue_ball.sim.breaks import corner_lane, outlet_man, outlet_spot_at
from rogue_ball.sim.carom import carom  # noqa: F401  (made here before sim/carom.py)
from rogue_ball.sim.events import (
    BallStripped,
    Event,
    KnockedOut,
    LooseBallRecovered,
    OutOfBounds,
    PossessionStarted,
    Rebound,
    TeamRebound,
)
from rogue_ball.sim.gait import effort
from rogue_ball.sim.glass import BIGS, back_targets, glass_roles
from rogue_ball.sim.hands import vertical
from rogue_ball.sim.inbound import nearest_line_spot
from rogue_ball.sim.miss_read import has_read
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.setup import BASKETS
from rogue_ball.sim.shot_clock import dead_ball_kept, dead_ball_turnover, remaining
from rogue_ball.sim.state import (
    BallHeld,
    BallLoose,
    GameState,
    Pace,
    Player,
    Team,
    ball_position,
)

DROP_FROM = 0.5  # of the carom's flight: from here on it is coming down within reach
PATH_RANGE = 6.0  # feet from where the carom comes down (`path_distance`): an average man this close goes for it
PAINT_BOARD = 10.0  # feet from the rim: a carom this short is the bigs' to contest
MEET_WITHIN = 6.0  # seconds of its path a chaser looks ahead for where he can meet it (carom.COMES_DOWN_WITHIN)
REBOUNDING_K = 1.0
MOTOR_K = 0.5
HANDS_K = 1.0  # hands rating: securing a ball he has a hand on, x0.61 worst .. x1.65 best
BOARD_EDGE = 1.35  # a defender's secure chance on a miss: the inside position the bodies do
#   not yet carry (none: .290 live ORB over 64 games, .125 off free throws; 1.35: .243, .101)
LEAKERS = (2, 3)  # slots that leak for the corner lanes on a push (breaks.CORNER_LANE)


log = logging.getLogger(__name__)

def path_distance(p: Player, ball: BallLoose) -> float:
    """How far `p` is from where the carom comes down: the segment of its flight from
    DROP_FROM of the way out to where it lands."""
    a, b, at = ball.start, ball.end, p.position
    dx, dy = b.x - a.x, b.y - a.y
    length2 = dx * dx + dy * dy
    f = 1.0 if length2 == 0 else max(DROP_FROM, min(1.0, ((at.x - a.x) * dx + (at.y - a.y) * dy) / length2))
    return at.distance_to(Point(a.x + f * dx, a.y + f * dy))


def goes_for_it(state: GameState, p: Player, ball: BallLoose) -> bool:
    """`p`'s read of the carom: already after it, a big on a paint board, or near where it
    comes down (PATH_RANGE, stretched by his rebounding and motor)."""
    if p.id in ball.chasing or p.target == ball.end:
        return True
    if int(p.id.split("-")[1]) in BIGS and ball.end.distance_to(state.basket) <= PAINT_BOARD:
        return True
    reach = PATH_RANGE * tilt(p.profile.rebounding, REBOUNDING_K) * tilt(p.profile.motor, MOTOR_K)
    return path_distance(p, ball) <= reach


def reads_it(state: GameState, p: Player, ball: BallLoose) -> bool:
    """`p` has read the loose ball: a miss he has read since the shot went up (the glass
    call and the box-outs read it then: sim/glass.py, sim/boxout.py); a ball knocked loose
    (a strip, a tip, a pass nobody caught, a block) once he has seen it and had his read
    time since (sim/miss_read.py `has_read`). Once he goes, he keeps going."""
    if p.id in ball.chasing or not (ball.race or ball.blocked_by is not None):
        return True
    return has_read(state, p)


def crashers(state: GameState) -> set[str]:
    """Who goes for the loose ball (module notes), of the men who have read it
    (`reads_it`): on a race, the men it is coming to and each team's nearest; else the
    shooting team's crashers the carom is coming to, and the defending team's men it is
    coming to and its nearest man."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return set()
    read = [p for p in state.players if reads_it(state, p, ball)]
    nearest = {min(team, key=lambda p: p.position.distance_to(ball.end)).id
               for team in ([p for p in read if p.team is t] for t in Team) if team}
    if ball.race:
        return {p.id for p in read if goes_for_it(state, p, ball)} | nearest
    defense = state.offense.opponent
    crashing = {p.id for p in glass_roles(state, ball.shooter, ball.shot_distance)[0]}
    going = {p.id for p in read if p.id in crashing
             and (p.id == ball.shooter or goes_for_it(state, p, ball))}
    going |= {p.id for p in read if p.team is defense and goes_for_it(state, p, ball)}
    return going | {pid for pid in nearest if state.player(pid).team is defense}


def release_targets(state: GameState, going: set[str]) -> dict[str, Point]:
    """Where the defending team's men who are not going for the ball release to: the
    outlet man to the outlet spot, and on a push the 2 and 3 to their corner lanes."""
    ball = state.ball
    team = state.offense.opponent
    targets: dict[str, Point] = {}
    outlet = outlet_man(state, team)
    if outlet not in going:
        targets[outlet] = outlet_spot_at(state.basket, ball.end.y)
    if state.pace[team] is Pace.PUSH:
        for p in state.team(team):
            if p.id not in going and p.id != outlet and int(p.id.split("-")[1]) in LEAKERS:
                targets[p.id] = corner_lane(BASKETS[team], p.position.y)
    return targets


def meet_spot(state: GameState, p: Player, ball: BallLoose) -> Point:
    """Where `p` runs to meet the loose ball: where it is on the first tick ahead that it
    is playable, down within his fingertips on a jump (sim/hands.py `top`), and his run
    (his pace, by his effort: sim/gait.py) gets him under it; if none within MEET_WITHIN,
    where its path ends (at rest, or out). So he runs ahead of a ball rolling away from
    him, to where he catches it up. With no path, where it comes down."""
    path = ball.path
    if path is None:
        return ball.end
    now = path.since(state.tick, ball.launch_tick)
    last = path.out if path.out is not None else now + MEET_WITHIN
    speed = p.max_speed * effort(p)
    up = hands.top(p, vertical(p) / 12.0)
    at = p.position
    k = 0
    while (t := now + k / path.hz) <= last:
        x, y, z = path.at(t)
        if z - BALL_RADIUS <= up and path.playable(t) \
                and math.hypot(x - at.x, y - at.y) <= speed * (t - now):
            return Point(x, y)
        k += 1
    return path.point(last)


def read_by(p: Player, path: BallPath, t: float) -> bool:
    """`p` has had his reaction time (sim/reaction.py) since the ball came off the rim
    (or the hand) at time `t` of its path, to read it and time his jump."""
    return t >= path.clear + reaction_ticks(p, path.hz) / path.hz


def depth(p: Player, ball: BallLoose, t: float) -> float:
    """How deep inside his reach the ball on its path is at time `t`: 1 at his shoulder, 0
    at his fingertips or beyond (0 too if it is not playable). His hand reaches an arm (half
    his wingspan) from his shoulder (his standing reach less his arm), and once he has had
    his reaction time to read it his shoulder rises as far as he needs, up to his vertical
    (the hand sphere of sim/hands.py)."""
    path = ball.path
    if not path.playable(t):
        return 0.0
    x, y, z = path.at(t)
    return _depth_at(p, x, y, z, read_by(p, path, t))


def _depth_at(p: Player, x: float, y: float, z: float, read: bool) -> float:
    """How deep inside `p`'s reach a ball at (x, y, z) is, his shoulder up his vertical if
    he has `read` it."""
    lift = vertical(p) / 12.0 if read else 0.0
    out = math.hypot(x - p.position.x, y - p.position.y)
    return hands.depth(p, out, z, lift, ball=BALL_RADIUS)


def depth_now(state: GameState, p: Player) -> float:
    """`depth` this tick. A ball with no path lies on the floor where it is
    (`ball_position`) once it is down (a race at once)."""
    ball = state.ball
    if ball.path is not None:
        return depth(p, ball, ball.path.since(state.tick, ball.launch_tick))
    if not (ball.race or state.tick >= ball.arrival_tick):
        return 0.0
    at = ball_position(state)
    return _depth_at(p, at.x, at.y, BALL_RADIUS, True)


def secure_chance(p: Player, depth_in: float, board: bool = True) -> float:
    """How often, each tick, `p` secures a ball `depth_in` inside his reach: the deeper,
    the surer, by his hands (HANDS_K), and on a board (off the rim or a block) by his
    rebounding too."""
    chance = depth_in * tilt(p.profile.hands, HANDS_K)
    return min(1.0, chance * tilt(p.profile.rebounding, REBOUNDING_K) if board else chance)


def take_chance(state: GameState, p: Player, depth_in: float) -> float:
    """`secure_chance` on this loose ball: a board (a miss or a block) by his rebounding
    and hands, a defender's x BOARD_EDGE; a race (a strip, a tip, a loose pass) by his
    hands alone, the same for both teams."""
    board = not state.ball.race
    chance = secure_chance(p, depth_in, board)
    return min(1.0, chance * BOARD_EDGE) if board and p.team is not state.offense else chance


def crash_boards(state: GameState) -> GameState:
    """While the ball is loose (after the scheme has set targets): send the men going for
    it to where each can meet it (`meet_spot`), the shooting team's other men back, and
    release the defending team's."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return state
    going = crashers(state)
    if ball.path is not None and going != ball.chasing:
        state = replace(state, ball=replace(ball, chasing=frozenset(going)))
    targets = {pid: meet_spot(state, state.player(pid), ball) for pid in going}
    if not ball.race:
        back = [p for p in state.team(state.offense) if p.id not in going]
        targets = back_targets(state, back, ball.shooter) | release_targets(state, going) | targets
    players = tuple(replace(p, target=targets[p.id], route=()) if p.id in targets else p
                    for p in state.players)
    return replace(state, players=players)


def out_of_bounds(state: GameState, at: Point) -> tuple[GameState, list[Event]]:
    """A loose ball touched the floor out of bounds at `at` before anyone got it: out off
    whoever touched it last (NBA rule 8). A miss is off the shooting team, so it is the
    other team's ball (a team rebound); a block is off the blocker, so the shooting team
    keeps it (its team rebound). A strip is off the stripper too: the offense keeps it, no
    rebound. Neither touched the rim, so the shot clock ran on while it was loose
    (sim/shot_clock.py) and the throw-in keeps what was left: a ball out of bounds off the
    defense does not reset it. Every throw-in is from the line nearest where it went out
    (rule 10-I, sim/inbound.py `nearest_line_spot`)."""
    log.debug("tick %d loose ball out of bounds at (%.1f, %.1f)", state.tick, at.x, at.y)
    dead = keep_inside(at, FOOT)
    spot = nearest_line_spot(dead)  # from the floor: `at` may be past a corner
    if state.ball.stripped_by is not None:
        called = KnockedOut(state.tick, str(state.offense), state.ball.stripped_by)
        return replace(_kept(state, dead, spot), frontcourt=None), [called]
    if state.ball.blocked_by is not None:
        called = TeamRebound(state.tick, str(state.offense), at.x, at.y)
        return replace(_kept(state, dead, spot), frontcourt=None), [called]
    if state.ball.passed_by is not None:
        called = OutOfBounds(state.tick, str(state.offense), state.ball.passed_by)
        state, started = dead_ball_turnover(state, dead, spot)
        return replace(state, frontcourt=None), [called, started]
    called = TeamRebound(state.tick, str(state.offense.opponent), at.x, at.y)
    state, started = dead_ball_turnover(state, dead, spot)
    return replace(state, frontcourt=None), [called, started]


def _recovered(state: GameState, player: str, offensive: bool) -> Event:
    """What getting the loose ball was: a rebound off a miss, a loose pass picked up, or a
    strip, the defense's steal (BallStripped) or the offense keeping it."""
    ball = state.ball
    if ball.stripped_by is not None:
        if offensive:
            return LooseBallRecovered(state.tick, player, True, ball.stripped_from)
        return BallStripped(state.tick, ball.stripped_by, ball.stripped_from)
    if ball.passed_by is not None:
        return LooseBallRecovered(state.tick, player, offensive, ball.passed_by)
    return Rebound(state.tick, player, offensive)


def _kept(state: GameState, dead: Point, spot: Point) -> GameState:
    """The offense keeps a ball out off the defense, with what was left on the clock."""
    return dead_ball_kept(state, dead, spot, remaining(state, state.ball.path.hz))


def resolve_rebound(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Whoever's hands the loose ball comes to (`_board`), each tick it is playable, until
    it touches the floor out of bounds."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return state, []
    if ball.path is not None:
        t = ball.path.since(state.tick, ball.launch_tick)
        if ball.path.out is not None and t >= ball.path.out:
            return out_of_bounds(state, ball.path.point(ball.path.out))
    return _board(state, rng)


def _board(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """The loose ball this tick: everyone who has read it (`reads_it`) with a hand on it
    (`depth_now`) tries to secure it (`take_chance`); if any does, it is his, the surer hands the likelier among several.
    Taken on the run, he pulls up."""
    hands = [(p, take_chance(state, p, d)) for p in state.players
             if reads_it(state, p, state.ball) and (d := depth_now(state, p)) > 0.0]
    if not hands:
        return state, []
    missed = math.prod(1.0 - s for _, s in hands)
    if rng.random() < missed:
        return state, []
    rebounder = rng.choices([p for p, _ in hands], weights=[s for _, s in hands])[0]
    return _gathered(state, rebounder, rebounder.pull_up)


def _gathered(state: GameState, rebounder: Player,
              stop: Point | None) -> tuple[GameState, list[Event]]:
    """`rebounder` has the loose ball, and stops at `stop` if given: the offense keeps it
    and spreads out, or the defense has it and the possession changes."""
    if stop is not None:
        rebounder = replace(rebounder, target=stop, route=())
        state = replace(state, players=tuple(rebounder if p.id == rebounder.id else p
                                             for p in state.players))
    offensive = rebounder.team is state.offense
    events: list[Event] = [_recovered(state, rebounder.id, offensive)]
    if offensive:
        players = tuple(replace(p, target=spot_for(state, p)) if p.team is state.offense
                        and p.id != rebounder.id else p for p in state.players)
        return replace(state, players=players, ball=BallHeld(rebounder.id)), events
    state = change_possession(state, state.offense.opponent, rebounder.id)
    events.append(PossessionStarted(state.tick, str(state.offense), state.possession))
    return state, events
