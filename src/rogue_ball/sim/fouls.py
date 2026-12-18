"""Shooting fouls, after the shot: the free throws and what follows them. Whether a shot
is fouled, and by whom, is part of its odds (sim/shooting.py: `ShotOdds.foul`, rolled at
release; the ball carries `BallShot.fouled_by`).

On arrival a fouled make counts and the shooter takes one free throw (the and-one); a
fouled miss is no shot, and he takes two, three on a three (sim/free_throw.py). A made last
free throw hands the ball over as after any make; a missed one is rebounded at once, by the
offense FT_OREB of the time (the lane is lined up, the defense holds the inside spots), with
OREB_SECONDS on the shot clock, else by the defense, by the men nearest the rim. The game
clock does not stop.
"""

import logging
import math
import random
from dataclasses import replace

from rogue_ball.sim.events import Event, PossessionStarted, Rebound, ShotMade
from rogue_ball.sim.free_throw import free_throw, free_throw_odds
from rogue_ball.sim.inbound import dead_ball
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.shot_clock import OREB_SECONDS
from rogue_ball.sim.state import BallHeld, BallShot, GameState, Player

log = logging.getLogger(__name__)

FOULED_MAKE = 0.5  # a fouled shot's odds of going in, x (sim/shooting.py rolls it)
FT_OREB = 0.13  # the offense's share of missed last free throws


def expected_points(odds, shooter: Player) -> float:
    """Expected points of a shot with these `ShotOdds` (sim/shooting.py), free throws
    included: a clean make is worth its points; a fouled make (FOULED_MAKE of the odds)
    its points and one free throw; a fouled miss two or three. A miss off the rim, and the
    rebound of a missed last free throw, are left out."""
    points = 3 if odds.three else 2
    ft = free_throw_odds(shooter)
    made = odds.probability * FOULED_MAKE
    fouled = made * (points + ft) + (1.0 - made) * points * ft
    return (1.0 - odds.foul) * odds.probability * points + odds.foul * fouled


def carom_odds(odds) -> float:
    """That the shot comes off the rim live: missed and not fouled."""
    return (1.0 - odds.foul) * (1.0 - odds.probability)


def shoot_free_throws(state: GameState, ball: BallShot, rng: random.Random,
                      tick_hz: int) -> tuple[GameState, list[Event]]:
    """The fouled shot has arrived: score it if made, shoot the free throws, and play on
    from the last one."""
    shooter = state.player(ball.shooter)
    events: list[Event] = []
    if ball.made:
        state = replace(state, score=state.score.add(state.offense, ball.points))
        events.append(ShotMade(state.tick, ball.shooter, ball.points, state.score.home,
                               state.score.away))
    shots = 1 if ball.made else ball.points
    for _ in range(shots):
        state, ft = free_throw(state, rng, shooter)
        events.append(ft)
    log.debug("tick %d %s fouled by %s: %d free throws", state.tick, ball.shooter,
              ball.fouled_by, shots)
    if ft.made:
        state = dead_ball(state, tick_hz)
        return state, events + [PossessionStarted(state.tick, str(state.offense), state.possession)]
    return _rebound_free_throw(state, rng, tick_hz, events)


def _rebound_free_throw(state: GameState, rng: random.Random, tick_hz: int,
                        events: list[Event]) -> tuple[GameState, list[Event]]:
    offense = rng.random() < FT_OREB
    team = state.offense if offense else state.offense.opponent
    near = min(state.team(team), key=lambda p: p.position.distance_to(state.basket))
    events = events + [Rebound(state.tick, near.id, offense)]
    if offense:
        ends = state.tick + math.ceil(OREB_SECONDS * tick_hz)
        return replace(state, ball=BallHeld(near.id), play=None, shot_clock_ends=ends), events
    state = change_possession(state, team, near.id)
    return state, events + [PossessionStarted(state.tick, str(team), state.possession)]

