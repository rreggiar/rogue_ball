"""The catch and the gather: a shot off a catch goes up only once the shooter has gathered.

On the catch (`ready_up`) his body sets how long until his shot can go up (`gather_time`):
first he squares his hips to the rim (`turn_seconds`: from the way they face at the catch,
at HIP_TURN of his hip turn rate, sim/hips.py and sim/stance.py) and sheds the speed that
is not carrying him into his shot (`brake_seconds`: what is not toward the rim, at his
acceleration; a man who reached back for a ball behind his run sheds it all), the two
together, in the same steps; then the release itself (`release_seconds`): RELEASE for an
average shooter, quicker for a better one at the shot he catches it for (ZONE_SKILL: a
three for a man behind the arc), RELEASE_K. A man who arrived on his spot, stopped and
square, releases at once; one still running to it when the ball comes, or caught with
his back to the rim, takes the time his body needs, and the closeout runs meanwhile. He
caught it shot-ready (`BallHeld.ready`) when setting his feet and hips takes him no longer
than the release itself: he was squared up for it, and read the floor while it was in the
air (sim/autopilot.py `Reader`).

A Shoot inside the gather is not refused: he is committed (`gather_shot`). His dribble is
gone, he brakes to a stop where his momentum lets him (`Player.pull_up`; sim/movement.py),
and the shot is released when the gather is done (`release`), against the
defense as it is then: a closeout that runs while he gathers is in the contest. A man who
caught it going at the rim inside SHORT_WITHIN (a cutter, a roller) does not stand: he
gathers in his steps to the rim, as a layup is taken (`in_stride`), and releases where
they take him (`stride_spot`), so the defender running with him does not catch up to a man
pulling up. A jumper released before he has come to rest is a shot on the move
(sim/shooting.py `moving_factor`). Same rule for both teams: a human pressing shoot on the
catch waits for the gather like the computer.
Only a catch off a pass gathers; a holder who has had the ball past his gather, a
rebounder or a man off the dribble, shoots at once.

No shot goes up from behind the backboard's plane. A Shoot there (a board that came down
under the rim, a handler run along the baseline) is not refused: he steps out to a foot in
front of the plane (`step_out_spot`), at STEP_OUT_PACE of his top speed, and goes up from
there, a reverse under the rim."""

import logging
import math
import random

from rogue_ball import court
from rogue_ball.court import Point, behind_backboard
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.driving import CUT_STOP
from rogue_ball.sim.events import CommandRejected, Event
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.hips import HIP_TURN
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.shooting import (
    SHORT_WITHIN,
    ZONE_SKILL,
    launch_shot,
    zone_at,
)
from rogue_ball.sim.stance import hip_turn_rate
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

RELEASE = 0.27  # placeholder seconds, set to release, average shooter (fit: the mean gather stays 0.56 s)
RELEASE_K = 0.5  # per rating of the shot's skill: x0.78 (best) .. x1.28 (worst) of RELEASE
STEP_OUT_PACE = 0.5  # placeholder: share of top speed he steps out from behind the board at
STRIDE_SPEED = 5.0  # placeholder ft/s toward the rim: caught going at it this fast, he finishes in stride


def release_seconds(state: GameState, player: Player) -> float:
    """Seconds from set to release: RELEASE, tilted by his skill at the shot from where
    he stands (RELEASE_K)."""
    skill = getattr(player.profile, ZONE_SKILL[zone_at(player.position, state.basket)[0]])
    return RELEASE * tilt(skill, -RELEASE_K)


def turn_seconds(state: GameState, player: Player) -> float:
    """Seconds to square his hips to the rim from the way they face now (sim/hips.py)."""
    to_rim = player.position.angle_to(state.basket)
    off = abs(wrap_angle(to_rim - player.squared))
    return off / (HIP_TURN * hip_turn_rate(player, to_rim))


