"""What a defender gives up by leaving his man: the price of every help decision.

Leaving a man costs LEAVE_COST seconds per point of the rating he shoots with from his
spot (three beyond the arc, mid inside it, finishing at the rim), less as he stands deep
beyond the arc where his shot falls off (a trailer at half court is no threat yet), scaled by
the team's help call: stay home makes it dear (help comes only off a poor shooter), load up cheap.

It costs that in full only if the ball can get to him at once: by his `exposure`, how long a
pass from the ball to him takes. One pass away (a kick to the strong-side corner, a dump-off
to the dunker spot) is dear; two passes away, a skip across the floor, gives the defense the
flight to recover or rotate, so the consensus help comes from the weak side (user log
matchups/cutfix, 2026-12-24: 46% of the computer's help came off a strong-side man).
Half-court help and rotation (sim/help.py) and the break's rim protector and ball stopper
(sim/transition.py) weigh it against the run, so the call sets how often a man is left.
"""

import math

from rogue_ball.court import Point
from rogue_ball.sim.passing import PASS_SPEED
from rogue_ball.sim.shooting import DEEP_PENALTY, DEEP_THREE_FROM, OPEN_THREE, ZONE_SKILL, zone_of
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallFreeThrow,
    BallInFlight,
    GameState,
    Help,
    Player,
    ball_position,
)

LEAVE_COST = 1.0  # seconds per rating point of the man he leaves (average shooter: 0.5 s)
LEAVE_SCALE = {Help.STAY_HOME: 3.0, Help.NORMAL: 1.0, Help.LOAD: 0.25}
ONE_PASS = 0.6  # seconds of pass (21 ft): a man this near the ball is fully exposed
PASS_TAU = 0.3  # placeholder seconds: each this much more flight cuts his exposure by 1/e


def where_the_ball_is_going(state: GameState) -> Point:
    """The ball's spot, or the end of its pass in the air: where the next pass comes from."""
    ball = state.ball
    return ball.end if isinstance(ball, BallInFlight) else ball_position(state)


def exposure(state: GameState, man: Player) -> float:
    """0-1: how much of his shot a man left open gives up, by how long the pass from the
    ball to him takes (an average passer's PASS_SPEED): 1 within ONE_PASS, falling off by
    PASS_TAU past it. Nothing at a dead ball (through the net, at the line): there is no
    pass to make."""
    if isinstance(state.ball, BallDead | BallAtLine | BallFreeThrow):
        return 0.0
    flight = where_the_ball_is_going(state).distance_to(man.position) / PASS_SPEED
    return math.exp(-max(0.0, flight - ONE_PASS) / PASS_TAU)


def shot_rating(state: GameState, man: Player) -> float:
    """The rating `man` shoots with from his spot (three, mid or finishing), falling off
    deep beyond the arc as his shot does: a trailer at half court rates near nothing."""
    zone, distance, three = zone_of(state, man.id)
    reach = 1.0
    if three:
        deep = DEEP_PENALTY * max(0.0, distance - DEEP_THREE_FROM)
        reach = max(0.0, 1.0 - deep / OPEN_THREE[zone])
    return getattr(man.profile, ZONE_SKILL[zone]) * reach


def leave_cost(state: GameState, defender: Player) -> float:
    """Seconds: what leaving his man open costs, by his `shot_rating` and `exposure`, scaled
    by the team's help call. Nothing without a man."""
    if defender.assignment is None:
        return 0.0
    man = state.player(defender.assignment)
    call = state.calls.help(defender.team)
    return LEAVE_SCALE[call] * LEAVE_COST * shot_rating(state, man) * exposure(state, man)
