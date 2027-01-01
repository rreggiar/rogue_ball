"""Shot odds, release and result.

Placeholder model, until item 7 calibrates it:
    p(make) = open-shot rate x shooter's skill x contest factor x facing factor x moving factor

The open rate of a two falls smoothly with distance (OPEN_TWO: near-certain at the rim,
easing to mid-range), so no zone edge is a cliff; a three's is its zone's.

A dunk: near the rim, a player whose lift (standing reach + vertical) clears the rim by
enough has his open rate raised toward DUNK_RATE, all the way for a lift of DUNK_LIFT or
more, fading out between DUNK_FULL and DUNK_WITHIN feet, and
only as far as the rim is open past every hand (each contest's closeness): a defender on
top of him, or two half there, take the dunk away, while an open one stays a dunk, and he has to finish it (finishing). Contest and facing still apply.
A shot inside DUNK_CALL that is at least half a dunk by that measure is a dunk.
His vertical (sim/hands.py `vertical`) is a standing, gathered jump, the half court's: AVERAGE_VERTICAL
at AVERAGE_HEIGHT, a little less per inch taller (VERTICAL_PER_INCH, the combine's slope),
and more as his burst (top speed x acceleration) beats what is usual for his size
(VERTICAL_PER_BURST): athleticism, not size, makes the leaper. On the break he has a run-up
(RUN_UP). So a guard dunks mostly in the open floor, and a big's reach makes him the
half court's dunker. DUNK_CLEARS and DUNK_LIFT are fit to the NBA's dunk share by height.

Through the contest. A contested player who can dunk may still go up and dunk on the man
in front of him (posterize): a small chance, POSTER_BASE for an average finisher with as
much jump reach as the defender, growing e-fold for every POSTER_INCHES of jump reach he has
over him and with his finishing (POSTER_K), never past POSTER_MAX. So it is the big, long,
athletic, skilled finisher who does it. That dunk is the open dunk under the hand (contest
and traffic still apply) and is not blocked; otherwise he finishes as above. The odds are
the mix of the two; the release rolls which it is.

The skill multiplier comes from the shooter's rating for the zone (sim/profile.py): rim,
finishing; mid, mid; threes, three. A short shot (hook, floater, turnaround) blends the two
by distance: all finishing at the rim's edge, all mid-range at the short zone's far edge.
It is 1.0 for an average shooter. Poise shrinks (or, below average, grows) what a contest
costs, closeouts included (`poise`): x0.61 for the best, x1.65 for the worst. On a jumper
it is shooting confidence (CONFIDENCE_K); at the rim it is finishing (FINISH_THROUGH_K):
scoring through a hand, the body and the angle is what sets elite finishers apart. A short
shot blends them by distance, as its skill does.

The last step. A shot is released where his last step takes him, not where he planted it:
a finish goes up at the end of a stride toward the rim (FINAL_STEP), so a drive that stops 3
ft out, or an open man 5 ft out, lays it in from about 2 ft (FINISH_AT, the rim's open
rate). The step shortens as the shot becomes a jumper (the whole stride inside
STEP_FROM, none from SHORT_WITHIN out) and as a defender closes on him (`release_spot`):
an open man takes his stride, a man with a hand on him gets it up from where he is (a
floater, a hook), so the step changes open finishes and leaves contested ones alone. Nor
does he step into a man in his path: he stops STEP_BODY short of him. In the stride he
turns to the rim, as far as his turn rate takes him in STEP_TIME (`at_release`): a layup
off a run past the rim goes up square, as the computer's straight-line drives always did,
and a man with his back to the basket still pays most of facing away. The defense moves
on through the stride (`in_stride`): a man chasing him keeps up, one running at him gets
to him (body contact) but not through him, so the step does not leave a trailer behind
who is running with him. The odds,
contest, traffic, blocks and dunk are all taken from the release; the event's distance is
the release's, as the NBA's shot charts record it.

On the move. A jumper (mid-range or three) released while the shooter is still running
loses odds in proportion to his speed, as a share of his top speed: MOVE_COST at a full
sprint for an average moving shooter (`moving` rating), less for a better one. A pull-up
off a full-speed push is a poor shot; one who gathers first (stops) shoots it clean. Shots
at the rim and short ones (layups, floaters, hooks) are made on the move and pay nothing.

Contest is each defender's effective distance: how near his hand (sim/hands.py, the same
arm and jump for every reach in the sim) gets to the ball as it leaves the shooter's hand
(`release_height`: the shot's own release, raised by a taller shooter's reach). On a finish
he rises with it (CONTEST_LIFT of his vertical); on a jumper he has a hand up from his feet.
So a long, tall man contests from farther, a short one under a big's release does little,
and inside his arm a man's hand is on the ball. Where he stands is stretched (as if that
many times as far) when he is behind the shooter (a trailing hand bothers less) and when
he is not set (sim/readiness.py: still running to his spot, or flying at the shooter): a
closeout out of control bothers less. Both are a jumper's; a finish (by `jumper_share`) is
different. It goes up toward the rim and past a man at his side, so only a man behind his
line to the rim trails it (`behind`), and a man arriving at speed is the help that meets
him, so closing momentum does not unset him (still running to some other spot does). The contest fades from CONTESTED_FACTOR on top of
him to nothing at OPEN_AT, slowly at first (`closeness`): a set hand 3 ft off still costs
three quarters of it, so a contested finish stays near 0.60, not 0.70, the best any finisher
has ever managed (user, 2026-12-16). A two's full contest is TWO_CONTESTED_FACTOR, milder:
a defender at a two may block it outright (below), so his hand alone costs less; the two
together are calibrated to NBA rim shots (0-4 ft: .654 made, 9.7% blocked). How much of it he puts on the shot is his `contest`
rating (verticality, a hand up in time): CONTEST_K, x0.67 for the worst ... x1.49 for the
best, capped so no hand takes more than the whole shot. Every defender within OPEN_AT of it alters the
shot, so a second man at the rim (the low man, the drop big) costs it more than one does;
the event reports the nearest.

Traffic. A two inside SHORT_WITHIN has to be finished through the bodies in the paint:
every defender within CROWD_AT of the shooter and not trailing him (in front or beside,
between him and the rim, or on his hip, up to CROWD_BESIDE) walls off the finish, beyond his contest. The first is the man on
him; each one after costs TRAFFIC_FACTOR, so a crowded paint is a poor shot and the kick
out the better one. A three goes up over the top and is not crowded.

Blocks. A two can be blocked only where its flight, on the way up from the release to the
top of its arc (`early_flight`: the path it takes to the rim, ball_path.entry), passes
through a defender's hand at the top of his jump as the ball leaves the shooter's (sim/hands.py:
his arm around his shoulder, lifted by his jump, `lift_at`, and stepped by a lunge). The
deeper in his hand it passes (`in_his_hand`, hands.depth) the likelier, from BASE_BLOCK
through his shoulder; less from behind (a chase-down; `behind`, so beside a finish counts as
in front); his `contest` rating sets the odds given the ball is in reach (BLOCK_K); never
past MAX_BLOCK for one man. So length tells both ways: a long arm reaches the ball from
farther out and higher up. A blocked shot never reaches the rim: it comes off the blocker's
hand on its own path (sim/ball_path.py `off_the_block`), and the rebound race decides who
has it. A shot nobody can reach keeps its open rate.

Post shots. A posting holder (sim/post.py) shoots a hook inside HOOK_WITHIN and a
turnaround beyond it. The move turns him, so his back to the basket costs nothing (no
facing factor); its skill is his post rating (POST_SHOT_K), the turnaround's half that
and half his mid-range (the geometric mean of the two multipliers), and his poise through
the contest is his post rating too. The move makes its own room (`post_room`): every
contest counts as (1 + POST_SHIELD x his post against that defender's on-ball D (POST_ROOM_K)
x (height ratio)^2) times as far, for the blocks too: a good, big post defender gives little
room, a small or poor one a lot. Height tells through reach too, on the contest and the blocks.
"""

