"""Stance: the on-ball defender's lead foot, and what it does to his hips.

A defender guarding the ball plays in a staggered stance, one foot up (`Player.lead`: +1
right foot forward, -1 left, 0 square). The lead foot takes its side away: to go by on it
the handler makes him drop-step that foot and swing his hips round, the long way ("attack
the lead foot"). His back foot's side is the one he gives up: his hips are already open to
it, so he turns and runs with a drive there at once (`hip_turn_rate`). The foot is his own
read (user, 2026-12-31: set by geometry and ultimately skill), not a coach's call.

The read (`choose_lead`): he forces the handler toward whatever will stop him. His help,
the sideline and the baseline each pull on the handler (`pull`): the help by HELP_PULL
along the handler's line to each teammate, a line by LINE_PULL, growing from nothing
LINE_SPAN feet out to full on it. What of the pull lies across the handler's line to the
rim is the side to give up; the lead foot goes up on the other. A ball at the top with the
help even on both sides pulls neither way: he plays square. His on-ball D sets how fully he
reads it (LEAD_GAIN x `tilt`, LEAD_K): a poor defender stays near square on a read a good
one plays with his foot all the way up.
"""

import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import BallHeld, GameState, Player

# Placeholders until the stance gait (sim/movement.py) and the drive probe can fit them.
HELP_PULL = 1.0  # the help's pull on the handler: the mean of his lines to each teammate
LINE_PULL = 1.0  # a line's pull on a handler standing on it
LINE_SPAN = 10.0  # feet: a line farther than this pulls nothing
LEAD_GAIN = 1.5  # an average defender's foot is all the way up once the pull across is 2/3
LEAD_K = 2.0  # on-ball D: x0.37 (worst) to x2.7 (best) of LEAD_GAIN
REACH = 4.0  # feet: a defender this close to the ball is guarding it (sim/onball.py)
DROP_STEP = 0.3  # hips turn 1 - DROP_STEP x |lead| as fast to the lead foot, 1 + to the back foot


def _unit(dx: float, dy: float) -> tuple[float, float]:
    norm = math.hypot(dx, dy)
    return (dx / norm, dy / norm) if norm else (0.0, 0.0)


def pull(state: GameState, defender: Player, holder: Player) -> tuple[float, float]:
    """What stops the handler, as a pull on him: toward the defender's help (HELP_PULL,
    the mean of his unit lines to each of `defender`'s teammates) and toward each sideline
    and the baseline behind the rim (LINE_PULL, from 0 at LINE_SPAN feet out to full on it)."""
    at = holder.position
    helpers = [d for d in state.team(defender.team) if d.id != defender.id]
    px = py = 0.0
    for d in helpers:
        ux, uy = _unit(d.position.x - at.x, d.position.y - at.y)
        px += HELP_PULL * ux / len(helpers)
        py += HELP_PULL * uy / len(helpers)
    baseline = -1.0 if state.basket.x < court.HALF_LENGTH else 1.0
    for (ux, uy), feet in (((0.0, -1.0), at.y), ((0.0, 1.0), court.WIDTH - at.y),
                           ((baseline, 0.0), court.from_baseline(at, state.basket))):
        near = LINE_PULL * max(0.0, 1.0 - feet / LINE_SPAN)
        px += near * ux
        py += near * uy
    return px, py


def choose_lead(state: GameState, defender: Player) -> float:
    """`defender`'s lead foot guarding the ball: up on the side away from the pull (`pull`),
    the side he takes away, so his back foot gives the handler the side that stops him.
    Signed as `Player.lead` in his frame, facing the handler from the rim side: the pull
    across the handler's line to the rim, read LEAD_GAIN x his on-ball D's tilt (LEAD_K),
    to at most a full stagger."""
    holder = state.player(state.ball.holder)
    rim = state.basket
    out_x, out_y = _unit(holder.position.x - rim.x, holder.position.y - rim.y)
    right_x, right_y = out_y, -out_x  # his right, facing out from the rim at the handler
    px, py = pull(state, defender, holder)
    across = px * right_x + py * right_y  # + : the pull is to his right
    read = LEAD_GAIN * tilt(defender.profile.on_ball_d, LEAD_K)
    return max(-1.0, min(1.0, -across * read))


def ball_guard(state: GameState) -> Player | None:
    """The defender in stance: the nearest opponent within REACH of a holder with his
    dribble alive. Goal side or not: a beaten man keeps his feet until he turns and runs."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.picked_up:
        return None
    holder = state.player(ball.holder)
    near = [d for d in state.team(holder.team.opponent)
            if d.position.distance_to(holder.position) <= REACH]
    return min(near, key=lambda d: d.position.distance_to(holder.position), default=None)


def set_lead(state: GameState) -> GameState:
    """The ball's guard sets his lead foot (`choose_lead`); everyone else stands square."""
    guard = ball_guard(state)
    leads = {} if guard is None else {guard.id: choose_lead(state, guard)}
    players = tuple(p if p.lead == leads.get(p.id, 0.0) else replace(p, lead=leads.get(p.id, 0.0))
                    for p in state.players)
    return replace(state, players=players)


def _off_hips(p: Player, heading: float) -> float:
    """Radians from `p`'s hips (`Player.squared`) round to `heading`, in (-pi, pi]: + to his left."""
    return math.remainder(heading - p.squared, math.tau)


def run_side(p: Player, heading: float) -> float:
    """Which side of his hips a run along `heading` goes: +1 straight out to his right
    (a slide right), -1 to his left, 0 straight ahead or straight back."""
    return -math.sin(_off_hips(p, heading))


def hip_turn_rate(p: Player, toward: float) -> float:
    """Radians a second his hips turn round to `toward`: his turn rate, slower by
    DROP_STEP x |lead| turning to his lead foot's side (he drop-steps it, the long way),
    faster turning to his back foot's (his hips are open to it). Square, his turn rate."""
    off = _off_hips(p, toward)
    side = 0.0 if off == 0.0 else -math.copysign(1.0, off)  # +1: turning to his right
    return p.turn_rate * (1.0 - DROP_STEP * p.lead * side)
