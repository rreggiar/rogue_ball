"""Defensive calls and positioning.

Each scheme is a function (state, defenders) -> {defender id: target}, registered in SCHEMES;
adding a scheme means adding a function, not editing `update_defense_targets`.
"""

import math
from collections.abc import Callable

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import SetCoverage, SetDefense, SetDeny, SetPressure
from rogue_ball.sim.events import CoverageSet, DefenseSet, DenySet, Event, PressureSet, Switched
from rogue_ball.sim.exposure import exposure
from rogue_ball.sim.hands import arm
from rogue_ball.sim.matchups import fits_crossed
from rogue_ball.sim.pickup import pickup_depth
from rogue_ball.sim.profile import AVERAGE, RATING_SD, tilt
from rogue_ball.sim.reaction import REACT_TIME, reaction_ticks
from rogue_ball.sim.stall import stall
from rogue_ball.sim.state import (
    BASE_RADIUS,
    PRESSURE_LEVEL,
    BallDead,
    BallHeld,
    BallInFlight,
    BallOut,
    Coverage,
    GameState,
    Help,
    Player,
    Pressure,
    Scheme,
    Team,
    ball_position,
)

GUARD_DISTANCE = 3.0  # feet goal-side of the assignment at normal pressure
LEAN = 0.5  # placeholder feet a man playing the post body on leans into him (`body_on`)
READ_AHEAD = 0.25  # seconds: the on-ball defender guards where the ball handler is going
LANE_READ_AHEAD = 1.0  # seconds: in the break, an off-ball defender guards where his man runs
# Ball-you-man sag: beyond SAG_START feet from the ball, a defender slides toward the help
# line, 1/SAG_SPAN of the way per foot, up to MAX_SAG of the way. Placeholder.
SAG_START = 12.0
SAG_SPAN = 40.0
MAX_SAG = 0.4
# How deep he helps (x MAX_SAG): the coach's help call, and his own awareness (an unaware
# one hugs his man; an aware one sits in the paint). 1.0 for an average one at normal help.
HELP_DEPTH = {Help.STAY_HOME: 0.7, Help.NORMAL: 1.0, Help.LOAD: 1.25}
DEPTH_K = 0.8  # awareness: x0.73 (least aware) to x1.38 (most)
# Two passes away he may sag deeper: depth x (1 + WEAK_SAG x (1 - exposure)), so the weak
# side builds the help wall and the strong side stays home (sim/exposure.py). Stay home
# keeps everyone attached. Placeholders.
WEAK_SAG = {Help.STAY_HOME: 0.0, Help.NORMAL: 1.0, Help.LOAD: 1.0}
# Pressure (0..1) trades help for denial; NORMAL_PRESSURE reproduces the numbers above.
NORMAL_PRESSURE = 0.5
GAMBLE_PRESSURE = 0.6  # pressure added by zero discipline (taken off by full discipline)
TIGHTEST, LOOSEST = 1.5, 4.5  # guard distance at pressure 1 and 0
DENY_FROM = 0.6  # above this, an off-ball defender slides into the passing lane
DENY_DISTANCE = 3.0  # feet from his man, on the line to the ball
# His man's three moves his pressure: SHOT_PRESSURE per rating point of the three he reads
# off the average, so he packs the paint off a poor shooter and crowds a good one. He reads
# the shot as the closer does (sim/closeout.py: READ_NOISE, JUDGE_K): an average judge
# halfway from the league average to the truth, an aware one nearly all the way.
SHOT_PRESSURE = 2.0  # placeholder: a poor shooter (1 SD) read by an average judge, -0.15
SHOT_READ_NOISE = 0.15
SHOT_JUDGE_K = 2.0
# Screen coverage, for the defender of a screener whose screen is set. Placeholders.
DROP_DEPTH = 10.0  # drop: feet from the rim, on the line to the player screened for
COVERAGE_FROM = 8.0  # feet: an average big reads the screen once it is this close to its man
SCREEN_READ_K = 1.0  # the read: x0.6 (4.9 ft) to x1.6 (13 ft) of COVERAGE_FROM across awareness
READ_HZ = 20  # sim ticks a second (sim/step.py TICK_HZ), for the reaction clock
BACK_IN_FRONT = 4.0  # feet: a guard free of the screen and this close, goal side, is back on the ball
MIDDLE = 2.0  # feet either side of the rim's line: the ball is in the middle of the floor
SWITCH_SHOW = 2.5  # switch: feet past the screener, on the far side from the player screened for
ICE_FORCE = 6.0  # ice at the top: feet to the side away from the screen the big plays the ball from. Placeholder
STANCE_FLOOR = GUARD_DISTANCE - 2.0 * BASE_RADIUS  # feet of floor between two average bodies in a guard's stance
NO_SHIFT = Point(0.0, 0.0)
CLOSING_FROM = 6.0  # feet off his man with the ball: farther, he is closing out
CLOSEOUT_ANGLE = math.radians(30.0)  # placeholder: how far off the line to the rim he comes
# How a closer commits to arrive (sim/closeout.py, `Player.closeout`): short, balanced at
# arm's length; flying by at the shooter's shoulder; or already flown by him.
SHORT, FLY, FLOWN = 1.0, -1.0, 0.0
CHOP = 0.5  # placeholder: share of his braking a man stopping short plans his stop at (chop steps)
FLY_CLEAR = 0.5  # placeholder feet between the bodies as a flyer goes by the shooter's shoulder
RUN_THROUGH = 6.0  # placeholder feet past the shoulder a flyer runs on: he does not brake for it
# Off the ball, a man behind his pickup point is played as if he stood SINK of the ground
# his defender could cover while he runs to it inside it, but no deeper than SINK_FLOOR
# feet out (`waiting_point`). Placeholders.
SINK = 0.5
SINK_FLOOR = 20.0
# Help is there to stop a drive or an entry pass, and a ball far out can threaten neither:
# the sag is full while the ball's man could reach the arc in LOAD_TIME seconds at his top
# speed, and fades to none LOAD_SPAN seconds past that (`ball_threat`). Placeholders.
LOAD_TIME = 0.5
LOAD_SPAN = 1.0


def no_deeper(target: Point, rim: Point, depth: float) -> Point:
    """`target`, pulled in along its line to the rim to at most `depth` feet out."""
    out = target.distance_to(rim)
    if out <= depth:
        return target
    return Point(rim.x + (target.x - rim.x) * depth / out, rim.y + (target.y - rim.y) * depth / out)


def goal_side(man: Point, rim: Point, distance: float) -> Point:
    """`distance` feet from `man` toward the rim, but never past the rim."""
    distance = min(distance, man.distance_to(rim))
    a = man.angle_to(rim)
    return Point(man.x + distance * math.cos(a), man.y + distance * math.sin(a))