import logging
import math
import random
from dataclasses import dataclass
from itertools import pairwise

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim import referees
from rogue_ball.sim.ball_path import RIM_HEIGHT, G, arrival, entry, in_front
from rogue_ball.sim.carom import carom, swatted
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.contact_fouls import air_window, shot_fouls
from rogue_ball.sim.events import (
    CallMissed,
    CommandRejected,
    Event,
    PossessionStarted,
    ShootingFoul,
    ShotBlocked,
    ShotMade,
    ShotMissed,
    ShotTaken,
)
from rogue_ball.sim.facing import turn_toward, wrap_angle
from rogue_ball.sim.fouls import FOULED_MAKE, expected_points, to_the_line
from rogue_ball.sim.hands import depth, hand_gap, hand_reach, jump_reach, lift_at, lunge, vertical
from rogue_ball.sim.inbound import dead_ball
from rogue_ball.sim.profile import Profile, edge, tilt
from rogue_ball.sim.readiness import readiness
from rogue_ball.sim.state import BallHeld, BallLoose, BallShot, Body, GameState, Player

log = logging.getLogger(__name__)

# Make rate for an uncontested, squared-up shot by an average shooter: a two by distance,
# (feet, rate) points joined by straight lines and flat beyond the ends; a three by zone.
OPEN_TWO = ((2.0, 0.86), (8.0, 0.48), (20.0, 0.48), (23.0, 0.42))  # fit: NBA 2022-23 by distance
OPEN_THREE = {"corner3": 0.40, "three": 0.37}  # fit: NBA 3P% .387 with the closest defender
# 6+ ft (NBA.com tracking, 2020-21 to 2024-25), on the sim's 6+ ft threes' odds (docs/working_plan.md)
RIM_WITHIN = 4.0  # feet: closer than this is a shot at the rim
SHORT_WITHIN = 14.0  # feet: closer than this (and not at the rim) is a short shot
DEEP_THREE_FROM = 26.0  # feet; beyond this each extra foot costs DEEP_PENALTY
DEEP_PENALTY = 0.015
MIN_RATE = 0.02
MAX_RATE = 0.95
DUNK_RATE = 0.99  # an open dunk by a player with lift to spare
DUNK_LIFT = 5.0  # inches over DUNK_CLEARS that earn the full dunk rate
DUNK_CLEARS = 131.0  # inches: the rim (120) plus room to throw it down in a game; fit with
# DUNK_LIFT to NBA 2018-23 dunk share of rim attempts by height (<=75 in .05 ... 82+ in .31)
DUNK_FULL = 2.0  # feet from the rim: inside this the dunk counts in full
DUNK_WITHIN = 5.0  # feet: beyond this no dunk
POSTER_BASE = 0.03  # chance to dunk through a contest: average finisher, even jump reach
POSTER_INCHES = 6.0  # every this many inches of jump reach over the defender: chance x e
POSTER_K = 1.5  # finishing: x0.47 worst .. x2.1 best
POSTER_MAX = 0.3
DUNK_CALL = 3.5  # feet: a shot inside this by a player who clears the rim is a dunk
SHOOTING_K = 0.9  # three at 0.37 open: 0.24 for the worst shooter, 0.58 for the best
FINISHING_K = 0.4  # rim at 0.86 open: 0.70 for the worst finisher ... MAX_RATE for the best
CONFIDENCE_K = 1.0
FINISH_THROUGH_K = 1.0  # finishing: what a contest costs at the rim, as CONFIDENCE_K
ZONE_SKILL = {"rim": "finishing", "short": "mid", "mid": "mid", "corner3": "three",
              "three": "three"}
