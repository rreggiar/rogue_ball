"""Rebounds on the floor: a miss comes off the rim on its path and players race to it.

On a miss the ball comes off the rim and the board on a path (sim/ball_path.py, made in
sim/carom.py): off the rim, through the air, bouncing and rolling. Longer shots come off
faster and carom longer; a miss from the side mostly goes on to the far side, a straight
one mostly comes back. `end` (the landing spot below) is where an average man could first
take it (sim/carom.py); the crashers run there, and once it is there they run after it
along its path (CHASE_LEAD on). It can be taken when it is off the rim and within a man's
reach (`can_reach`): his standing reach, or his reach on a jump once he has had his
reaction time to read it. If it touches the floor out of bounds first, it is out off
whoever touched it last: a miss is the other team's ball, a block the shooting team's
(`out_of_bounds`), a team rebound either way. A block (sim/ball_path.py `off_the_block`)
is read and taken the same way as a miss.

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

Once the ball is down and someone who can reach it is within GRAB_RANGE of where it is,
the board is rolled among everyone within CONTEST_RANGE who can reach it. Each contender's weight halves every DIST_HALF feet of grab
distance (a long reach counts as being closer). A defender's weight is multiplied by
DEFENSIVE_EDGE, which stands for the inside position the defense holds on a shot beyond
what its box-outs (sim/boxout.py) win on the floor. With it a balanced glass call gives
the offense .19 of live misses (512 games); the NBA's is about a quarter (see
docs/working_plan.md, rebound pursuit). A missed free throw gets FREE_THROW_EDGE instead: there the defense
really stands inside, on the low lane spots (sim/fouls.py), with no edge at all the offense
got .139 of them, with 1.15 .107 (1024 games); the NBA's is .118 (2022-23, team rebounds
included). Statistics rather than a footrace: a pure race made one early
crasher win a third of all misses. A contender's weight is also scaled by his body weight
against an average body (boxing out), and by his rebounding and motor ratings
(sim/profile.py); all three are 1.0 for an average player.

An offensive rebound keeps the possession and the rest of the offense spreads out again;
a defensive rebound changes possession where the rebounder stands.

A loose pass (BallLoose `passed_by`, sim/passing.py) is a race, not a board: it is on the
floor, so whoever comes within GRAB_RANGE of the ball as it rolls is in the roll, nobody
holds inside position on it (no DEFENSIVE_EDGE), and nobody boxes out. The nearest man on
each team goes for it, and anyone it is rolling to (`goes_for_it`); the rest stay with
their jobs. A defender who gets it is a turnover (LooseBallRecovered).

A strip (BallLoose `stripped_by`, sim/carom.py) is the same race, on its path off the
stripper's hand. The defense getting it is the steal (BallStripped, credited to the
stripper whoever picks it up); the offense getting it keeps the ball and the shot clock
running (sim/shot_clock.py); out of bounds it is off the stripper, the offense's ball.
"""

import logging
import random

from rogue_ball.court import FOOT, Point, keep_inside
from rogue_ball.fastcopy import replace
from rogue_ball.sim.ball_path import BALL_RADIUS
from rogue_ball.sim.breaks import corner_lane, outlet_man, outlet_spot_at
from rogue_ball.sim.carom import carom  # noqa: F401  (made here before sim/carom.py)
from rogue_ball.sim.events import (
    BallStripped,
    Event,
    KnockedOut,
    LooseBallRecovered,
    PossessionStarted,
    Rebound,
    TeamRebound,
)
from rogue_ball.sim.glass import BIGS, back_targets, glass_roles
from rogue_ball.sim.inbound import nearest_line_spot
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.setup import BASKETS
from rogue_ball.sim.shooting import jump_reach
from rogue_ball.sim.shot_clock import dead_ball_kept, dead_ball_turnover, remaining
from rogue_ball.sim.state import (
    BallHeld,
    BallLoose,
    Body,
    GameState,
    Pace,
    Player,
    ball_position,
)

DROP_FROM = 0.5  # of the carom's flight: from here on it is coming down within reach
PATH_RANGE = 6.0  # feet from where the carom comes down (`path_distance`): an average man this close goes for it
PAINT_BOARD = 10.0  # feet from the rim: a carom this short is the bigs' to contest
GRAB_RANGE = 2.5  # feet: once an average-reach player is this close, the board is decided
CHASE_LEAD = 0.3  # seconds: once it is down, the chasers run to where it will be this soon
CONTEST_RANGE = 6.0  # feet: grab distance within which a player is in the roll
DIST_HALF = 1.5  # feet of grab distance that halve a contender's weight
DEFENSIVE_EDGE = 4.5  # a defender's weight multiplier: balanced glass -> .19 ORB
FREE_THROW_EDGE = 1.15  # the same off a missed free throw, the lane spots already inside
REACH_GAIN = 1.0  # feet of grab distance per foot of reach over average
AVERAGE_REACH = Body().reach
AVERAGE_WEIGHT = Body().weight_lb
REBOUNDING_K = 1.0
MOTOR_K = 0.5
LEAKERS = (2, 3)  # slots that leak for the corner lanes on a push (breaks.CORNER_LANE)