def time_to_run(p: Player, dist: float, speed: float = 0.0, top: float | None = None) -> float:
    """Seconds for `p` to run `dist` feet starting at `speed` (a standstill by default):
    accelerating to `top` (his top speed by default), or only part way on a short run."""
    top = p.max_speed if top is None else top
    speed = min(max(speed, 0.0), top)
    speeding_up = (top ** 2 - speed ** 2) / (2.0 * p.acceleration)  # feet to top speed
    if dist < speeding_up:
        return (math.sqrt(speed ** 2 + 2.0 * p.acceleration * dist) - speed) / p.acceleration
    return (top - speed) / p.acceleration + (dist - speeding_up) / top


def run_distance(p: Player, seconds: float, speed: float = 0.0) -> float:
    """Feet `p` runs in `seconds` starting at `speed`, accelerating to his top speed: the
    inverse of `time_to_run`."""
    speed = min(max(speed, 0.0), p.max_speed)
    speeding_up = (p.max_speed - speed) / p.acceleration  # seconds to top speed
    if seconds < speeding_up:
        return speed * seconds + 0.5 * p.acceleration * seconds ** 2
    return (p.max_speed ** 2 - speed ** 2) / (2.0 * p.acceleration) \
        + (seconds - speeding_up) * p.max_speed


def _toward(a: Point, b: Point, frac: float) -> Point:
    return Point(a.x + (b.x - a.x) * frac, a.y + (b.y - a.y) * frac)


def guard_distance(pressure: float) -> float:
    """Feet a defender plays off his man at `pressure` (0..1): LOOSEST to TIGHTEST,
    GUARD_DISTANCE at NORMAL_PRESSURE."""
    return LOOSEST + (TIGHTEST - LOOSEST) * pressure


def man_target(man: Point, ball: Point, rim: Point, pressure: float = NORMAL_PRESSURE,
               depth: float = 1.0) -> Point:
    """Where a man defender stands, given how hard he is guarding (`pressure`, 0..1).

    Low pressure: looser, and pulled farther toward the help line (the midpoint of ball and
    rim, so he stands off the ball-man line and can keep both in view), but never farther
    from the rim than straight up: helping does not give up goal side. High pressure:
    tighter, little sag, and off the ball he slides into the passing lane (deny).
    That is the trade: pressure contests the catch but leaves the paint empty and puts
    the defender's back to a back-cut. `depth` scales how far he may sag (`help_depth`).
    """
    base = goal_side(man, rim, guard_distance(pressure))
    max_sag = min(MAX_SAG * depth * (1.0 - pressure) / (1.0 - NORMAL_PRESSURE), 1.0)
    sag = min(max((man.distance_to(ball) - SAG_START) / SAG_SPAN, 0.0), max_sag)
    # help is over toward the ball, never out: a man deeper than the help line (a wing
    # ahead of the ball, a dunker) keeps his defender at least as deep as straight up
    spot = no_deeper(_toward(base, _toward(ball, rim, 0.5), sag), rim, base.distance_to(rim))
    from_ball = man.distance_to(ball)
    if pressure > DENY_FROM and from_ball > DENY_DISTANCE:
        deny = _toward(man, ball, DENY_DISTANCE / from_ball)
        spot = _toward(spot, deny, (pressure - DENY_FROM) / (1.0 - DENY_FROM))
    return spot


def shot_read(defender: Player, man: Player) -> float:
    """The three rating `defender` reads `man` shooting with: the expected rating for a
    judge whose read of it is off by SHOT_READ_NOISE / his awareness tilt, against a league spread of RATING_SD, so a poor judge guards everyone as average."""
    noise = SHOT_READ_NOISE / tilt(defender.profile.awareness, SHOT_JUDGE_K)
    trust = RATING_SD ** 2 / (RATING_SD ** 2 + noise ** 2)
    return AVERAGE + trust * (man.profile.three - AVERAGE)


def threat(defender: Player, man: Player) -> float:
    """How much his man's three moves his pressure (SHOT_PRESSURE): less off a shooter he
    reads as poor (looser, deeper toward the help line: his shot is worth less than the
    paint), more on one he reads as good."""
    return SHOT_PRESSURE * (shot_read(defender, man) - AVERAGE)


def defender_pressure(state: GameState, defender: Player) -> float:
    """Team call + the defender's own tendency (an undisciplined one gambles: presses up)
    + the threat of his man's three as he reads it, clamped to 0..1; full pressure on the
    man his team denies."""
    if defender.assignment is not None and defender.assignment == denied(state, defender.team):
        return 1.0
    level = PRESSURE_LEVEL[state.calls.pressure(defender.team)]
    level += GAMBLE_PRESSURE * (AVERAGE - defender.profile.discipline)
    if defender.assignment is not None:
        level += threat(defender, state.player(defender.assignment))
    return min(max(level, 0.0), 1.0)


def help_sense(defender: Player) -> float:
    """How far off his man he dares to help, by his awareness: 1.0 for an average one."""
    return tilt(defender.profile.awareness, DEPTH_K)


def help_depth(state: GameState, defender: Player) -> float:
    """How deep he sags off his man (x MAX_SAG): the team's help call, by his `help_sense`,
    deeper the slower a pass gets to his man (WEAK_SAG, by `exposure`) while the ball is
    live in someone's hands or the air."""
    call = state.calls.help(defender.team)
    depth = HELP_DEPTH[call] * help_sense(defender)
    if defender.assignment is None or not isinstance(state.ball, BallHeld | BallInFlight):
        return depth
    man = state.player(defender.assignment)
    return depth * (1.0 + WEAK_SAG[call] * (1.0 - exposure(state, man)))


def ball_threat(state: GameState) -> float:
    """How far the help loads (0..1, x `help_depth`): by the time the ball's man (the
    holder, or the man it is going to) needs to reach the arc at his top speed, full within
    LOAD_TIME, none past LOAD_TIME + LOAD_SPAN. With no one bringing it (a shot, a carom) the
    help is full. A ball in the backcourt can threaten neither a drive nor an entry pass, but
    a sag by distance from it, toward the midpoint of ball and rim, pulled all five to the
    middle there: three defenders at 22 ft, the closest two 0.4 ft apart, while their men
    stood spread 14.7 ft off the middle line (user log latest.jsonl tick 3334, build 6096fae)."""
    ball = state.ball
    if isinstance(ball, BallHeld):
        carrier = ball.holder
    elif isinstance(ball, BallInFlight | BallOut | BallDead):
        carrier = ball.receiver
    else:
        return 1.0
    beyond = ball_position(state).distance_to(state.basket) - court.THREE_POINT_RADIUS
    time = max(beyond, 0.0) / state.player(carrier).max_speed
    return min(max(1.0 - (time - LOAD_TIME) / LOAD_SPAN, 0.0), 1.0)


