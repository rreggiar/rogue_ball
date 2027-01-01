"""Shooting fouls, after the shot: the free throws and what follows them. Whether a shot
is fouled, and by whom, is part of its odds (sim/shooting.py: `ShotOdds.foul`, rolled at
release; the ball carries `BallShot.fouled_by`). The referees may miss it (sim/referees.py):
the contact still costs the shot, but there are no free throws.

On arrival a fouled make counts and the shooter goes to the line for one free throw (the
and-one); a fouled miss is no shot, and he takes two, three on a three. The ball is dead
(BallAtLine) and the game clock stopped (sim/periods.py) while the lane lines up
(`lane_spots`): the defense's two best rebounders on the low spots, the offense's two on
the next ones, the shooter's man checking him from behind the arc and everyone else back
on the wings. He shoots once SETUP_SECONDS have passed (BETWEEN_SECONDS after a free
throw) and he and the lane men are in place, or LATE_SECONDS after that regardless; each goes up (BallFreeThrow) and is rolled at the rim
(sim/free_throw.py). A made last free throw hands the ball over as after any make; a
missed one comes off the rim like any miss (sim/rebounding.py) and the lane crashes it from
where it stands, the defense on the inside.
"""

import logging
import math
import random

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.carom import carom
from rogue_ball.sim.events import Event, PossessionStarted, ShotMade
from rogue_ball.sim.free_throw import free_throw, free_throw_odds
from rogue_ball.sim.inbound import dead_ball
from rogue_ball.sim.possession import fresh
from rogue_ball.sim.setup import spot_from_rim
from rogue_ball.sim.state import BallAtLine, BallFreeThrow, BallShot, GameState, Player

log = logging.getLogger(__name__)

FOULED_MAKE = 0.5  # a fouled shot's odds of going in, x (sim/shooting.py rolls it)
SETUP_SECONDS = 3.0  # from the foul to the first free throw, at the earliest
BETWEEN_SECONDS = 2.0  # from one free throw to the next
FLIGHT_SECONDS = 0.9  # line to rim
AT_LINE = 1.5  # feet: the shooter is at the line, a lane man on his spot
LINE_BACK = 0.5  # feet behind the free-throw line he stands
LANE_SPACES = (9.5, 12.5)  # feet from the baseline: the middle of the low and the second
#   lane spaces. The NBA diagram: the block (neutral zone) 7-8 ft, then 3 ft spaces 8-11 and
#   11-14 (render/markings.py LANE_MARKS). At 8 and 11 the men stood on each space's low
#   mark, the defender's body over the block
LANE_OUT = 1.0  # feet outside the lane line the lane men stand
CHECK = (25.5, 0.0)  # feet from the rim, degrees: the man checking the shooter, behind the arc
WINGS = ((25.0, 50.0), (25.0, -50.0))  # the defense's other men
BACK = ((28.0, 45.0), (28.0, -45.0))  # the offense's other men
LATE_SECONDS = 3.0  # past the release time, he shoots whether the lane is set or not


def expected_points(odds, shooter: Player) -> float:
    """Expected points of a shot with these `ShotOdds` (sim/shooting.py), free throws
    included: a clean make is worth its points; a fouled make (FOULED_MAKE of the odds)
    its points and one free throw; a fouled miss two or three. A foul the crew misses
    (`ShotOdds.missed`, sim/referees.py) plays on: the make still bothered, no free throws.
    A miss off the rim, and the rebound of a missed last free throw, are left out."""
    points = 3 if odds.three else 2
    ft = free_throw_odds(shooter)
    made = odds.probability * FOULED_MAKE
    fouled = made * (points + ft) + (1.0 - made) * points * ft
    called = odds.foul * (1.0 - odds.missed)
    return ((1.0 - odds.foul) * odds.probability * points + called * fouled
            + (odds.foul - called) * made * points)


def carom_odds(odds) -> float:
    """That the shot comes off the rim live: missed and not fouled, or fouled, missed by
    the crew and off the rim."""
    called = odds.foul * (1.0 - odds.missed)
    return ((1.0 - odds.foul) * (1.0 - odds.probability)
            + (odds.foul - called) * (1.0 - odds.probability * FOULED_MAKE))


def to_the_line(state: GameState, ball: BallShot, tick_hz: int) -> tuple[GameState, list[Event]]:
    """The fouled shot has arrived: score it if made, and send the shooter to the line
    with the ball dead. The defense keeps its men; everything else of the play is over."""
    events: list[Event] = []
    if ball.made:
        state = replace(state, score=state.score.add(state.offense, ball.points))
        events.append(ShotMade(state.tick, ball.shooter, ball.points, state.score.home,
                               state.score.away))
    shots = 1 if ball.made else ball.points
    log.debug("tick %d %s fouled by %s: %d free throws", state.tick, ball.shooter,
              ball.fouled_by, shots)
    return send_to_line(state, ball.shooter, shots, tick_hz), events


