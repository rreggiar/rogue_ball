"""Attacking the rim with or without the ball.

Drive: the ball-handler's target becomes a spot at the rim; finishing is a separate
`Shoot` decision. Out of a face-up (standing, his man set in front of him within REACH:
`faced_up`) the first step is a move, a jab or a rip through sized up (sim/onball.py `point`):
the first duel goes to his handle against the defender's on-ball D. With a ball screen set
for him that he has not yet come level with (sim/screens.py `set_ball_screen`), a drive
comes off it: through `off_the_hip` (tight or wide by his feel), then on at the rim. That
is how he uses a screen: when he chooses to (the user's key, or the autopilot). A drive
before the screen is set rejects it, and so, with free control, does a steer away. With no
screen and a defender in front of him off his line to the rim (a closeout on an angle), his
first step goes by that man's open shoulder, then downhill (`open_shoulder`). Steer: free control; the handler runs where the user points him, to the lines (or, pointed
at the rim, on a drive: the same target, so help reads it as one). Pull back: the opposite, PULL_BACK feet straight away from the rim (kept
in bounds and in the frontcourt), to make space; the on-ball duel can still strip him on
the way but neither holds nor beats him (sim/onball.py). Cut: an off-ball player runs to a spot beside the rim and, on arrival,
back to where he started. Both use the normal steering; defenders react through their
scheme (and, in man, through what they can see).
"""

import logging
import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import Cut, Drive, PullBack, Steer
from rogue_ball.sim.events import (
    CommandRejected,
    CutStarted,
    DriveStarted,
    Event,
    PullBackStarted,
    Steered,
)
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.onball import ON_THE_MOVE, REACH, point
from rogue_ball.sim.screens import iced, off_the_hip, set_ball_screen
from rogue_ball.sim.spacing import come_back, cut_through, home_spot
from rogue_ball.sim.state import BallHeld, BallOut, GameState, Player

log = logging.getLogger(__name__)

DRIVE_STOP = 3.0  # feet from the rim, on the side the driver comes from
CUT_STOP = 4.0  # feet from the rim, on the side the cutter comes from
PULL_BACK = 8.0  # feet a pull back retreats
INSIDE_LINES = 1.0  # feet a pull back stops short of a sideline, baseline or half court
DRIVE_CONE = 20.0  # degrees: steered this close to straight at the rim, he is driving
RESTEER = 0.5  # feet: a steer that moves the target less than this is no new event
SHOULDER_RANGE = 10.0  # feet: a defender in front of the driver this near shapes his first step
SQUARE = math.radians(10.0)  # a defender this near the driver's line to the rim is square: straight
SHOULDER_TURN = math.radians(35.0)  # placeholder: the first step off the line, by the open shoulder
SHOULDER_STEP = 6.0  # placeholder feet: that first step, before he turns down at the rim


def short_of(start: Point, to: Point, by: float) -> Point:
    """`by` feet from `to`, on the side `start` comes from."""
    a = to.angle_to(start)
    return Point(to.x + by * math.cos(a), to.y + by * math.sin(a))


def drive_target(start: Point, rim: Point, stop: float = DRIVE_STOP) -> Point:
    """`stop` feet from `rim` on the side `start` comes from, but never behind its
    backboard: coming from along the baseline, the stop swings forward to a foot in front
    of the plane, so the finish goes up from the front."""
    out = 0.0 if rim.x < court.HALF_LENGTH else math.pi  # the court's way out from the rim
    a = wrap_angle(rim.angle_to(start) - out)
    front = court.from_baseline(rim, rim) - court.BACKBOARD_FROM_BASELINE - court.FOOT
    widest = math.acos(max(-1.0, -front / stop))
    a = out + math.copysign(min(abs(a), widest), a)
    return Point(rim.x + stop * math.cos(a), rim.y + stop * math.sin(a))


def faced_up(state: GameState, holder: Player) -> bool:
    """He stands with the ball, his man in front of him: goal side within REACH, not
    frozen. A drive from here starts with a move on that man."""
    speed = math.hypot(holder.velocity.x, holder.velocity.y)
    if speed >= ON_THE_MOVE:
        return False
    rim = state.basket
    return any(d.position.distance_to(holder.position) <= REACH
               and d.position.distance_to(rim) < holder.position.distance_to(rim)
               and d.held_until <= state.tick
               for d in state.team(holder.team.opponent))