CONTESTED_FACTOR = 0.55  # multiplier with a defender on top of the shooter: a three
TWO_CONTESTED_FACTOR = 0.62  # a two: his hand costs less, as he may block it instead (blocks)
OPEN_AT = 3.1  # feet from his hand to the ball at the release: at or beyond this it is open
CONTEST_K = 0.8  # contest rating: how much of the contest a defender puts on the shot
CONTEST_SHAPE = 1.0  # 1: the contest fades evenly to OPEN_AT; more: it holds up longer.
# OPEN_AT and CONTEST_SHAPE fit so that, for even average bodies, the hand's contest matches
# the body-distance curve it replaced (open at 6 ft, shape 2) within .06 from 2 to 6 ft
CONTEST_LIFT = 0.75  # placeholder: share of his vertical he rises with a finish to contest
# it (none on a jumper: a hand up from his feet); fit with OPEN_AT the same way at the rim
AVERAGE_REACH = Body().reach
HOOK_WITHIN = 10.0  # feet: a post shot inside this is a hook, beyond it a turnaround
POST_SHOT_K = 0.9  # post rating on a post shot's odds, as SHOOTING_K on a jumper's
POST_SHIELD = 0.5  # placeholder: a post move stretches an even contest (1 + this) times
POST_ROOM_K = 2.0  # post against on-ball D on that room, as post against it in the back-down
TRAILING_STRETCH = 1.0  # a defender directly behind contests as if (1 + this) times as far
UNSET_STRETCH = 0.5  # a defender not set at all contests as if (1 + this) times as far
CROWD_AT = 8.0  # feet from the shooter: a defender here, not trailing, is traffic for a two
CROWD_BESIDE = math.radians(120)  # off his line to the rim: a man up to here is beside, not trailing
TRAFFIC_FACTOR = 0.7  # multiplier per body in the paint after the first
FINAL_STEP = 3.0  # placeholder feet: the stride a finish is released at the end of
FINISH_AT = 2.0  # feet from the rim: a step takes him no closer (OPEN_TWO's first point)
STEP_FROM = 8.0  # feet: from here out to SHORT_WITHIN the step shortens to none (a jumper)
STEP_PATH = 2.5  # feet either side of his line to the rim: a defender here is in his path
STEP_BODY = 3.0  # feet: his step stops this far short of a defender in his path (his space)
STEP_TIME = 0.25  # placeholder seconds: the last stride, in which a finisher turns to the rim
MOVE_COST = 0.35  # placeholder: share of a jumper's odds an average shooter loses at top speed
MOVING_K = 1.0  # moving rating: x0.61 of the cost for the best, x1.65 for the worst
JUMPERS = ("mid", "three", "corner3")
SQUARE_WITHIN = math.radians(30)  # facing this close to the rim costs nothing
BACKWARDS_FACTOR = 0.3  # multiplier when facing directly away
BASE_BLOCK = 2.0  # placeholder: block odds for a ball through his shoulder (depth 1)
BLOCK_STEP = 0.25  # feet: the shot's early flight is searched for his hand this finely
TRAILING_BLOCK = 0.5  # odds multiple for a defender directly behind the shooter
MAX_BLOCK = 0.5  # no one man blocks more than this, however he towers over the shooter
BLOCK_K = 1.0  # contest rating: timing the jump, x0.61 worst .. x1.65 best
SHOT_HANG = 0.6  # seconds of flight on top of distance / SHOT_SPEED
SHOT_SPEED = 40.0  # feet per second


