"""The catch and the gather: a shot off a catch goes up only once the shooter has gathered.

On the catch (`ready_up`) the receiver is shot-ready or not: feet and hands set for the ball
before it arrives. The odds are READY_SHARE for an average player and rise with the
skill of the shot he catches it for (ZONE_SKILL: a three for a man behind the arc) and
with his confidence, READY_K on the log-odds per rating each. A ready catch gathers in
READY_GATHER, an unready one in UNREADY_GATHER, from the catch.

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
from rogue_ball.sim.profile import AVERAGE
from rogue_ball.sim.shooting import (
    SHORT_WITHIN,
    ZONE_SKILL,
    launch_shot,
    zone_of,
)
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

READY_SHARE = 0.6  # placeholder: share of catches an average player is shot-ready for
READY_K = 2.0  # log-odds per rating, skill and confidence each: 0.31 worst .. 0.84 best
READY_GATHER = 0.4  # placeholder seconds, catch to release, ready (NBA catch-and-shoot ~0.4-0.6)
UNREADY_GATHER = 0.8  # placeholder seconds, catch to release, feet and hands to set
STEP_OUT_PACE = 0.5  # placeholder: share of top speed he steps out from behind the board at
STRIDE_SPEED = 5.0  # placeholder ft/s toward the rim: caught going at it this fast, he finishes in stride


def ready_odds(state: GameState, receiver_id: str) -> float:
    """Chance `receiver_id`, catching it where he stands, is shot-ready."""
    profile = state.player(receiver_id).profile
    skill = getattr(profile, ZONE_SKILL[zone_of(state, receiver_id)[0]])
    logit = (math.log(READY_SHARE / (1.0 - READY_SHARE))
             + READY_K * (skill - AVERAGE) + READY_K * (profile.confidence - AVERAGE))
    return 1.0 / (1.0 + math.exp(-logit))


def gather_seconds(ready: bool) -> float:
    return READY_GATHER if ready else UNREADY_GATHER


def expected_gather(state: GameState, receiver_id: str) -> float:
    """Seconds from the catch to the release, on average, for `receiver_id` caught where
    he stands: what a passer can count on."""
    p = ready_odds(state, receiver_id)
    return p * READY_GATHER + (1.0 - p) * UNREADY_GATHER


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


def ready_up(state: GameState, rng: random.Random) -> GameState:
    """On the tick of a catch: roll whether he caught it shot-ready. A man who reached back
    for a ball behind his run (sim/passing.py) is not."""
    ball = state.ball
    if not (isinstance(ball, BallHeld) and ball.caught == state.tick):
        return state
    ready = rng.random() < ready_odds(state, ball.holder) and not ball.reached_back
    return replace(state, ball=replace(ball, ready=ready))


def gathering_left(state: GameState, tick_hz: int) -> float:
    """Seconds the holder still needs before a shot can go up (0 when gathered)."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.caught is None:
        return 0.0
    done = ball.caught + math.ceil(gather_seconds(ball.ready) * tick_hz)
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