def launch_drive(state: GameState, cmd: Drive) -> tuple[GameState, Event]:
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player):
        return state, CommandRejected(state.tick, repr(cmd), "driver does not hold the ball")
    if state.ball.picked_up:
        return state, CommandRejected(state.tick, repr(cmd), "he has picked up his dribble")
    driver = state.player(cmd.player)
    screener = set_ball_screen(state, driver)
    # posting, he backs straight in: going round his man is the drop step (sim/post.py)
    shoulder = open_shoulder(state, driver) if screener is None and not driver.posting else None
    if screener is not None and iced(state, driver, screener):
        log.debug("tick %d %s is iced off %s's screen", state.tick, driver.id, screener.id)
        screener = None  # his man is top side: he goes away from it, at the dropped big
    if shoulder is not None:  # by his man's open shoulder, then downhill
        target, route = shoulder, (drive_target(shoulder, state.basket),)
    elif screener is None:
        target, route = drive_target(driver.position, state.basket), ()
    else:  # off his screener's hip, then downhill
        hip = off_the_hip(state, driver, screener)
        target, route = hip, (drive_target(hip, state.basket),)
        log.debug("tick %d %s drives off %s's screen", state.tick, driver.id, screener.id)
    pointed = replace(point(driver, target, state.tick), route=route)
    if faced_up(state, driver):
        pointed = replace(pointed, moved_at=state.tick)
    players = tuple(pointed if p.id == driver.id else p for p in state.players)
    event = DriveStarted(state.tick, driver.id, round(target.x, 2), round(target.y, 2))
    return replace(state, players=players), event


def open_shoulder(state: GameState, driver: Player) -> Point | None:
    """The drive's first step past a defender in front of him (goal side, within
    SHOULDER_RANGE) who is off his line to the rim: SHOULDER_STEP feet turned SHOULDER_TURN
    off it, by the shoulder the defender is not on, kept inside the lines. None with no
    such defender, or one square (within SQUARE of the line): the drive goes straight. A
    closeout on an angle (sim/defense.py `closeout_spot`) runs him this way, at the help."""
    rim = state.basket
    on_a_drive = bool(driver.route) and driver.route[-1].distance_to(rim) <= DRIVE_STOP + 0.5
    if on_a_drive or driver.position.distance_to(rim) <= DRIVE_STOP + SHOULDER_STEP:
        return None  # already past that first step, or too close in for one
    to_rim = driver.position.angle_to(rim)
    near = [d for d in state.team(driver.team.opponent)
            if d.position.distance_to(driver.position) <= SHOULDER_RANGE
            and d.position.distance_to(rim) < driver.position.distance_to(rim)]
    if not near:
        return None
    man = min(near, key=lambda d: d.position.distance_to(driver.position))
    off = wrap_angle(driver.position.angle_to(man.position) - to_rim)
    if abs(off) < SQUARE:
        return None
    a = to_rim - math.copysign(SHOULDER_TURN, off)
    step = Point(driver.position.x + SHOULDER_STEP * math.cos(a),
                 driver.position.y + SHOULDER_STEP * math.sin(a))
    step = court.keep_inside(step, INSIDE_LINES)
    return None if court.behind_backboard(step, rim) else step


def pull_back_target(start: Point, rim: Point, feet: float = PULL_BACK) -> Point:
    """`feet` further from `rim` along the line from it through `start`, kept in bounds
    and on `rim`'s half of the floor."""
    a = rim.angle_to(start)
    x = start.x + feet * math.cos(a)
    y = start.y + feet * math.sin(a)
    if rim.x < court.HALF_LENGTH:
        x = min(max(x, INSIDE_LINES), court.HALF_LENGTH - INSIDE_LINES)
    else:
        x = min(max(x, court.HALF_LENGTH + INSIDE_LINES), court.LENGTH - INSIDE_LINES)
    return Point(x, min(max(y, INSIDE_LINES), court.WIDTH - INSIDE_LINES))


def launch_pull_back(state: GameState, cmd: PullBack) -> tuple[GameState, Event]:
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player):
        return state, CommandRejected(state.tick, repr(cmd), "only the ball-handler pulls back")
    if state.ball.picked_up:
        return state, CommandRejected(state.tick, repr(cmd), "he has picked up his dribble")
    handler = state.player(cmd.player)
    target = pull_back_target(handler.position, state.basket)
    players = tuple(replace(p, target=target, route=()) if p.id == handler.id else p
                    for p in state.players)
    event = PullBackStarted(state.tick, handler.id, round(target.x, 2), round(target.y, 2))
    return replace(state, players=players), event