@dataclass(frozen=True)
class ShotOdds:
    zone: str
    distance: float
    three: bool
    contest: float
    facing_off: float  # radians
    probability: float  # that it goes in: blocks included
    dunk: bool = False
    block: float = 0.0  # that it is blocked, when he does not dunk through the contest
    poster: float = 0.0  # chance he dunks through the contest (see the module docstring)
    poster_make: float = 0.0  # that it goes in if he does
    foul: float = 0.0  # that it is fouled, if not blocked (sim/contact_fouls.py `shot_fouls`)
    fouler: str | None = None  # who would foul him: the defender whose hand hits him hardest
    missed: float = 0.0  # the crew's odds of missing that foul (sim/referees.py `miss_odds`)


def zone_of(state: GameState, shooter_id: str) -> tuple[str, float, bool]:
    return zone_at(state.player(shooter_id).position, state.basket)


def zone_at(spot: Point, rim: Point) -> tuple[str, float, bool]:
    """(zone, feet from the rim, a three) of a shot from `spot`."""
    distance = spot.distance_to(rim)
    if court.is_three_point(spot, rim):
        along = abs(spot.x - rim.x)
        return ("corner3" if along <= court.CORNER_THREE_ALONG else "three"), distance, True
    if distance < RIM_WITHIN:
        return "rim", distance, False
    if distance < SHORT_WITHIN:
        return "short", distance, False
    return "mid", distance, False


def behind(shooter: Point, defender: Point, rim: Point, jumper: float) -> float:
    """How far behind the shooter the defender is, 0 (in front) to 1 (directly behind), for
    a shot `jumper` of the way from a finish (0) to a jumper (1): a jumper is shot facing
    the rim, so a man beside him is half behind; a finish goes up toward the rim and past a
    man beside him, so only a man behind his line to the rim trails it."""
    if defender == shooter:
        return 0.0
    cos = math.cos(shooter.angle_to(defender) - shooter.angle_to(rim))
    return jumper * (1.0 - cos) / 2.0 + (1.0 - jumper) * max(0.0, -cos)


def release_height(shooter: Player, jumper: float) -> float:
    """Feet: where the ball leaves his hand, the shot's own (ball_path.ARRIVALS: a finish over
    his head, a jumper lower) for an average body, raised by his standing reach over it."""
    return arrival(jumper)[0] + shooter.body.reach - AVERAGE_REACH


def contest_distance(shooter: Player, defender: Player, rim: court.Point,
                     room: float = 1.0) -> float:
    """How far off the shot the defender effectively is, in feet: how near his hand gets to
    the ball as it leaves the shooter's (see module docstring). `room`: a post move's
    (`post_room`), as if he were that many times as far."""
    zone, distance, _ = zone_at(shooter.position, rim)
    jumper = jumper_share(zone, distance)
    gap = defender.position.distance_to(shooter.position)
    if gap > 0.0:
        trailing = behind(shooter.position, defender.position, rim, jumper)
        gap *= room * (1.0 + TRAILING_STRETCH * trailing) \
            * (1.0 + UNSET_STRETCH * (1.0 - readiness(defender, shooter, closing=jumper)))
    lift = CONTEST_LIFT * (1.0 - jumper) * vertical(defender) / 12.0
    return hand_gap(defender, gap, release_height(shooter, jumper), lift)


def closeness(contest: float) -> float:
    """How much of the full contest a defender this far off the shot (effective feet) puts on
    it: 1 on top of him, 0 at OPEN_AT, falling slowly at first (CONTEST_SHAPE) so a hand a
    few feet off still bothers the shot."""
    return 1.0 - min(contest / OPEN_AT, 1.0) ** CONTEST_SHAPE


def crowd(state: GameState, shooter: Player) -> int:
    """Defenders within CROWD_AT of the shooter and not trailing him: in front or beside,
    up to CROWD_BESIDE off his line to the rim (a man on his hip is in the way of the finish;
    user log keypress02.jsonl, 2026-12-24: three men within 4 ft cost a short shot little)."""
    to_rim = shooter.position.angle_to(state.basket)
    return sum(1 for d in state.team(shooter.team.opponent)
               if 0.0 < d.position.distance_to(shooter.position) <= CROWD_AT
               and math.cos(shooter.position.angle_to(d.position) - to_rim) >= math.cos(CROWD_BESIDE))


def jumper_share(zone: str, distance: float) -> float:
    """How much of the shot is a jumper rather than a finish: 0 at the rim, 1 from mid-range
    out, rising with distance across the short zone."""
    if zone == "rim":
        return 0.0
    if zone != "short":
        return 1.0
    return min(1.0, max(0.0, (distance - RIM_WITHIN) / (SHORT_WITHIN - RIM_WITHIN)))


