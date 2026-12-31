"""Hips: which way a man's hips are squared, and how fast his legs carry him for it.

A man runs forward fastest. Across his hips (a slide) he goes no faster than SLIDE of his
pace, back over his heels (a backpedal) no faster than BACKPEDAL of it; each part of his run
is its own limit, so a man giving ground still slides across at his full slide (`in_gait`,
applied in sim/movement.py `steer`). His eyes (`heading`, sim/facing.py) are another
matter: a guard can look at the rim while his hips go with his run.

His hips turn at HIP_TURN of his turn rate (`update_hips`), toward:

- out from the rim at his man, for the ball's defender in stance (`in_stance`): square to
  the handler's line to the rim, he slides along it with him and gives ground over his
  heels;
- his run (toward his target) for everyone else, and for the ball's defender once the
  handler's hip is past his own (`hip_past`: the handler is on the rim side of the line
  through his hips). Then he has to open up and run, and the turn is the time that costs;
- his eyes, for a post man backing down (sim/post.py): his back is to the rim.

A man still reacting (`held_until`) or off his feet (`aloft_until`) turns nothing.

The decisive moment of a drive is the driver getting his hip past the defender's (user,
2026-12-31). A defender square to the driving line slides across it as fast as the driver
goes round him, and the driver, unable to run through him (sim/movement.py `_into_bodies`),
gains ground only as fast as he backpedals: that is the contain, at BACKPEDAL of his pace
(about 3 ft/s for a guard). A beat (sim/onball.py, `held_until`) is what gets the hip past;
then the defender turns and runs, and the turn is the ground he loses. The shares are
placeholders, fitted on the drive probe (docs/working_plan.md, "Stance bodies"). His hips
turn at his turn rate times HIP_TURN, the same either way (the lead foot will make it
quicker to the open side, sim/stance.py).
"""

import math

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.facing import turn_toward
from rogue_ball.sim.state import BallHeld, GameState, Player

SLIDE = 0.7  # placeholder: share of his pace running across his hips
BACKPEDAL = 0.18  # placeholder: share of his pace running back over his heels (fit: the contain)
HIP_TURN = 1.0  # placeholder: share of his turn rate his hips turn at
STANCE_WITHIN = 4.0  # placeholder: feet: the ball's defender this close to the handler is in stance
SAME_SPOT = 0.05  # feet: closer than this, a spot has no direction from him


def in_gait(hips: float, v: Point, top: float) -> Point:
    """`v` cut to what his legs give with his hips squared to `hips`: across them no faster
    than SLIDE of `top`, back over his heels no faster than BACKPEDAL of it, in all no
    faster than `top`."""
    cx, cy = math.cos(hips), math.sin(hips)
    ahead, across = v.x * cx + v.y * cy, -v.x * cy + v.y * cx
    ahead = max(ahead, -BACKPEDAL * top)
    across = max(-SLIDE * top, min(across, SLIDE * top))
    speed = math.hypot(ahead, across)
    if speed > top:
        ahead, across = ahead / speed * top, across / speed * top
    return Point(ahead * cx - across * cy, ahead * cy + across * cx)


def hip_past(defender: Player, man: Player) -> bool:
    """`man` is on the far side of the line through `defender`'s hips: past him."""
    h = defender.squared
    return ((man.position.x - defender.position.x) * math.cos(h)
            + (man.position.y - defender.position.y) * math.sin(h)) <= 0.0


def in_stance(state: GameState, p: Player) -> Player | None:
    """The handler, if `p` guards him within STANCE_WITHIN with him not past his hip."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or p.assignment != ball.holder:
        return None
    man = state.player(ball.holder)
    if man.position.distance_to(p.position) > STANCE_WITHIN or hip_past(p, man):
        return None
    return man


def hips_target(state: GameState, p: Player) -> float:
    """Where `p` squares his hips: see the module docstring."""
    if p.posting:
        return p.heading
    man = in_stance(state, p)
    if man is not None:
        return state.basket.angle_to(man.position)
    if p.position.distance_to(p.target) < SAME_SPOT:
        return p.squared
    return p.position.angle_to(p.target)


def update_hips(state: GameState, dt: float) -> GameState:
    """Turn everyone's hips toward `hips_target` at HIP_TURN of his turn rate."""
    players = []
    for p in state.players:
        if p.held_until > state.tick or p.aloft_until > state.tick:
            players.append(p)
            continue
        hips = turn_toward(p.squared, hips_target(state, p), HIP_TURN * p.turn_rate * dt)
        players.append(replace(p, hips=hips))
    return replace(state, players=tuple(players))