def brake_seconds(state: GameState, player: Player, reached_back: bool = False) -> float:
    """Seconds to shed the speed not carrying him into his shot: all but his run at the
    rim, at his acceleration; all of it if he reached back for the ball."""
    into = 0.0 if reached_back else max(0.0, _toward_rim(state, player))
    a = player.position.angle_to(state.basket)
    off = math.hypot(player.velocity.x - into * math.cos(a), player.velocity.y - into * math.sin(a))
    return off / player.acceleration


def set_seconds(state: GameState, player: Player, reached_back: bool = False) -> float:
    """Seconds to set his feet and hips for the shot: the turn and the braking, together."""
    return max(turn_seconds(state, player), brake_seconds(state, player, reached_back))


def gather_time(state: GameState, player: Player, reached_back: bool = False) -> float:
    """Seconds from a catch to the release for `player` as his body is now: set, then
    release (module docstring)."""
    return set_seconds(state, player, reached_back) + release_seconds(state, player)


def expected_gather(state: GameState, receiver_id: str) -> float:
    """Seconds from the catch to the release for `receiver_id` caught as he is now, where
    he stands: what a passer can count on."""
    return gather_time(state, state.player(receiver_id))


def _toward_rim(state: GameState, player: Player) -> float:
    """His speed toward the rim, ft/s."""
    a = player.position.angle_to(state.basket)
    return player.velocity.x * math.cos(a) + player.velocity.y * math.sin(a)


def in_stride(state: GameState, player: Player) -> bool:
    """Inside SHORT_WITHIN and going at the rim at STRIDE_SPEED or faster: a shot he gathers
    now is a layup or floater taken in his steps to the rim, not a set shot."""
    return (player.position.distance_to(state.basket) < SHORT_WITHIN
            and _toward_rim(state, player) >= STRIDE_SPEED)


def stride_spot(state: GameState, player: Player, time: float) -> Point:
    """Where a shot gathered in stride for `time` seconds goes up: his speed toward the rim
    for the gather, stopping CUT_STOP off it."""
    rim = state.basket
    run = min(_toward_rim(state, player) * time,
              max(0.0, player.position.distance_to(rim) - CUT_STOP))
    a = player.position.angle_to(rim)
    return Point(player.position.x + run * math.cos(a), player.position.y + run * math.sin(a))


def ready_up(state: GameState) -> GameState:
    """On the tick of a catch: his gather from his body as it is (`gather_time`), and
    whether he was set for it (shot-ready: setting takes no longer than his release). A man who reached back for a ball behind his
    run (sim/passing.py) sheds all his speed."""
    ball = state.ball
    if not (isinstance(ball, BallHeld) and ball.caught == state.tick):
        return state
    receiver = state.player(ball.holder)
    setting = set_seconds(state, receiver, ball.reached_back)
    shot = release_seconds(state, receiver)
    log.debug("tick %d %s catches: set %.2f s, release %.2f s", state.tick, ball.holder, setting, shot)
    return replace(state, ball=replace(ball, gather=setting + shot, ready=setting <= shot))


def gathering_left(state: GameState, tick_hz: int) -> float:
    """Seconds the holder still needs before a shot can go up (0 when gathered). A gather
    not yet taken at the catch (`ready_up`) is his body's as it is now."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.caught is None:
        return 0.0
    gather = ball.gather
    if gather is None:
        gather = gather_time(state, state.player(ball.holder), ball.reached_back)
    done = ball.caught + math.ceil(gather * tick_hz)
    return max(0, done - state.tick) / tick_hz


def step_out_spot(at: Point, rim: Point) -> Point:
    """A foot in front of `rim`'s backboard plane, level with `at`."""
    front = court.BACKBOARD_FROM_BASELINE + court.FOOT * 2
    return Point(front if rim.x < court.HALF_LENGTH else court.LENGTH - front, at.y)