def read_point(state: GameState, defender: Player, player: Player) -> Point:
    """Where `defender` reads `player`, by his reaction time against an average one
    (sim/reaction.py): an aware big plays the two-man game where it is going, an unaware
    one where it was. Exactly where it is for an average reader."""
    lag = (reaction_ticks(defender, READ_HZ) - round(REACT_TIME * READ_HZ)) / READ_HZ
    p, v = player.position, player.velocity
    return Point(min(max(p.x - v.x * lag, 0.0), court.LENGTH),
                 min(max(p.y - v.y * lag, 0.0), court.WIDTH))


def reads_screen(defender: Player, screener: Player, screened: Point) -> bool:
    """The screener's defender has read the screen: it is set, or coming within
    COVERAGE_FROM of its man, farther for an aware big (he sees it coming and is already
    in his coverage at the set), nearer for an unaware one (he is still guarding his man
    when it hits)."""
    reach = COVERAGE_FROM * tilt(defender.profile.awareness, SCREEN_READ_K)
    return screener.screen_set or screener.position.distance_to(screened) <= reach


def drop_spot(state: GameState, defender: Player, screener: Player,
              shift: Point = NO_SHIFT) -> Point:
    """Drop: the big plays the two-man game from the paint. He sits on the ball's line to
    the rim, DROP_DEPTH off it, shallower only to stay goal side of the ball and of the
    roller (GUARD_DISTANCE in front of each): the ball comes to him, he gives up the
    pull-up and the pop, never the rim. Ball and roller are where he reads them; under ice
    the ball is read `shift` off, where the ice sends it."""
    rim = state.basket
    holder = state.player(state.ball.holder) if isinstance(state.ball, BallHeld) else None
    ball = read_point(state, defender, holder) if holder is not None else ball_position(state)
    ball = Point(ball.x + shift.x, ball.y + shift.y)
    roller = read_point(state, defender, screener)
    depth = min(DROP_DEPTH, rim.distance_to(ball) - GUARD_DISTANCE,
                rim.distance_to(roller) - GUARD_DISTANCE)
    from_rim = rim.distance_to(ball)
    return _toward(rim, ball, max(depth, 0.0) / from_rim) if from_rim > 0 else rim


def screen_side_angle(state: GameState, screened: Player, side: str) -> float:
    """The way to the screen side, left or right of `screened` as he faces the rim: square
    to his line to the rim."""
    sign = 1 if side == "right" else -1
    return screened.position.angle_to(state.basket) - sign * math.pi / 2


def baseline_drive(state: GameState, defender: Player, handler: Player,
                   screener: Player) -> bool:
    """Ice on a side screen has a baseline to take away: the handler, where `defender`
    reads him, is wider than the lane and the screen is on his middle side, so the ice
    sends him down his side of the floor to the baseline. At the top there is none."""
    rim = state.basket
    seen = read_point(state, defender, handler)
    inside = read_point(state, defender, screener).y - seen.y
    return abs(seen.y - rim.y) > court.LANE_WIDTH / 2 and inside * (rim.y - seen.y) > 0.0


def ice_contain_spot(state: GameState, defender: Player, handler: Player,
                     screener: Player) -> Point:
    """Ice on a side screen (`baseline_drive`): the big takes the baseline away. The
    handler's drive is straight down his side of the floor to the rim's level. The big
    stands below the screen in the screener's lane, on the baseline side of the screen
    (where he reads each), square to the ball, and cuts the drive off by sliding across to
    it: after his reaction, across the gap to the drive line less both bodies (his body in
    the way is enough), at SLIDE of his pace (across his hips) from a standstill. He sits
    as deep below the handler as the handler runs in that time, from the speed he already
    has down the drive at his burst and pace (`run_distance`), never closer than a guard's
    stance (STANCE_FLOOR between the bodies) nor above the screen. So a quick, aware big
    sits up near the screen, a slow one deeper, and deeper still against a quick handler.
    If the handler would reach the rim's level first there is no containing him: he drops
    (`drop_spot`)."""
    from rogue_ball.sim.hips import SLIDE  # here: hips imports shooting, which imports back here

    rim = state.basket
    seen = read_point(state, defender, handler)
    lane = read_point(state, defender, screener)
    down = 1.0 if rim.x > seen.x else -1.0  # toward his baseline, along the sideline
    wall = defender.body.radius + handler.body.radius
    slide = max(abs(lane.y - seen.y) - wall, 0.0)
    beat = reaction_ticks(defender, READ_HZ) / READ_HZ \
        + time_to_run(defender, slide, top=SLIDE * defender.max_speed)
    going = handler.velocity.x * down  # his speed down the drive already
    depth = max(run_distance(handler, beat, going), wall + STANCE_FLOOR,
                (lane.x - seen.x) * down)
    if depth > abs(rim.x - seen.x):
        return drop_spot(state, defender, screener)
    return Point(seen.x + down * depth, lane.y)


def guard_on_drive(state: GameState, handler: Player) -> bool:
    """On a side screen under ice, the handler's own man is back in front of him on his
    baseline drive: not reacting to a beat, below him by no more than BACK_IN_FRONT, his
    body across the drive line (within both bodies of it)."""
    guard = _on(state, handler.id)
    if guard is None or guard.held_until > state.tick:
        return False
    down = 1.0 if state.basket.x > handler.position.x else -1.0
    below = (guard.position.x - handler.position.x) * down
    return (0.0 < below <= BACK_IN_FRONT and abs(guard.position.y - handler.position.y)
            <= guard.body.radius + handler.body.radius)


def ice_screen(state: GameState, guard: Player) -> Player | None:
    """Under ice (man, out of transition), the ball screen `guard` jumps: his man holds the
    ball, and a teammate screening left or right for him is coming within `guard`'s read
    of it (`reads_screen`, his own awareness) or has set it."""
    defending = guard.team
    ball = state.ball
    if (state.calls[defending] is not Scheme.MAN or state.transition
            or state.calls.coverage(defending) is not Coverage.ICE
            or not isinstance(ball, BallHeld) or ball.holder != guard.assignment):
        return None
    holder = state.player(ball.holder)
    return next((s for s in state.team(holder.team)
                 if s.screen_for == holder.id and s.screen_side in ("left", "right")
                 and reads_screen(guard, s, holder.position)), None)