def steer_target(start: Point, dx: float, dy: float, rim: Point) -> Point:
    """Where a handler pointed (dx, dy) from `start` runs: the drive's stop if he is pointed
    within DRIVE_CONE of the rim, else as far as the lines (INSIDE_LINES short of them). Under
    the rim (within the lane's width) he stops a foot in front of the backboard's plane
    rather than running on behind it, where no shot goes up."""
    norm = math.hypot(dx, dy)
    if norm == 0.0:
        return start
    ux, uy = dx / norm, dy / norm
    to_rim = start.angle_to(rim)
    off = math.degrees(abs(math.atan2(math.sin(math.atan2(uy, ux) - to_rim),
                                      math.cos(math.atan2(uy, ux) - to_rim))))
    if off <= DRIVE_CONE:
        return drive_target(start, rim)
    lo_x, hi_x = INSIDE_LINES, court.LENGTH - INSIDE_LINES
    lo_y, hi_y = INSIDE_LINES, court.WIDTH - INSIDE_LINES
    reach = min(((hi_x - start.x) / ux if ux > 0 else (lo_x - start.x) / ux if ux < 0 else math.inf),
                ((hi_y - start.y) / uy if uy > 0 else (lo_y - start.y) / uy if uy < 0 else math.inf))
    reach = max(reach, 0.0)
    end = Point(start.x + reach * ux, start.y + reach * uy)
    if court.behind_backboard(end, rim) and not court.behind_backboard(start, rim) \
            and abs(end.y - rim.y) <= court.LANE_WIDTH / 2:
        front = court.BACKBOARD_FROM_BASELINE + court.FOOT * 2
        reach = max(0.0, court.from_baseline(start, rim) - front) / abs(ux)
        end = Point(start.x + reach * ux, start.y + reach * uy)
    return end


def stop_or_steer(p: Player, cmd: Steer, rim: Point) -> Point:
    """Where a Steer sends him: a stop (0, 0) pulls him up (`Player.pull_up`), not back to
    the spot he was on when it came; a direction runs him as `steer_target` says."""
    if (cmd.dx, cmd.dy) == (0.0, 0.0):
        return p.pull_up
    return steer_target(p.position, cmd.dx, cmd.dy, rim)


def pulling_up(p: Player, stop: Point) -> bool:
    """`p` is already stopping no farther on than `stop`, a fresh pull-up: re-sent each
    tick, a stop would put his target a braking distance ahead every tick, and arrive
    steering would hold his speed for it rather than brake."""
    return p.position.distance_to(p.target) <= p.position.distance_to(stop) + RESTEER


def launch_steer(state: GameState, cmd: Steer) -> tuple[GameState, Event | None]:
    if isinstance(state.ball, BallOut) and state.ball.receiver == cmd.player:
        return steer_receiver(state, cmd)
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player):
        return state, CommandRejected(state.tick, repr(cmd), "only the ball-handler is steered")
    if state.ball.picked_up:
        return state, CommandRejected(state.tick, repr(cmd), "he has picked up his dribble")
    handler = state.player(cmd.player)
    target = stop_or_steer(handler, cmd, state.basket)
    if target.distance_to(handler.target) < RESTEER and not handler.route:
        return state, None  # still running where he was pointed
    if (cmd.dx, cmd.dy) == (0.0, 0.0) and not handler.route and pulling_up(handler, target):
        return state, None  # a stop held: he is pulling up already
    pointed = replace(point(handler, target, state.tick), route=())
    players = tuple(pointed if p.id == handler.id else p for p in state.players)
    event = Steered(state.tick, handler.id, round(target.x, 2), round(target.y, 2))
    return replace(state, players=players), event


def steer_receiver(state: GameState, cmd: Steer) -> tuple[GameState, Event | None]:
    """The inbound's receiver, steered to get open before the throw (user, 2026-12-23:
    "steering should be enabled on inbounds to the designated receiver"). He runs where
    pointed, as a handler does, without the ball's moves; the throw meets him there."""
    ball = state.ball
    receiver = state.player(cmd.player)
    target = stop_or_steer(receiver, cmd, state.basket)
    if ball.steered and target.distance_to(receiver.target) < RESTEER:
        return state, None  # still running where he was pointed
    pointed = replace(receiver, target=target, route=())
    players = tuple(pointed if p.id == receiver.id else p for p in state.players)
    event = Steered(state.tick, receiver.id, round(target.x, 2), round(target.y, 2))
    return replace(state, players=players, ball=replace(ball, steered=True)), event


def _reject_cut(state: GameState, cmd: Cut) -> str | None:
    if cmd.player not in {p.id for p in state.players}:
        return "unknown player"
    if state.player(cmd.player).team is not state.offense:
        return "cutter is not on offense"
    if isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player:
        return "ball-handler cannot cut; drive instead"
    return None


def launch_cut(state: GameState, cmd: Cut) -> tuple[GameState, Event]:
    reason = _reject_cut(state, cmd)
    if reason is not None:
        return state, CommandRejected(state.tick, repr(cmd), reason)
    cutter = state.player(cmd.player)
    left = home_spot(state, cutter.route[-1] if cutter.route else cutter.position)
    exit_to, moves = (cut_through(state, cutter, left) if cmd.through
                      else (come_back(state, cutter, left), {}))
    spot = drive_target(cutter.position, state.basket, CUT_STOP)
    players = tuple(replace(p, target=spot, route=(exit_to,)) if p.id == cutter.id
                    else replace(p, target=moves[p.id]) if p.id in moves else p
                    for p in state.players)
    log.debug("%s cuts%s, out to (%.1f, %.1f); fill %s", cutter.id, " through" if cmd.through else "",
              exit_to.x, exit_to.y, moves)
    return replace(state, players=players), CutStarted(state.tick, cutter.id, cmd.through)
