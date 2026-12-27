"""Rebounds on the floor: a miss caroms to a landing spot and players race to it.

On a miss the ball comes off the rim toward a landing spot (BallLoose). Longer shots
carom longer, and most go long: on through the rim, away from the shooter.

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

Once the ball is down and someone is within GRAB_RANGE of it, the board is rolled among
everyone within CONTEST_RANGE. Each contender's weight halves every DIST_HALF feet of grab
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
"""

import math
import random

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.breaks import corner_lane, outlet_man, outlet_spot_at
from rogue_ball.sim.events import Event, LooseBallRecovered, PossessionStarted, Rebound
from rogue_ball.sim.glass import BIGS, back_targets, glass_roles
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.setup import BASKETS
from rogue_ball.sim.state import (
    BallFreeThrow,
    BallHeld,
    BallLoose,
    BallShot,
    Body,
    GameState,
    Pace,
    Player,
    ball_position,
)

CAROM_BASE = (3.0, 7.0)  # feet from the rim, before shot length adds to it
CAROM_PER_FOOT = 0.25  # extra carom per foot of shot distance
CAROM_SPREAD = 1.0  # radians: sd of the carom's direction around the long side
CAROM_HANG = 0.4  # seconds off the rim before it comes down, on top of distance / speed
CAROM_SPEED = 20.0  # feet per second
DROP_FROM = 0.5  # of the carom's flight: from here on it is coming down within reach
PATH_RANGE = 6.0  # feet from where the carom comes down (`path_distance`): an average man this close goes for it
PAINT_BOARD = 10.0  # feet from the rim: a carom this short is the bigs' to contest
GRAB_RANGE = 2.5  # feet: once an average-reach player is this close, the board is decided
CONTEST_RANGE = 6.0  # feet: grab distance within which a player is in the roll
DIST_HALF = 1.5  # feet of grab distance that halve a contender's weight
DEFENSIVE_EDGE = 4.5  # a defender's weight multiplier: balanced glass -> .19 ORB
FREE_THROW_EDGE = 1.15  # the same off a missed free throw, the lane spots already inside
REACH_GAIN = 1.0  # feet of grab distance per foot of reach over average
AVERAGE_REACH = Body().reach
AVERAGE_WEIGHT = Body().weight_lb
REBOUNDING_K = 1.0
MOTOR_K = 0.5
EDGE = 1.0  # feet: a carom stays this far inside the lines
LEAKERS = (2, 3)  # slots that leak for the corner lanes on a push (breaks.CORNER_LANE)


def carom(state: GameState, shot: BallShot | BallFreeThrow, rng: random.Random, tick_hz: int) -> BallLoose:
    """Where a miss (a shot or a free throw) comes down, and when."""
    rim = shot.end
    length = rng.uniform(*CAROM_BASE) + CAROM_PER_FOOT * shot.start.distance_to(rim)
    long_side = math.atan2(rim.y - shot.start.y, rim.x - shot.start.x)
    angle = long_side + rng.gauss(0.0, CAROM_SPREAD)
    end = Point(min(max(rim.x + length * math.cos(angle), EDGE), court.LENGTH - EDGE),
                min(max(rim.y + length * math.sin(angle), EDGE), court.WIDTH - EDGE))
    hang = CAROM_HANG + rim.distance_to(end) / CAROM_SPEED
    return BallLoose(rim, end, state.tick, state.tick + max(1, round(hang * tick_hz)), shot.shooter,
                     shot.start.distance_to(rim), free_throw=isinstance(shot, BallFreeThrow),
                     dunk=isinstance(shot, BallShot) and shot.dunk)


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
    if p.target == ball.end:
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
    if ball.passed_by is not None:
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


def crash_boards(state: GameState) -> GameState:
    """While the ball is loose (after the scheme has set targets): send the crashers to the
    landing spot, the shooting team's other men back, and release the defending team's."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return state
    going = crashers(state)
    if ball.passed_by is not None:
        players = tuple(replace(p, target=ball.end, route=()) if p.id in going else p
                        for p in state.players)
        return replace(state, players=players)
    back = [p for p in state.team(state.offense) if p.id not in going]
    targets = back_targets(state, back, ball.shooter) | release_targets(state, going)
    targets |= {pid: ball.end for pid in going}
    players = tuple(replace(p, target=targets[p.id], route=()) if p.id in targets else p
                    for p in state.players)
    return replace(state, players=players)


def board_weight(state: GameState, p: Player, spot: Point) -> float:
    """How strongly `p` contends for a ball at `spot` (relative; see the module notes)."""
    weight = 0.5 ** (grab_distance(p, spot) / DIST_HALF)
    weight *= (p.body.weight_lb / AVERAGE_WEIGHT) * tilt(p.profile.rebounding, REBOUNDING_K) \
        * tilt(p.profile.motor, MOTOR_K)
    if p.team is state.offense or (isinstance(state.ball, BallLoose)
                                   and state.ball.passed_by is not None):
        return weight
    free_throw = isinstance(state.ball, BallLoose) and state.ball.free_throw
    return weight * (FREE_THROW_EDGE if free_throw else DEFENSIVE_EDGE)


def resolve_rebound(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Once the ball is down and someone is within GRAB_RANGE, roll the board among
    everyone within CONTEST_RANGE."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return state, []
    loose_pass = ball.passed_by is not None
    if not (loose_pass or state.tick >= ball.arrival_tick):
        return state, []
    at = ball_position(state) if loose_pass else ball.end
    if not any(grab_distance(p, at) <= GRAB_RANGE for p in state.players):
        return state, []
    contenders = [p for p in state.players if grab_distance(p, at) <= CONTEST_RANGE]
    weights = [board_weight(state, p, at) for p in contenders]
    rebounder = rng.choices(contenders, weights=weights)[0]
    offensive = rebounder.team is state.offense
    events: list[Event] = [
        LooseBallRecovered(state.tick, rebounder.id, offensive, ball.passed_by) if loose_pass
        else Rebound(state.tick, rebounder.id, offensive)]
    if offensive:
        players = tuple(replace(p, target=spot_for(state, p)) if p.team is state.offense
                        and p.id != rebounder.id else p for p in state.players)
        return replace(state, players=players, ball=BallHeld(rebounder.id)), events
    state = change_possession(state, state.offense.opponent, rebounder.id)
    events.append(PossessionStarted(state.tick, str(state.offense), state.possession))
    return state, events