log = logging.getLogger(__name__)

def grab_distance(p: Player, spot: Point) -> float:
    """How far `p` is from the ball, less what his reach gives him."""
    return p.position.distance_to(spot) - REACH_GAIN * (p.body.reach - AVERAGE_REACH)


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


def crashers(state: GameState) -> set[str]:
    """Who goes for the loose ball (module notes): the shooting team's crashers the carom
    is coming to, and the defending team's men it is coming to and its nearest man."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return set()
    if ball.race:
        return {p.id for p in state.players if goes_for_it(state, p, ball)} | {
            min(state.team(t), key=lambda p: p.position.distance_to(ball.end)).id
            for t in (state.offense, state.offense.opponent)}
    crashing = glass_roles(state, ball.shooter, ball.shot_distance)[0]
    going = {p.id for p in crashing if p.id == ball.shooter or goes_for_it(state, p, ball)}
    defense = state.team(state.offense.opponent)
    going |= {p.id for p in defense if goes_for_it(state, p, ball)}
    going.add(min(defense, key=lambda p: p.position.distance_to(ball.end)).id)
    return going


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


def chase_spot(state: GameState, ball: BallLoose) -> Point:
    """Where the men going for it run: where it comes down (`end`) until it is down, then
    where it will be CHASE_LEAD on along its path."""
    if ball.path is None or state.tick < ball.arrival_tick:
        return ball.end
    return ball.path.point(ball.path.since(state.tick, ball.launch_tick) + CHASE_LEAD)


def can_reach(p: Player, ball: BallLoose, t: float) -> bool:
    """`p` gets a hand on a ball on its path at time `t`: it is playable and its bottom
    within his standing reach, or within his reach on a jump (shooting.jump_reach) once he
    has had his reaction time (sim/reaction.py) since it came off the rim to read it and
    time his jump."""
    path = ball.path
    if not path.playable(t):
        return False
    read = t >= path.clear + reaction_ticks(p, path.hz) / path.hz
    return path.height(t) - BALL_RADIUS <= (jump_reach(p) / 12 if read else p.body.reach)


def crash_boards(state: GameState) -> GameState:
    """While the ball is loose (after the scheme has set targets): send the crashers to the
    landing spot, the shooting team's other men back, and release the defending team's."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return state
    going = crashers(state)
    chase = chase_spot(state, ball)
    if ball.path is not None and going != ball.chasing:
        state = replace(state, ball=replace(ball, chasing=frozenset(going)))
    if ball.race:
        players = tuple(replace(p, target=chase, route=()) if p.id in going else p
                        for p in state.players)
        return replace(state, players=players)
    back = [p for p in state.team(state.offense) if p.id not in going]
    targets = back_targets(state, back, ball.shooter) | release_targets(state, going)
    targets |= {pid: chase for pid in going}
    players = tuple(replace(p, target=targets[p.id], route=()) if p.id in targets else p
                    for p in state.players)
    return replace(state, players=players)


def board_weight(state: GameState, p: Player, spot: Point) -> float:
    """How strongly `p` contends for a ball at `spot` (relative; see the module notes)."""
    weight = 0.5 ** (grab_distance(p, spot) / DIST_HALF)
    weight *= (p.body.weight_lb / AVERAGE_WEIGHT) * tilt(p.profile.rebounding, REBOUNDING_K) \
        * tilt(p.profile.motor, MOTOR_K)
    if p.team is state.offense or (isinstance(state.ball, BallLoose) and state.ball.race):
        return weight
    free_throw = isinstance(state.ball, BallLoose) and state.ball.free_throw
    return weight * (FREE_THROW_EDGE if free_throw else DEFENSIVE_EDGE)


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
    """Once the ball is down and someone is within GRAB_RANGE, roll the board among
    everyone within CONTEST_RANGE."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return state, []
    race = ball.race
    if ball.path is not None:
        t = ball.path.since(state.tick, ball.launch_tick)
        if ball.path.out is not None and t >= ball.path.out:
            return out_of_bounds(state, ball.path.point(ball.path.out))
    if not (race or state.tick >= ball.arrival_tick):
        return state, []
    at = ball_position(state) if race or ball.path is not None else ball.end
    can = [p for p in state.players if ball.path is None or can_reach(p, ball, t)]
    if not any(grab_distance(p, at) <= GRAB_RANGE for p in can):
        return state, []
    contenders = [p for p in can if grab_distance(p, at) <= CONTEST_RANGE]
    weights = [board_weight(state, p, at) for p in contenders]
    rebounder = rng.choices(contenders, weights=weights)[0]
    if ball.path is not None:  # he gathers it where he is: he had been running on after it
        rebounder = replace(rebounder, target=rebounder.position, route=())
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