def skill_factor(profile: Profile, zone: str, distance: float) -> float:
    """The shooter's odds multiplier for the zone; see the module docstring."""
    w = jumper_share(zone, distance)
    finishing = tilt(profile.finishing, FINISHING_K)
    shooting = tilt(getattr(profile, ZONE_SKILL[zone]), SHOOTING_K) if w else 1.0
    return finishing ** (1 - w) * shooting ** w


def poise(profile: Profile, zone: str, distance: float) -> float:
    """The multiplier on what a contest costs him; see the module docstring."""
    w = jumper_share(zone, distance)
    return (tilt(profile.finishing, -FINISH_THROUGH_K) ** (1 - w)
            * tilt(profile.confidence, -CONFIDENCE_K) ** w)


def post_skill(profile: Profile, distance: float) -> float:
    """A post shot's odds multiplier: the hook on post, the turnaround on post and mid."""
    hook = tilt(profile.post, POST_SHOT_K)
    if distance < HOOK_WITHIN:
        return hook
    return math.sqrt(hook * tilt(profile.mid, SHOOTING_K))


def post_room(shooter: Player, defender: Player) -> float:
    """How many times as far `defender`'s contest counts on a post shot; see the module
    docstring. 1.0 for anyone else's shot."""
    if not shooter.posting:
        return 1.0
    size = (shooter.body.height_in / defender.body.height_in) ** 2
    return 1.0 + POST_SHIELD * edge(shooter.profile.post, defender.profile.on_ball_d,
                                    POST_ROOM_K) * size


def post_poise(profile: Profile) -> float:
    """The multiplier on what a contest costs a post shot."""
    return tilt(profile.post, -FINISH_THROUGH_K)


def moving_factor(shooter: Player, zone: str) -> float:
    """The shooter's odds multiplier for releasing a jumper on the move; see the module
    docstring. 1.0 standing still, or for a shot at the rim or a short one."""
    if zone not in JUMPERS:
        return 1.0
    pace = min(1.0, math.hypot(shooter.velocity.x, shooter.velocity.y) / shooter.max_speed)
    return max(0.0, 1.0 - MOVE_COST * pace * tilt(shooter.profile.moving, -MOVING_K))


def release_spot(state: GameState, shooter_id: str) -> Point:
    """Where his shot goes up: FINAL_STEP toward the rim, shortened as the shot becomes a
    jumper and as a defender closes on him (`closeness` of the nearest contest), stopping
    at FINISH_AT, or STEP_BODY short of a defender in his path."""
    shooter = state.player(shooter_id)
    spot, rim = shooter.position, state.basket
    distance = spot.distance_to(rim)
    if distance >= SHORT_WITHIN or court.is_three_point(spot, rim):
        return spot
    defense = state.team(shooter.team.opponent)
    fade = min(1.0, (SHORT_WITHIN - distance) / (SHORT_WITHIN - STEP_FROM))
    contest = min(contest_distance(shooter, d, rim) for d in defense)
    step = min(FINAL_STEP * fade * (1.0 - closeness(contest)), distance - FINISH_AT)
    a = spot.angle_to(rim)
    ux, uy = math.cos(a), math.sin(a)
    for d in defense:
        ahead = (d.position.x - spot.x) * ux + (d.position.y - spot.y) * uy
        aside = abs((d.position.y - spot.y) * ux - (d.position.x - spot.x) * uy)
        if ahead > 0.0 and aside <= STEP_PATH:
            step = min(step, ahead - STEP_BODY)
    if step <= 0.0:
        return spot
    return Point(spot.x + step * ux, spot.y + step * uy)


def at_release(state: GameState, shooter_id: str) -> GameState:
    """The state with the shooter at his release spot, a finisher (inside SHORT_WITHIN)
    turned toward the rim for STEP_TIME at his turn rate, and the defense carried on through
    his stride (`in_stride`)."""
    shooter = state.player(shooter_id)
    spot = release_spot(state, shooter_id)
    heading = shooter.heading
    if spot.distance_to(state.basket) < SHORT_WITHIN and not court.is_three_point(spot, state.basket):
        heading = turn_toward(heading, spot.angle_to(state.basket), shooter.turn_rate * STEP_TIME)
    if spot == shooter.position and heading == shooter.heading:
        return state
    stepped = replace(shooter, position=spot, heading=heading)
    stride = STEP_TIME * spot.distance_to(shooter.position) / FINAL_STEP
    return replace(state, players=tuple(
        stepped if p.id == shooter_id
        else in_stride(p, stepped, stride) if p.team is not shooter.team else p
        for p in state.players))