def ice_spot(state: GameState, guard: Player, screener: Player) -> Point:
    """Ice: the handler's man jumps the screen. He stands goal side of him (GUARD_DISTANCE)
    and over to the screen side by both their bodies' radii: his body is just clear of the
    handler's line to the rim, across the way to the screen, so the handler can only go away
    from it. A flipped screen he reads once it is set: till then he holds the side it was
    flipped from."""
    handler = state.player(screener.screen_for)
    holder = read_man(state, guard, handler)
    side = screener.screen_side
    if screener.screen_flipped and not screener.screen_set:
        side = {"left": "right", "right": "left"}[side]
    a = screen_side_angle(state, handler, side)
    front = goal_side(holder, state.basket, GUARD_DISTANCE)
    show = guard.body.radius + handler.body.radius
    return Point(front.x + show * math.cos(a), front.y + show * math.sin(a))


def screen_coverage_target(state: GameState, screener: Player) -> Point | None:
    """Where the screener's defender stands while the screen is coming or set, or (drop)
    while he rolls (None: guard him). He plays it once he reads it (`reads_screen`), and
    from where he reads the ball and the screen (`read_point`): the call says where he
    goes, his awareness how early and how true."""
    defender = _on(state, screener.id)
    if defender is None:
        return None
    coverage = Coverage.SWITCH if switches(state, screener) \
        else state.calls.coverage(screener.team.opponent)
    ball = state.ball
    handler = state.player(ball.passer if isinstance(ball, BallInFlight) else ball.holder) \
        if isinstance(ball, BallHeld | BallInFlight) else None
    contains = (coverage is Coverage.ICE and handler is not None
                and baseline_drive(state, defender, handler, screener))
    if screener.rolling and contains:
        # he contains the drive till the ball is passed or picked up or the handler's man is
        # back in front of him on it; then he takes the roll (None: `contain_roll`)
        if not isinstance(ball, BallHeld) or ball.picked_up or guard_on_drive(state, handler):
            return None
        return ice_contain_spot(state, defender, handler, screener)
    if screener.rolling and coverage in (Coverage.DROP, Coverage.ICE):
        return drop_spot(state, defender, screener)
    if screener.rolling and coverage is Coverage.HEDGE and isinstance(state.ball, BallHeld) \
            and not guard_over(state):  # he shows until the guard is over the screen
        return goal_side(read_point(state, defender, state.player(state.ball.holder)),
                         state.basket, GUARD_DISTANCE)
    if screener.screen_for is None:
        return None
    screened_man = state.player(screener.screen_for)
    if not reads_screen(defender, screener, screened_man.position):
        return None
    if coverage is Coverage.DROP:
        return drop_spot(state, defender, screener)
    if contains and screener.screen_side in ("left", "right") and isinstance(ball, BallHeld) \
            and ball.holder == screened_man.id:
        return ice_contain_spot(state, defender, handler, screener)
    if coverage is Coverage.ICE and screener.screen_side in ("left", "right"):
        a = screen_side_angle(state, screened_man, screener.screen_side) + math.pi
        return drop_spot(state, defender, screener, shift=Point(ICE_FORCE * math.cos(a),
                                                                ICE_FORCE * math.sin(a)))
    if coverage is Coverage.BLITZ:  # the trap steers him on the ball (sim/trap.py)
        return None
    # hedge and switch: beside the screener where the ball will come off (its route runs
    # over the screener's spot). A hedge shows there, in the handler's path and not on top
    # of his guard; a switch is there already in front of the ball when the assignments
    # swap at the set (switch_on_screens), not walled off behind the screener's body.
    screened = read_point(state, defender, screened_man)
    apart = screener.position.distance_to(screened)
    if apart == 0.0:
        return None
    exit_side = _toward(screener.position, screened, -SWITCH_SHOW / apart)
    if coverage is Coverage.HEDGE:
        return exit_side
    return goal_side(exit_side, state.basket, TIGHTEST)


def showing(state: GameState, defender: Player) -> bool:
    """Under a hedge or a blitz, `defender` is the big out on the ball: his man is screening
    for the handler, or rolling off the screen."""
    defending = defender.team
    if not isinstance(state.ball, BallHeld) or defender.assignment is None \
            or state.calls[defending] is not Scheme.MAN \
            or state.calls.coverage(defending) not in (Coverage.HEDGE, Coverage.BLITZ):
        return False
    man = state.player(defender.assignment)
    return man.screen_for == state.ball.holder or man.rolling


def guard_back(state: GameState) -> bool:
    """The handler's own defender is back on him: free of the screen, within BACK_IN_FRONT,
    nearer the rim than he is."""
    holder = state.player(state.ball.holder)
    guard = _on(state, holder.id)
    rim = state.basket
    return (guard is not None and guard.held_until <= state.tick
            and guard.position.distance_to(holder.position) <= BACK_IN_FRONT
            and guard.position.distance_to(rim) < holder.position.distance_to(rim))


def guard_over(state: GameState) -> bool:
    """The handler's own defender is over the screen: back in front of him (`guard_back`),
    or free of it and on his hip within BACK_IN_FRONT, chasing (`chasing`: off a live
    screen he trails rather than cut across the roll to get in front, so a show waiting for
    him to get goal side waits out the roll)."""
    holder = state.player(state.ball.holder)
    guard = _on(state, holder.id)
    return guard_back(state) or (
        guard is not None and guard.held_until <= state.tick
        and guard.position.distance_to(holder.position) <= BACK_IN_FRONT
        and chasing(state, guard, holder))


def ball_side(state: GameState, holder: Player, screener: Player) -> float:
    """The strong side, as the sign of its offset across the floor from the rim (+1 or -1):
    the ball's side, or with the ball in the middle (within MIDDLE of the rim's line) the
    side the screen sends him to: the screen's side (`screen_side`, left or right of the
    handler as he faces the rim, the side he comes off it), else the way the screener
    stands from him. 0 if neither says."""
    rim, ball = state.basket, holder.position
    if abs(ball.y - rim.y) > MIDDLE:
        return math.copysign(1.0, ball.y - rim.y)
    if screener.screen_side in ("left", "right"):
        sign = 1 if screener.screen_side == "right" else -1
        lean = math.sin(ball.angle_to(rim) - sign * math.pi / 2)
    else:
        lean = screener.position.y - ball.y
    return math.copysign(1.0, lean) if abs(lean) > 1e-9 else 0.0


def weak_side(state: GameState, screener: Player) -> list[Player]:
    """Defenders whose men are on the weak side, away from the ball (`ball_side`), the
    screener's and the ball's own defenders aside."""
    holder = state.player(state.ball.holder)
    strong, rim = ball_side(state, holder, screener), state.basket
    return [d for d in state.team(state.offense.opponent) if d.assignment is not None
            and d.assignment not in (holder.id, screener.id)
            and strong * (state.player(d.assignment).position.y - rim.y) < 0]


