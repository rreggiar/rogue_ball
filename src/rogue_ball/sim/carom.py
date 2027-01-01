"""A miss comes off the rim: a shot or a free throw that did not go in becomes a loose ball
on its path (sim/ball_path.py `off_the_rim`).

Its `end` and `arrival_tick` are where and when an average man could first take it: off
the rim for good and out of the cylinder over it (`BallPath.playable`), his reaction time
(sim/reaction.py) after it came off to read it, and within his reach on a jump
(CATCH_HEIGHT): what the crashers read and the box-outs hold for (sim/rebounding.py,
sim/boxout.py). It moves on along its path after that, until someone gets it or it touches
the floor out of bounds. A miss that goes out before it comes down that low has its end
where it goes out.

A blocked shot (`swatted`) is the same: a loose ball on its path off the blocker's hand
(ball_path.off_the_block), taken the same way.

A strip (`knocked_loose`) too: the ball knocked from the handler's hands
(ball_path.off_the_strip), loose on its path until somebody gets it. It is a race for a
ball on the floor (BallLoose.race), and who gets it decides what it was (sim/rebounding.py):
the defense, a steal; the offense, it kept it. A tipped pass (`tipped`) is the same race,
on its path off the defender's hand (ball_path.off_the_hand).

Its own module because shooting and the free throws make it and rebounding reads it."""

import random

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.ball_path import (
    BALL_RADIUS,
    CATCH_HEIGHT,
    BallPath,
    off_the_block,
    off_the_hand,
    off_the_rim,
    off_the_strip,
)
from rogue_ball.sim.events import Event, KnockedLoose, PassDeflected
from rogue_ball.sim.reaction import REACT_TIME
from rogue_ball.sim.state import BallFreeThrow, BallLoose, BallShot, GameState, ball_position

COMES_DOWN_WITHIN = 6.0  # seconds of path searched for where it comes down


def comes_down(path: BallPath) -> tuple[int, Point]:
    """(ticks after it comes off, where): the first tick an average man could take it
    (module notes), or the tick it goes out."""
    last = round(COMES_DOWN_WITHIN * path.hz)
    if path.out is not None:
        last = min(last, round(path.out * path.hz))
    for k in range(1, last + 1):
        t = k / path.hz
        read = t >= path.clear + REACT_TIME
        if read and path.playable(t) and path.height(t) - BALL_RADIUS <= CATCH_HEIGHT:
            return k, path.point(t)
    return max(1, last), path.point(last / path.hz)


def carom(state: GameState, shot: BallShot | BallFreeThrow, rng: random.Random,
          tick_hz: int, jumper: float = 1.0) -> BallLoose:
    """The loose ball off a missed shot or free throw, coming off the rim this tick. `jumper`:
    how much of the shot was a jumper rather than a finish (shooting.jumper_share), which
    sets how it came to the rim (ball_path.ARRIVALS); a free throw is a jumper."""
    rim = shot.end
    path = replace(off_the_rim(shot.start, rim, rng, jumper), hz=tick_hz)
    down, end = comes_down(path)
    return BallLoose(rim, end, state.tick, state.tick + down, shot.shooter,
                     shot.start.distance_to(rim), free_throw=isinstance(shot, BallFreeThrow),
                     dunk=isinstance(shot, BallShot) and shot.dunk, path=path)


def swatted(shooter: Point, blocker: Point, rim: Point, reach: float, jumper: float,
            rng: random.Random, tick_hz: int,
            release: float | None = None) -> tuple[BallPath, int, Point]:
    """A shot from `shooter` blocked by a man at `blocker` (`reach`, `jumper`, `release`: see
    ball_path.off_the_block): its path, and when (ticks after the block) and where an
    average man could first take it (`comes_down`)."""
    path = replace(off_the_block(shooter, rim, blocker, reach, jumper, rng, release), hz=tick_hz)
    down, end = comes_down(path)
    return path, down, end


def knocked_loose(state: GameState, holder: str, stripper: str,
                  rng: random.Random) -> tuple[GameState, list[Event]]:
    """`stripper` knocks the ball from `holder`'s hands: it is loose on its path from his
    hip, clear of every hand at once: each man may take it once he has read it
    (sim/miss_read.py, sim/rebounding.py `reads_it`). The holder's run stops where he lost
    it; the race for it is sim/rebounding.py's."""
    at = state.player(holder).position
    path = off_the_strip(at, state.player(stripper).position, state.basket, 0.0, rng)
    down, end = comes_down(path)
    ball = BallLoose(at, end, state.tick, state.tick + down, path=path, stripped_by=stripper,
                     stripped_from=holder)
    players = tuple(replace(p, target=p.position, route=()) if p.id == holder else p
                    for p in state.players)
    return replace(state, ball=ball, players=players), [KnockedLoose(state.tick, stripper, holder)]


def tipped(state: GameState, passer: str, defender: str, z: float,
           v: tuple[float, float, float], rng: random.Random) -> tuple[GameState, list[Event]]:
    """`defender` gets a hand to `passer`'s pass, at the ball now, `z` feet up and flying at
    `v`, but cannot hold it: it is loose on its path off his hand, each man's once he has
    read it; the race for it is sim/rebounding.py's, as a strip's."""
    at = ball_position(state)
    path = off_the_hand(at, z, v, state.player(defender).position, state.basket, 0.0, rng)
    down, end = comes_down(path)
    ball = BallLoose(at, end, state.tick, state.tick + down, path=path, stripped_by=defender,
                     stripped_from=passer)
    return replace(state, ball=ball), [PassDeflected(state.tick, defender, passer)]