def in_stride(defender: Player, shooter: Player, seconds: float) -> Player:
    """The defender `seconds` on at his velocity while `shooter` (at his release spot)
    strides there: a man chasing him keeps up; one running at him gets to him but not
    through him: he stops at body contact, or where he passes nearest him."""
    v = defender.velocity
    speed2 = v.x * v.x + v.y * v.y
    if speed2 == 0.0 or seconds <= 0.0:
        return defender
    at, spot = defender.position, shooter.position
    rx, ry = at.x - spot.x, at.y - spot.y
    toward = rx * v.x + ry * v.y  # < 0: closing on the spot
    t = seconds
    if toward < 0.0:
        room = defender.body.radius + shooter.body.radius
        gap2 = rx * rx + ry * ry - room * room
        if gap2 <= 0.0:
            return defender  # already in contact: no closer
        t = min(t, -toward / speed2)  # nearest approach
        disc = toward * toward - speed2 * gap2
        if disc >= 0.0:
            t = min(t, (-toward - math.sqrt(disc)) / speed2)  # contact
    return replace(defender, position=Point(at.x + v.x * t, at.y + v.y * t))


def shot_odds(state: GameState, shooter_id: str) -> ShotOdds:
    state = at_release(state, shooter_id)
    shooter = state.player(shooter_id)
    zone, distance, three = zone_of(state, shooter_id)
    if three:
        rate = OPEN_THREE[zone] - DEEP_PENALTY * max(0.0, distance - DEEP_THREE_FROM)
    else:
        rate = open_two(distance)
    defense = state.team(shooter.team.opponent)
    post = shooter.posting and not three
    contests = [contest_distance(shooter, d, state.basket, post_room(shooter, d) if post else 1.0)
                for d in defense]
    contest = min(contests)
    full = CONTESTED_FACTOR if three else TWO_CONTESTED_FACTOR
    steady = post_poise(shooter.profile) if post else poise(shooter.profile, zone, distance)
    contest_factor = math.prod(
        max(0.0, 1 - (1 - full) * closeness(c) * steady
            * tilt(d.profile.contest, CONTEST_K)) for c, d in zip(contests, defense))

    rate *= post_skill(shooter.profile, distance) if post else \
        skill_factor(shooter.profile, zone, distance)
    can_dunk = dunk_share(lift_over_rim(shooter, running=state.transition), distance)
    share = can_dunk * math.prod(1.0 - closeness(c) for c in contests)  # open past every hand
    dunk_rate = rate + (DUNK_RATE - rate) * can_dunk
    rate += (DUNK_RATE - rate) * share
    dunk = distance < DUNK_CALL and share >= 0.5
    nearest = defense[contests.index(contest)]
    poster = 0.0 if dunk or distance >= DUNK_CALL else min(POSTER_MAX, POSTER_BASE * can_dunk
        * closeness(contest) * math.exp((jump_reach(shooter) - jump_reach(nearest)) / POSTER_INCHES)
        * tilt(shooter.profile.finishing, POSTER_K))

    traffic = 1.0 if three or distance >= SHORT_WITHIN else \
        TRAFFIC_FACTOR ** max(0, crowd(state, shooter) - 1)

    off = abs(wrap_angle(shooter.heading - shooter.position.angle_to(state.basket)))
    over = max(0.0, off - SQUARE_WITHIN) / (math.pi - SQUARE_WITHIN)
    facing_factor = 1.0 if post else 1.0 - (1.0 - BACKWARDS_FACTOR) * over

    cap = DUNK_RATE if dunk else MAX_RATE
    moving = moving_factor(shooter, zone)
    others = contest_factor * traffic * facing_factor * moving
    p = min(cap, max(MIN_RATE, rate * others))
    block = block_odds(state, shooter_id)
    poster_make = min(DUNK_RATE, max(MIN_RATE, dunk_rate * others)) if poster else 0.0
    probability = (1.0 - poster) * p * (1.0 - block) + poster * poster_make
    by = shot_fouls(state, shooter_id, air_window(vertical(shooter)),
                    1.0 - jumper_share(zone, distance))
    foul = 1.0 - math.prod(1.0 - p for p in by.values())
    fouler = max(by, key=by.get) if by else nearest.id
    missed = 0.0
    if foul > 0.0 and state.crew is not None:  # the crew's look at the contact (`_whistle_foul`)
        a, b = shooter.position, state.player(fouler).position
        missed = referees.miss_odds(state, referees.SHOOTING_FOUL,
                                    Point((a.x + b.x) / 2, (a.y + b.y) / 2), (shooter_id, fouler))
    return ShotOdds(zone, distance, three, contest, off, probability, dunk, block, poster,
                    poster_make, foul, fouler, missed)