def send_to_line(state: GameState, shooter: str, shots: int, tick_hz: int) -> GameState:
    """`shooter` goes to the line for `shots` free throws with the ball dead; the defense
    keeps its men, everything else of the play is over."""
    players = tuple(replace(fresh(p), assignment=p.assignment) for p in state.players)
    release = state.tick + math.ceil(SETUP_SECONDS * tick_hz)
    return replace(state, players=players, ball=BallAtLine(shooter, shots, release),
                   play=None, shot_clock_ends=None)


def resolve_free_throws(state: GameState, rng: random.Random,
                        tick_hz: int) -> tuple[GameState, list[Event]]:
    """The shooter at the line shoots when it is time and he is there; a free throw at the
    rim is rolled: the next one, the ball handed over after a make, or a miss off the rim."""
    ball = state.ball
    if isinstance(ball, BallAtLine):
        late = state.tick >= ball.release_tick + math.ceil(LATE_SECONDS * tick_hz)
        if state.tick < ball.release_tick or not (late or _set(state, ball.shooter)):
            return state, []
        shooter = state.player(ball.shooter)
        arrival = state.tick + math.ceil(FLIGHT_SECONDS * tick_hz)
        return replace(state, ball=BallFreeThrow(shooter.id, shooter.position, state.basket,
                                                 state.tick, arrival, ball.left)), []
    if not (isinstance(ball, BallFreeThrow) and state.tick >= ball.arrival_tick):
        return state, []
    state, ft = free_throw(state, rng, state.player(ball.shooter))
    if ball.left > 1:
        after = BallAtLine(ball.shooter, ball.left - 1,
                           state.tick + math.ceil(BETWEEN_SECONDS * tick_hz))
        return replace(state, ball=after), [ft]
    if ft.made:
        state = dead_ball(state, tick_hz)
        return state, [ft, PossessionStarted(state.tick, str(state.offense), state.possession)]
    return replace(state, ball=carom(state, ball, rng, tick_hz)), [ft]


def _set(state: GameState, shooter: str) -> bool:
    """The shooter is at the line and the lane men on their spots."""
    spots = lane_spots(state, shooter)
    lane = sorted(spots, key=lambda pid: spots[pid].distance_to(state.basket))[:len(LANE_SPACES) * 2]
    return all(state.player(pid).position.distance_to(spots[pid]) <= AT_LINE
               for pid in [shooter, *lane])


def line(rim: Point) -> Point:
    """Where a free-throw shooter stands at `rim`."""
    return spot_from_rim(rim, court.FREE_THROW_LINE_FROM_BASELINE - court.RIM_FROM_BASELINE
                         + LINE_BACK, 0.0)


def _lane(rim: Point, space: float, side: float) -> Point:
    """A lane space `space` feet from the baseline, on `side` (+1 / -1) of the lane."""
    along = space - court.RIM_FROM_BASELINE
    across = court.LANE_WIDTH / 2 + LANE_OUT
    return spot_from_rim(rim, math.hypot(along, across), side * math.degrees(math.atan2(across, along)))


def lane_spots(state: GameState, shooter: str) -> dict[str, Point]:
    """Where everyone stands for `shooter`'s free throws: the shooter at the line; the
    defense's two best rebounders low and the offense's two next to them, each on the side
    nearer him; the shooter's man checking him; the rest back."""
    rim = state.basket
    shooter_man = state.player(shooter)
    offense = [p for p in state.team(state.offense) if p.id != shooter]
    defense = list(state.team(state.offense.opponent))
    spots = {shooter: line(rim)}
    for men, space in ((defense, LANE_SPACES[0]), (offense, LANE_SPACES[1])):
        bigs = sorted(men, key=lambda p: -p.profile.rebounding)[:2]
        sides = (_lane(rim, space, 1.0), _lane(rim, space, -1.0))
        if bigs[0].position.distance_to(sides[1]) + bigs[1].position.distance_to(sides[0]) \
                < bigs[0].position.distance_to(sides[0]) + bigs[1].position.distance_to(sides[1]):
            sides = sides[::-1]
        spots |= {bigs[0].id: sides[0], bigs[1].id: sides[1]}
    rest = [p for p in defense if p.id not in spots]
    checker = next((p for p in rest if p.assignment == shooter),
                   min(rest, key=lambda p: p.position.distance_to(shooter_man.position)))
    spots[checker.id] = spot_from_rim(rim, *CHECK)
    for men, places in ((defense, WINGS), (offense, BACK)):
        rest = sorted((p for p in men if p.id not in spots), key=lambda p: p.position.y)
        ends = sorted((spot_from_rim(rim, *at) for at in places), key=lambda q: q.y)
        spots |= {p.id: q for p, q in zip(rest, ends, strict=True)}
    return spots


def line_up(state: GameState) -> GameState:
    """While free throws are being shot, everyone goes to (and stays at) his place on the
    lane (after the scheme has set targets)."""
    ball = state.ball
    if not isinstance(ball, BallAtLine | BallFreeThrow):
        return state
    spots = lane_spots(state, ball.shooter)
    return replace(state, players=tuple(replace(p, target=spots[p.id], route=())
                                        for p in state.players))