def low_man(state: GameState, screener: Player) -> Player | None:
    """The defender who covers the roll behind a hedge or a blitz (sim/load.py): the one
    whose man is farthest from the ball on the weak side, two passes away (the weak
    corner, in five out). Help comes from two passes away: the pass to his man is the
    skip, the longest and slowest, which the splitter can close out on."""
    ball = state.player(state.ball.holder).position
    return max(weak_side(state, screener),
               key=lambda d: state.player(d.assignment).position.distance_to(ball),
               default=None)


def tag_spot(state: GameState, defender: Player, roller: Player) -> Point:
    """Where a defender tagging a roller meets him: on his line to the rim, GUARD_DISTANCE
    in front of him where `defender` reads him, but no farther out than DROP_DEPTH. He
    waits in the paint for the roll, like a drop big, instead of running out to it."""
    rim = state.basket
    seen = read_point(state, defender, roller)
    from_rim = rim.distance_to(seen)
    depth = min(DROP_DEPTH, from_rim - GUARD_DISTANCE)
    return _toward(rim, seen, max(depth, 0.0) / from_rim) if from_rim > 0 else rim


def contain_roll(defender: Player, roller: Point, rim: Point) -> Point:
    """On the roller's line to the rim, GUARD_DISTANCE in front of him, but never farther
    out than the defender already is: a big who has dropped stays down and meets the roll."""
    depth = min(defender.position.distance_to(rim), roller.distance_to(rim) - GUARD_DISTANCE)
    from_rim = rim.distance_to(roller)
    return _toward(rim, roller, max(depth, 0.0) / from_rim) if from_rim > 0 else rim


def man_targets(state: GameState, defenders: tuple[Player, ...]) -> dict[str, Point]:
    """Each man defender's spot: screen coverage, the roll, ice, over and chase, else his
    man guarded by pressure and help (`man_target`), closing out on the ball.

    No spot is deeper than his man's pickup point (sim/pickup.py). Only the ball's
    defender meets his man there; off the ball a defender plays his man from inside it
    (`waiting_point`), so he sits in his help spot, sagged off the ball line, instead of
    on the pickup arc. Clamping the spot alone stood all five on the 28-ft arc, shoulder
    to shoulder, waiting for men still 60-73 ft out (user log move.jsonl tick 6754: away
    at x 31.9-33.1 with the ball at 44 ft), to be beaten in one line. The man the team
    denies is played out while he is off the ball. The help loads only as the ball comes
    up (`ball_threat`): with it in the backcourt each plays his man straight up. A man
    posting up (sim/post.py) is played body on, goal side and touching him, unless his
    team denies him: then he is fronted or three-quartered, on his line to the ball.
    """
    ball = ball_position(state)
    load = ball_threat(state)
    targets = {}
    for d in defenders:
        if d.assignment is None:
            continue
        man = state.player(d.assignment)
        switched = man.id in d.screened_by  # took the screener
        coverage = None if switched else screen_coverage_target(state, man)
        if coverage is None and man.rolling:
            targets[d.id] = contain_roll(d, d.man_seen or man.position, state.basket)
            continue
        iced = ice_screen(state, d)
        if coverage is None and iced is not None:
            targets[d.id] = ice_spot(state, d, iced)
            continue
        if coverage is None and chasing(state, d, man):
            targets[d.id] = read_man(state, d, man)
            continue
        pressure = defender_pressure(state, d)
        stalled = stall(state, READ_HZ) if _holds(state, man) else 0.0
        pressure += (1.0 - pressure) * stalled  # a man standing on it is pressed up on
        seen = read_man(state, d, man)
        if not _holds(state, man) and man.id != denied(state, d.team):
            seen = waiting_point(state, d, man, seen)
        targets[d.id] = coverage or man_target(
            seen, ball, state.basket, pressure, help_depth(state, d) * load)
        if coverage is None and man.id != denied(state, d.team):
            if man.posting:
                targets[d.id] = body_on(state, d, man)
            elif man.drop_step is not None and man.drop_step[0] == d.id:
                # read right, he plays him body on round the spin; unread, he still leans
                # where he was; read wrong, he is committed to the other side (sim/post.py)
                targets[d.id] = body_on(state, d, man) if d.spin_read == man.drop_step[2] else d.target
        if coverage is None and closing_out(state, d, man):
            targets[d.id] = closeout_spot(state, d, man, targets[d.id])
        # his man's pickup point; a deny plays him out only while he is off the ball;
        # a holder standing on it is gone out to (sim/stall.py), however far out he stands
        if coverage is None and (man.id != denied(state, d.team) or _holds(state, man)):
            depth = pickup_depth(state, man)
            depth += stalled * max(0.0, man.position.distance_to(state.basket) - depth)
            targets[d.id] = no_deeper(targets[d.id], state.basket, depth)
        if coverage is None and d.closing is not None and d.closing[0] == man.id \
                and d.closeout in (SHORT, FLY):
            at = catch_point(state, man)
            turn = -CLOSEOUT_ANGLE * help_side(state, d, man)
            targets[d.id] = (short_spot(state, d, man, at, turn) if d.closeout == SHORT
                             else fly_spot(state, d, man, at, turn))
    return targets


def body_on(state: GameState, defender: Player, man: Player) -> Point:
    """Where a man defender plays a post man (sim/post.py): chest on his back, goal side,
    leaning LEAN into him. He reads him by touch, not ahead along his run: he gives only
    the ground he is pushed off, and follows him off his chest."""
    return goal_side(man.position, state.basket, defender.body.radius + man.body.radius - LEAN)


def waiting_point(state: GameState, defender: Player, man: Player, seen: Point) -> Point:
    """Where an off-ball defender plays `man`, seen at `seen`, from: there, if it is inside
    his pickup point; else pulled in past it by SINK of the ground the defender covers in
    the time `man` takes to run to it, to no deeper than SINK_FLOOR feet. He waits as deep
    as he can and still meet him at the pickup point, stepping up as he comes, so a man
    trailing far behind the ball leaves his defender in the lane, and the shell is staggered
    by how far each man has to come (user log move.jsonl tick 6754: with the ball at 44 ft
    and the other four 60-73 ft out, playing them at their pickup points put all five on
    one 25-28 ft line at the top of the key)."""
    rim = state.basket
    pickup = pickup_depth(state, man)
    beyond = seen.distance_to(rim) - pickup
    if beyond <= 0.0:
        return seen
    give = SINK * defender.max_speed * beyond / man.max_speed
    return no_deeper(seen, rim, max(pickup - give, min(SINK_FLOOR, pickup)))