def blocks(state: GameState, shooter_id: str) -> dict[str, float]:
    """Each defender's odds of blocking the shot `shooter_id` would take from where he
    stands (only those who can); see the module docstring. Pass the state `at_release`."""
    shooter = state.player(shooter_id)
    zone, distance, three = zone_at(shooter.position, state.basket)
    if three:
        return {}
    jumper = jumper_share(zone, distance)
    path = early_flight(shooter, state.basket, jumper)
    odds = {}
    for d in state.team(shooter.team.opponent):
        if d.held_until > state.tick:
            continue
        deepest = in_his_hand(d, shooter.position, post_room(shooter, d), path)
        if deepest <= 0.0:
            continue
        trailing = behind(shooter.position, d.position, state.basket, jumper)
        p = BASE_BLOCK * deepest * (1.0 - (1.0 - TRAILING_BLOCK) * trailing) \
            * tilt(d.profile.contest, BLOCK_K)
        odds[d.id] = MAX_BLOCK * (1.0 - math.exp(-p / MAX_BLOCK))  # ~p when small
    return odds


def early_flight(shooter: Player, rim: Point, jumper: float) -> list[tuple[Point, float, float]]:
    """(over the floor, feet up, seconds out) every BLOCK_STEP of the shot's flight from his
    release (`release_height`) to the top of its arc: the ball on its way up, where a block
    is legal (NBA rule 11), on the path the shot takes to the rim (ball_path.entry)."""
    start = in_front(shooter.position, rim)
    distance = start.distance_to(rim)
    release = release_height(shooter, jumper)
    across, down = entry(distance, RIM_HEIGHT - release, arrival(jumper)[1])
    rise = -down + G * max(distance, 1.0) / across
    a = start.angle_to(rim) if distance > 0.0 else 0.0
    ux, uy = math.cos(a), math.sin(a)
    out = []
    for k in range(int(across * max(rise, 0.0) / G / BLOCK_STEP) + 1):
        t = k * BLOCK_STEP / across
        out.append((Point(start.x + ux * k * BLOCK_STEP, start.y + uy * k * BLOCK_STEP),
                    release + rise * t - G * t * t / 2.0, t))
    return out


def in_his_hand(d: Player, shooter: Point, room: float,
                path: list[tuple[Point, float, float]]) -> float:
    """How deep in his hand (hands.depth) the shot gets on `path`, at its deepest, his jump
    at its top as the ball leaves the shooter's hand (`lift_at`) and his lunge toward it;
    `room`: as if he stood that many times as far from the shooter (`post_room`)."""
    at = Point(shooter.x + (d.position.x - shooter.x) * room,
               shooter.y + (d.position.y - shooter.y) * room)
    step, reach = lunge(d), hand_reach(d)
    deepest = 0.0
    for ball, z, t in path:
        out = at.distance_to(ball)
        if out < reach:
            deepest = max(deepest, depth(d, out, z, lift_at(d, t), step))
    return deepest


def block_odds(state: GameState, shooter_id: str) -> float:
    """The odds that somebody blocks it."""
    return 1.0 - math.prod(1.0 - p for p in blocks(state, shooter_id).values())


def shot_launched(ball: object, tick: int) -> tuple[str, int] | None:
    """(shooter, points at stake) if a shot went up on `tick`: in the air, or blocked
    (only a two is blocked)."""
    if isinstance(ball, BallShot) and ball.launch_tick == tick:
        return ball.shooter, ball.points
    if isinstance(ball, BallLoose) and ball.blocked_by and ball.launch_tick == tick:
        return ball.shooter, 2
    return None


def open_two(distance: float) -> float:
    """OPEN_TWO at `distance` feet: straight lines between its points."""
    (near, high), *_ = OPEN_TWO
    if distance <= near:
        return high
    for (d0, r0), (d1, r1) in pairwise(OPEN_TWO):
        if distance <= d1:
            return r0 + (r1 - r0) * (distance - d0) / (d1 - d0)
    return OPEN_TWO[-1][1]


def lift_over_rim(player: Player, running: bool = False) -> float:
    """Inches his reach at the top of his jump clears DUNK_CLEARS by (negative: short);
    `running`: on the break, with a run-up."""
    return jump_reach(player, running) - DUNK_CLEARS


def dunk_share(lift: float, distance: float) -> float:
    """How far the open rate moves toward DUNK_RATE: by lift, faded out with distance."""
    by_lift = min(1.0, max(0.0, lift / DUNK_LIFT))
    near = min(1.0, max(0.0, (DUNK_WITHIN - distance) / (DUNK_WITHIN - DUNK_FULL)))
    return by_lift * near


BEHIND_THE_BOARD = "behind the backboard"  # no shot at a rim goes up from behind its board