def step_out_seconds(shooter: Player, spot: Point, left: float) -> float:
    """Seconds until a man behind the board can go up from `spot`: the step out, or what is
    left of his gather if that is longer."""
    return max(left, shooter.position.distance_to(spot) / (STEP_OUT_PACE * shooter.max_speed))


def step_out(state: GameState, shooter: Player, left: float, tick_hz: int) -> GameState:
    """Committed to shoot from behind the board: he steps out in front of it and goes up
    once there (and gathered)."""
    spot = step_out_spot(shooter.position, state.basket)
    time = step_out_seconds(shooter, spot, left)
    log.debug("tick %d %s steps out from behind the board to shoot", state.tick, shooter.id)
    stepping = replace(shooter, target=spot, route=())
    players = tuple(stepping if p.id == shooter.id else p for p in state.players)
    return replace(state, players=players, ball=replace(
        state.ball, picked_up=True, shot_at=state.tick + math.ceil(time * tick_hz), stride=True))


def gather_shot(state: GameState, cmd: Shoot, rng: random.Random,
                tick_hz: int) -> tuple[GameState, list[Event]]:
    """A Shoot: at once if gathered, else committed to go up when he is."""
    ball = state.ball
    if isinstance(ball, BallHeld) and ball.holder == cmd.shooter and ball.shot_at is not None:
        return state, [CommandRejected(state.tick, repr(cmd), "already gathering to shoot")]
    if isinstance(ball, BallHeld) and ball.holder == cmd.shooter \
            and behind_backboard(state.player(cmd.shooter).position, state.basket):
        return step_out(state, state.player(cmd.shooter), gathering_left(state, tick_hz),
                        tick_hz), []
    left = gathering_left(state, tick_hz) if isinstance(ball, BallHeld) and ball.holder == cmd.shooter else 0.0
    if left <= 0.0:
        return launch_shot(state, cmd, rng, tick_hz)
    shooter = state.player(cmd.shooter)
    spot = stride_spot(state, shooter, left)
    v = shooter.velocity
    drift = Point(shooter.position.x + v.x * left, shooter.position.y + v.y * left)
    # he gathers in stride, unless his run would carry him behind the board: he stops
    stride = in_stride(state, shooter) and not any(
        behind_backboard(at, state.basket) for at in (spot, drift))
    if stride:
        gathering = replace(shooter, target=spot, route=())
    else:
        gathering = replace(shooter, target=shooter.pull_up, route=())
    players = tuple(gathering if p.id == shooter.id else p for p in state.players)
    shot_at = state.tick + round(left * tick_hz)
    return replace(state, players=players, ball=replace(ball, picked_up=True, shot_at=shot_at,
                                                        stride=stride)), []


def release(state: GameState, rng: random.Random, tick_hz: int) -> tuple[GameState, list[Event]]:
    """A gathered shot goes up on its tick, unless his momentum carried him behind the
    board while he gathered: then nothing goes up, and he holds the ball (picked up). A man
    still stepping out in front of the board goes up once he is there."""
    ball = state.ball
    if isinstance(ball, BallHeld) and ball.shot_at is not None and state.tick >= ball.shot_at \
            and ball.stride and behind_backboard(state.player(ball.holder).position, state.basket) \
            and not behind_backboard(state.player(ball.holder).target, state.basket):
        return replace(state, ball=replace(ball, shot_at=state.tick + 1)), []
    if isinstance(ball, BallHeld) and ball.shot_at is not None and state.tick >= ball.shot_at \
            and behind_backboard(state.player(ball.holder).position, state.basket):
        log.debug("tick %d %s drifted behind the board gathering: no shot", state.tick, ball.holder)
        return replace(state, ball=replace(ball, shot_at=None)), []
    if isinstance(ball, BallHeld) and ball.shot_at is not None and state.tick >= ball.shot_at:
        return launch_shot(replace(state, ball=replace(ball, shot_at=None)),
                           Shoot(ball.holder), rng, tick_hz)
    return state, []