def closing_out(state: GameState, defender: Player, man: Player) -> bool:
    """In the half court, `man` has the ball and `defender`, his man, is more than
    CLOSING_FROM off him. In the break he is getting back, not closing out."""
    return (not state.transition and isinstance(state.ball, BallHeld)
            and state.ball.holder == man.id
            and defender.position.distance_to(man.position) > CLOSING_FROM)


def help_side(state: GameState, defender: Player, man: Player) -> float:
    """+1 if `defender`'s nearest teammate to `man` is left of his line to the rim (looking
    at it), -1 if right, 0 with none or on the line."""
    others = [d for d in state.team(defender.team) if d.id != defender.id]
    if not others:
        return 0.0
    helper = min(others, key=lambda d: d.position.distance_to(man.position))
    rim = state.basket
    cross = ((rim.x - man.position.x) * (helper.position.y - man.position.y)
             - (rim.y - man.position.y) * (helper.position.x - man.position.x))
    return math.copysign(1.0, cross) if cross else 0.0


def closeout_spot(state: GameState, defender: Player, man: Player, spot: Point) -> Point:
    """Where a defender closing out on the ball runs: his spot turned CLOSEOUT_ANGLE about
    `man`, away from the side his help is on (`help_side`). He takes away the side with no
    help, so the open shoulder runs the shooter at it (sim/driving.py `first_step`)."""
    turn = -CLOSEOUT_ANGLE * help_side(state, defender, man)
    dx, dy = spot.x - man.position.x, spot.y - man.position.y
    c, s = math.cos(turn), math.sin(turn)
    return Point(man.position.x + dx * c - dy * s, man.position.y + dx * s + dy * c)


def catch_point(state: GameState, man: Player) -> Point:
    """Where `man` has the ball to be closed out on: where a pass to him will be caught,
    else where he stands with it."""
    ball = state.ball
    if isinstance(ball, BallInFlight) and ball.receiver == man.id:
        return ball.end
    return man.position


def _turned(state: GameState, at: Point, turn: float) -> tuple[float, float]:
    """The unit vector from `at` toward the rim, turned by `turn`."""
    a = at.angle_to(state.basket) + turn
    return math.cos(a), math.sin(a)


def short_spot(state: GameState, defender: Player, man: Player, at: Point, turn: float) -> Point:
    """Where a closer stopping short arrives (sim/closeout.py): on his closeout line (goal
    side, turned `turn` off the rim's line, as `closeout_spot`) at arm's length from the
    shooter at `at`: his fingertips at the ball, his body a step off to take away the
    drive. He brakes for it in chop steps (`chop`)."""
    ux, uy = _turned(state, at, turn)
    gap = arm(defender) + man.body.radius
    return Point(at.x + ux * gap, at.y + uy * gap)


def fly_spot(state: GameState, defender: Player, man: Player, at: Point, turn: float) -> Point:
    """Where a flying closer runs (sim/closeout.py): by the shooter's shoulder on the side he
    takes away (the side `turn` turns his closeout line to), the two bodies FLY_CLEAR apart
    going by. He runs on through it (`fly_through`), so he plans no stop there: he arrives
    at his run, his hand at the shot, and the drive goes by him the other way."""
    side = math.copysign(1.0, turn) if turn else (
        1.0 if _cross(state, at, defender.position) >= 0.0 else -1.0)
    ux, uy = _turned(state, at, side * math.pi / 2.0)
    off = defender.body.radius + man.body.radius + FLY_CLEAR
    return Point(at.x + ux * off, at.y + uy * off)


def fly_through(defender: Player, shoulder: Point) -> Point:
    """Where a flyer runs on to past the shoulder: RUN_THROUGH on along his run to it (the
    waypoint after it in his route, sim/movement.py `corner_speed`)."""
    run = defender.position.distance_to(shoulder)
    if run == 0.0:
        return shoulder
    return Point(shoulder.x + (shoulder.x - defender.position.x) / run * RUN_THROUGH,
                 shoulder.y + (shoulder.y - defender.position.y) / run * RUN_THROUGH)


def _cross(state: GameState, at: Point, p: Point) -> float:
    """> 0 if `p` is left of the line from `at` to the rim (looking at it)."""
    rim = state.basket
    return (rim.x - at.x) * (p.y - at.y) - (rim.y - at.y) * (p.x - at.x)


def chop(p: Player) -> float:
    """Share of his braking `p` plans his stop at (sim/movement.py `steer`): CHOP while
    stopping short (chop steps: he starts braking sooner, to arrive balanced), else all."""
    return CHOP if p.closeout == SHORT else 1.0


def chasing(state: GameState, defender: Player, man: Player) -> bool:
    """Over and chase: `man` has the ball off a live ball screen (a teammate screening for
    him or rolling off it) and `defender`, his guard, is behind him, farther from the rim.
    He trails on the ball's hip to contest from behind, rather than cutting across goal
    side, through the roller's lane, to get back in front (user log steerplus.jsonl,
    2026-12-18)."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.holder != man.id:
        return False
    rim = state.basket
    if defender.position.distance_to(rim) <= man.position.distance_to(rim):
        return False
    return any(p.screen_for == man.id or p.rolling for p in state.team(man.team))


def read_man(state: GameState, defender: Player, man: Player) -> Point:
    """Where the defender guards his man from. On the ball, READ_AHEAD seconds along the
    handler's run (as he reads it, lagging: sim/vision.py `read_run`) while he sees him: he
    reads the hips and keeps pace instead of chasing.
    Off the ball in the break, LANE_READ_AHEAD along the lane he sees him run: he beats
    him to the corner instead of trailing him into it. Otherwise off the ball, where he
    last saw him: ball-watching is what lets a back-cut beat him. A pass to his man, in
    the break or the half court, is met where it will be caught (his eyes follow it there,
    sim/facing.py): beating him to the catch is what takes the shot away, and where he was
    running past it is no longer the defender's problem (user log eyes.jsonl 8534: read a
    second down the lane, he ran 14 ft past the catch and gave up an open corner three).
    Jumping the lane instead is sim/lanes.py's read, which overrides this."""
    if isinstance(state.ball, BallInFlight) and state.ball.receiver == man.id:
        return state.ball.end
    on_ball = isinstance(state.ball, BallHeld) and state.ball.holder == man.id
    if defender.man_seen is None or defender.unseen_ticks > 0:
        return defender.man_seen or man.position
    ahead = READ_AHEAD if on_ball else LANE_READ_AHEAD if state.transition else 0.0
    run = defender.man_run if on_ball else man.velocity  # on the ball, his read of the run
    return Point(min(max(man.position.x + run.x * ahead, 0.0), court.LENGTH),
                 min(max(man.position.y + run.y * ahead, 0.0), court.WIDTH))