def launch_shot(state: GameState, cmd: Shoot, rng: random.Random,
                tick_hz: int) -> tuple[GameState, list[Event]]:
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.shooter):
        return state, [CommandRejected(state.tick, repr(cmd), "shooter does not hold the ball")]
    if court.behind_backboard(state.player(cmd.shooter).position, state.basket):
        return state, [CommandRejected(state.tick, repr(cmd), BEHIND_THE_BOARD)]
    odds = shot_odds(state, cmd.shooter)
    look = expected_points(odds, state.player(cmd.shooter))  # the look, before the roll
    if odds.poster > 0.0 and rng.random() < odds.poster:  # up and through the contest
        odds = replace(odds, dunk=True, probability=odds.poster_make, block=0.0, poster=1.0)
        goes_in = odds.poster_make
    else:
        if odds.block > 0.0 and rng.random() < odds.block:
            by = blocks(at_release(state, cmd.shooter), cmd.shooter)
            return _blocked(state, cmd.shooter, odds, max(by, key=by.get), rng, tick_hz)
        goes_in = finish_odds(odds)
    fouled = odds.foul > 0.0 and rng.random() < odds.foul
    made = rng.random() < goes_in * (FOULED_MAKE if fouled else 1.0)  # contact, called or not
    calls: list[Event] = []
    if fouled:
        fouled, calls = _whistle_foul(state, cmd.shooter, odds.fouler, rng)
    hang = SHOT_HANG + odds.distance / SHOT_SPEED
    arrival = state.tick + max(1, math.ceil(hang * tick_hz))
    start = state.player(cmd.shooter).position
    ball = BallShot(cmd.shooter, start, state.basket, state.tick, arrival, made,
                    3 if odds.three else 2, odds.fouler if fouled else None, odds.dunk)
    event = ShotTaken(state.tick, cmd.shooter, odds.zone, round(odds.distance, 2),
                      round(odds.contest, 2), round(math.degrees(odds.facing_off), 1),
                      round(odds.probability, 4), made, arrival, odds.dunk, fouled,
                      round(look, 4))
    return replace(state, ball=ball), [event, *calls]


def _whistle_foul(state: GameState, shooter: str, fouler: str,
                  rng: random.Random) -> tuple[bool, list[Event]]:
    """The referees' look at the contact, between the shooter and the fouler: called, a
    ShootingFoul; missed, a CallMissed and the shot plays on (sim/referees.py)."""
    a, b = state.player(shooter).position, state.player(fouler).position
    look = referees.whistle(state, referees.SHOOTING_FOUL, Point((a.x + b.x) / 2, (a.y + b.y) / 2),
                            (shooter, fouler), rng)
    x, y = round(look.at.x, 1), round(look.at.y, 1)
    if look.called:
        return True, [ShootingFoul(state.tick, shooter, fouler, look.ref, x, y)]
    log.debug("tick %d shooting foul missed on %s by %s", state.tick, fouler, look.ref)
    return False, [CallMissed(state.tick, referees.SHOOTING_FOUL, fouler, look.ref, x, y)]


def finish_odds(odds: ShotOdds) -> float:
    """That it goes in, given he did not dunk through the contest and was not blocked."""
    rest = odds.probability - odds.poster * odds.poster_make
    return rest / ((1.0 - odds.poster) * (1.0 - odds.block))


def _blocked(state: GameState, shooter_id: str, odds: ShotOdds, blocker: str,
             rng: random.Random, tick_hz: int) -> tuple[GameState, list[Event]]:
    """The shot is swatted: it comes loose off the blocker's hand, on a path set by the
    shot and where he met it from (sim/carom.py `swatted`)."""
    released = at_release(state, shooter_id)
    start = released.player(shooter_id).position
    jumper = jumper_share(odds.zone, odds.distance)
    path, down, end = swatted(start, released.player(blocker).position, state.basket,
                              hand_reach(released.player(blocker)), jumper, rng, tick_hz,
                              release_height(released.player(shooter_id), jumper))
    ball = BallLoose(start, end, state.tick, state.tick + down, shooter_id, odds.distance,
                     blocker, dunk=odds.dunk, path=path)
    taken = ShotTaken(state.tick, shooter_id, odds.zone, round(odds.distance, 2),
                      round(odds.contest, 2), round(math.degrees(odds.facing_off), 1),
                      round(odds.probability, 4), False, state.tick, odds.dunk, False,
                      round(expected_points(odds, state.player(shooter_id)), 4))
    return replace(state, ball=ball), [taken, ShotBlocked(state.tick, shooter_id, blocker)]


def resolve_shot(state: GameState, rng: random.Random,
                 tick_hz: int) -> tuple[GameState, list[Event]]:
    """On arrival: a make scores and goes dead for the other team to throw in (sim/inbound.py);
    a miss comes off the rim."""
    ball = state.ball
    if not (isinstance(ball, BallShot) and state.tick >= ball.arrival_tick):
        return state, []
    if ball.fouled_by is not None:
        return to_the_line(state, ball, tick_hz)
    if ball.made:
        score = state.score.add(state.offense, ball.points)
        made = ShotMade(state.tick, ball.shooter, ball.points, score.home, score.away)
        state = dead_ball(replace(state, score=score), tick_hz)
        return state, [made, PossessionStarted(state.tick, str(state.offense), state.possession)]
    zone, distance, _ = zone_at(ball.start, ball.end)
    off = carom(state, ball, rng, tick_hz, jumper_share(zone, distance))
    return replace(state, ball=off), [ShotMissed(state.tick, ball.shooter)]