def _on(state: GameState, man_id: str | None) -> Player | None:
    """The defender assigned to `man_id`, if any."""
    return next((d for d in state.team(state.offense.opponent) if d.assignment == man_id), None)


def switches(state: GameState, screener: Player) -> bool:
    """The defenders of `screener` and of the man he screens for will switch his screen:
    the call is switch, or they are crossed (sim/mismatch.py; or one is off his called man,
    sim/matchups.py), so the screen is their
    chance to get back to men who suit them under any call but a blitz (a trap is not a
    switch)."""
    defending = screener.team.opponent
    if state.calls[defending] is not Scheme.MAN or screener.screen_for is None:
        return False
    a, b = _on(state, screener.id), _on(state, screener.screen_for)
    if a is None or b is None:
        return False
    coverage = state.calls.coverage(defending)
    return coverage is Coverage.SWITCH or coverage is not Coverage.BLITZ \
        and fits_crossed(state, a, screener, b, state.player(screener.screen_for))


def switch_on_screens(state: GameState) -> tuple[GameState, list[Event]]:
    """Once a screen is set that its two defenders switch (`switches`), they swap men.
    Neither can be caught by that screen."""
    events: list[Event] = []
    for s in state.team(state.offense):
        if not s.screen_set or not switches(state, s):
            continue
        a, b = _on(state, s.id), _on(state, s.screen_for)
        if s.id in a.screened_by + b.screened_by:
            continue
        swapped = {a.id: replace(a, assignment=b.assignment, man_seen=None,
                                 screened_by=a.screened_by + (s.id,)),
                   b.id: replace(b, assignment=a.assignment, man_seen=None,
                                 screened_by=b.screened_by + (s.id,))}
        state = replace(state, players=tuple(swapped.get(p.id, p) for p in state.players))
        events.append(Switched(state.tick, b.id, a.id))
    return state, events


# 2-3 zone home spots by defender number: (feet out from the rim toward half court, feet across).
# Guards at the elbows, forwards at the short corners, centre in front of the rim. Placeholder.
ZONE_2_3_SPOTS = {1: (12.0, 7.0), 2: (12.0, -7.0), 3: (4.0, -10.0), 4: (4.0, 10.0), 5: (5.0, 0.0)}
ZONE_BACK_LINE = (3, 4, 5)  # hold their depth: they slide only across with the ball
ZONE_SHIFT = 0.3  # fraction of the way each zone spot slides toward the ball at normal help
ZONE_PICKUP_DEPTH = 30.0  # feet from the rim: the zone meets the ball no farther out than this


def zone_spot(rim: Point, out: float, across: float) -> Point:
    toward_half = 1.0 if rim.x < 47 else -1.0
    return Point(rim.x + out * toward_half, rim.y + across)


def zone_give(state: GameState, d: Player, man: Player | None) -> float:
    """How far `d` plays off the shooters his spot closes out to, against his gap at normal
    pressure to an average shooter (1.0). His pressure sets it as it sets a man defender's
    guard distance (`guard_distance`, `defender_pressure`: the call and his discipline): a
    pack sits the zone deeper and tighter, a press extends it. The off-ball `man` in his
    area (None: nobody) moves it by the three `d` reads him with (`shot_read`, the noisy
    read a man defender's sag and stay home take, never the true rating; 2027-01-01):
    off a poor shooter he sags, on a good one he plays up. How much of that he acts on is
    his `help_sense` (awareness): an unaware one less, an aware one more.

    Tighter than normal, the gap closes to nothing at the press's guard distance, so a
    pressed zone meets the shooters at the arc (`zone_reach`; user, 2027-01-01: "up to the
    arc for now"). Looser than normal it grows with the guard distance."""
    gap = guard_distance(defender_pressure(state, d))
    if gap >= GUARD_DISTANCE:
        give = gap / GUARD_DISTANCE
    else:
        press = guard_distance(PRESSURE_LEVEL[Pressure.PRESS])
        give = max((gap - press) / (GUARD_DISTANCE - press), 0.0)
    if man is None:
        return give
    off = (1.0 - shot_read(d, man)) / (1.0 - AVERAGE)
    return max(give * (1.0 + (off - 1.0) * help_sense(d)), 0.0)


def zone_reach(number: int, give: float) -> tuple[float, float]:
    """Zone spot `number`'s (out, across) with its gap to the three-point line scaled by
    `give` (`zone_give`): the guards' gap to the arc along their line from the rim, the back
    line's gap across to the corner (it holds its depth, ZONE_BACK_LINE). So a pack pulls
    the guards in toward the elbows' inside and the forwards toward the lane, a press takes
    the guards toward the arc and the forwards toward the corners; the centre, on the rim's
    line, holds."""
    out, across = ZONE_2_3_SPOTS[number]
    if number in ZONE_BACK_LINE:
        if across == 0.0:
            return out, across
        gap = court.CORNER_THREE_DISTANCE - abs(across)
        return out, math.copysign(max(court.CORNER_THREE_DISTANCE - gap * give, 0.0), across)
    r = math.hypot(out, across)
    r2 = max(court.THREE_POINT_RADIUS - (court.THREE_POINT_RADIUS - r) * give, 0.0)
    return out * r2 / r, across * r2 / r


def zone_areas(state: GameState, homes: dict[str, Point]) -> dict[str, Player]:
    """The off-ball man in each defender's area: of the men (not the ball's) nearest his
    spot of all the zone's `homes`, the one nearest it. Defenders with nobody are left out."""
    ball = ball_man(state)
    areas: dict[str, Player] = {}
    for man in state.team(state.offense):
        if man.id == ball:
            continue
        d = min(homes, key=lambda pid: homes[pid].distance_to(man.position))
        if d not in areas or man.position.distance_to(homes[d]) \
                < areas[d].position.distance_to(homes[d]):
            areas[d] = man
    return areas


def _zone_spots(state: GameState, defenders: tuple[Player, ...],
                balls: dict[str, Point]) -> dict[str, Point]:
    """Each zone defender's spot with the ball where he plays it (`balls`), before anyone
    steps out to it. His spot's reach (`zone_reach`) is by his pressure and the shooter in
    his area (`zone_give`), and it slides toward the ball ZONE_SHIFT of the way, by the help
    call as a man defender's sag is (HELP_DEPTH): load shifts harder to the ball, stay home
    holds the shooters. The back line slides only across. How soon he shifts is his read of
    the ball (`zone_read`, by his awareness), not how far: an aware man shifting farther
    than the zone does ran his backfill past HELP_BUDGET."""
    rim = state.basket
    number = {d.id: int(d.id.split("-")[1]) for d in defenders}
    pressed = {d.id: zone_spot(rim, *zone_reach(number[d.id], zone_give(state, d, None)))
               for d in defenders}
    areas = zone_areas(state, pressed)
    shift = ZONE_SHIFT * HELP_DEPTH[state.calls.help(state.offense.opponent)]
    targets = {}
    for d in defenders:
        home = pressed[d.id]
        if d.id in areas:
            home = zone_spot(rim, *zone_reach(number[d.id], zone_give(state, d, areas[d.id])))
        spot = _toward(home, balls[d.id], shift)
        targets[d.id] = Point(home.x, spot.y) if number[d.id] in ZONE_BACK_LINE else spot
    return targets


def zone_home(state: GameState, defenders: tuple[Player, ...], ball: Point) -> dict[str, Point]:
    """Each zone defender's spot with the ball at `ball` (`_zone_spots`), before anyone
    steps out to it (`zone_2_3_targets`)."""
    return _zone_spots(state, defenders, {d.id: ball for d in defenders})


def zone_ball(state: GameState, at: Point) -> Point:
    """The ball at `at` as the zone plays it: no farther out than ZONE_PICKUP_DEPTH."""
    return no_deeper(at, state.basket, ZONE_PICKUP_DEPTH)


def zone_read(state: GameState, d: Player) -> Point:
    """The ball as `d` plays it (`zone_ball`): in a man's hands, where he reads that man
    (`read_point`: an aware one where he is going, an unaware one where he was)."""
    ball = state.ball
    at = read_point(state, d, state.player(ball.holder)) if isinstance(ball, BallHeld) \
        else ball_position(state)
    return zone_ball(state, at)


def zone_on_ball(state: GameState, defenders: tuple[Player, ...], at: Point) -> str:
    """Who steps out to the ball at `at`: the defender whose spot is nearest it, not held
    on a screen (`zone_2_3_targets`)."""
    ball = zone_ball(state, at)
    targets = zone_home(state, defenders, ball)
    free = [d.id for d in defenders if d.held_until <= state.tick] or list(targets)
    return min(free, key=lambda pid: targets[pid].distance_to(ball))


def zone_2_3_targets(state: GameState, defenders: tuple[Player, ...]) -> dict[str, Point]:
    """Shift every spot toward the ball where each defender reads it (`zone_read`,
    `_zone_spots`; spec, 2027-01-01: user, "fix it", the zone read no call and no rating):
    the guards in depth and width, the back line (ZONE_BACK_LINE) only across, so it stays
    at the rim with the ball up top and, with it on a wing, the centre slides to the ball-side block and the
    back-side forward to the rim (user log spacing.jsonl, 2026-12-21: sliding in depth too
    drew the back line to the free-throw line and emptied the rim). The defender nearest
    the ball steps out onto it (a forward, to the corner or short corner), unless he is
    held on a screen: then the next nearest does, so a screened zone still meets the ball.
    A ball beyond ZONE_PICKUP_DEPTH counts as being there: the zone waits for it rather
    than picking it up full court (only a press does that, sim/transition.py).

    A zone defender closing out on a catch (sim/closeout.py: the one who steps out to the
    ball where it is caught) reads it as a man defender does (spec, 2026-12-31: user, "yes,
    zone and low man close out by the same read"): once he has read it he is the one on
    the ball, stopping short or flying (`short_spot`, `fly_spot`)."""
    ball = zone_ball(state, ball_position(state))
    balls = {d.id: zone_read(state, d) for d in defenders}
    targets = _zone_spots(state, defenders, balls)
    closer = next((d for d in defenders if d.closing is not None and d.closeout in (SHORT, FLY)
                   and d.closing[0] == ball_man(state)), None)
    if closer is not None:
        man = state.player(closer.closing[0])
        at = catch_point(state, man)
        turn = -CLOSEOUT_ANGLE * help_side(state, closer, man)
        targets[closer.id] = (short_spot(state, closer, man, at, turn) if closer.closeout == SHORT
                              else fly_spot(state, closer, man, at, turn))
        return targets
    free = [d.id for d in defenders if d.held_until <= state.tick] or list(targets)
    on_ball = min(free, key=lambda pid: targets[pid].distance_to(ball))
    d = state.player(on_ball)
    targets[on_ball] = goal_side(balls[on_ball], state.basket,
                                 guard_distance(defender_pressure(state, d)))
    return targets


def ball_man(state: GameState) -> str | None:
    """The man with the ball or the man it is thrown to."""
    ball = state.ball
    if isinstance(ball, BallHeld):
        return ball.holder
    if isinstance(ball, BallInFlight):
        return ball.receiver
    return None


SchemeTargets = Callable[[GameState, tuple[Player, ...]], dict[str, Point]]
SCHEMES: dict[Scheme, SchemeTargets] = {Scheme.MAN: man_targets, Scheme.ZONE_2_3: zone_2_3_targets}


def apply_defense_call(state: GameState, cmd: SetDefense) -> tuple[GameState, Event]:
    state = replace(state, calls=state.calls.set(cmd.team, cmd.scheme))
    return state, DefenseSet(state.tick, str(cmd.team), str(cmd.scheme))


def _holds(state: GameState, man: Player) -> bool:
    return isinstance(state.ball, BallHeld) and state.ball.holder == man.id


def denied(state: GameState, team: Team) -> str | None:
    """The id of the opponent `team` denies (its deny call), or None."""
    slot = state.calls.deny(team)
    return None if slot is None else f"{team.opponent}-{slot}"


def apply_deny_call(state: GameState, cmd: SetDeny) -> tuple[GameState, Event]:
    state = replace(state, calls=state.calls.set_deny(cmd.team, cmd.slot))
    return state, DenySet(state.tick, str(cmd.team), cmd.slot)


def apply_pressure_call(state: GameState, cmd: SetPressure) -> tuple[GameState, Event]:
    state = replace(state, calls=state.calls.set_pressure(cmd.team, cmd.pressure))
    return state, PressureSet(state.tick, str(cmd.team), str(cmd.pressure))


def apply_coverage_call(state: GameState, cmd: SetCoverage) -> tuple[GameState, Event]:
    state = replace(state, calls=state.calls.set_coverage(cmd.team, cmd.coverage))
    return state, CoverageSet(state.tick, str(cmd.team), str(cmd.coverage))


def update_defense_targets(state: GameState) -> GameState:
    """Set each defender's target from its team's current call."""
    defending = state.offense.opponent
    targets = SCHEMES[state.calls[defending]](state, state.team(defending))
    players = tuple(replace(p, target=targets[p.id]) if p.id in targets else p
                    for p in state.players)
    return replace(state, players=players)
