"""Chasing a man off an off-ball screen: the defender's technique.

Once a teammate of his man has set an off-ball screen for him (a screen at a spot:
sim/offscreens.py), a man defender plays it one way, picked once per screen from his
ratings (`pick`) and held until the screen is gone (until it is set, he plays his man as
anywhere):

    trail  chases his man: runs at where he is going (LEAD seconds ahead, farther the
           better his on_ball_d): through the screen, if his man runs him into it. The
           honest way: he is caught on it, but beats a curl to the spot behind him.
    under  he gambles: leaves his man for the spot the screen sends him to (its
           `straight` read, goal side), under the screen. Beats straight; a fade, or
           a man who never comes, leaves him short. Gambling is low discipline.
    lock   top-lock: he sits on the high side (LOCK_GAP above his man, or above the
           screen until his man is past it), so he cannot come off it straight and
           the screen is behind him; he gives up the back-cut. Reading
           it coming takes awareness.

Where the technique leaves him, and whether the screen catches him (sim/screens.py), is
geometry; the cutter's read (sim/offscreens.py) is what punishes it.
"""

import logging
import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.defense import GUARD_DISTANCE, goal_side
from rogue_ball.sim.offscreens import read_spot
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import GameState, Player
from rogue_ball.sim.vision import plays_man

log = logging.getLogger(__name__)

TECHNIQUES = ("trail", "under", "lock")
UNDER_SHARE = 0.25  # an average defender's chance to gamble under the screen ...
UNDER_K = 2.0  # ... x0.55 to x1.82 by discipline (the less disciplined, the more)
LOCK_SHARE = 0.25  # ... and to top-lock it ...
LOCK_K = 2.0  # ... x0.55 to x1.82 by awareness
LOCK_GAP = 2.5  # feet off his man on the high side, top-locking
LEAD = 0.4  # seconds: a trailer runs at where his man will be this far ahead, for an
TRAIL_K = 1.0  # average on-ball defender; farther ahead (on his hip) the better his on_ball_d


def pick(defender: Player, rng: random.Random) -> str:
    """His technique for this screen: under by low discipline, lock by awareness, else
    trail."""
    under = UNDER_SHARE * tilt(1.0 - defender.profile.discipline, UNDER_K)
    lock = LOCK_SHARE * tilt(defender.profile.awareness, LOCK_K)
    draw = rng.random() * max(1.0, under + lock)
    return "under" if draw < under else "lock" if draw < under + lock else "trail"


def _screener(state: GameState, man: Player) -> Player | None:
    """The nearest teammate of `man` set at a spot to screen for him."""
    screeners = [p for p in state.team(man.team)
                 if p.screen_for == man.id and p.screen_at is not None and p.screen_set]
    return min(screeners, key=lambda s: s.position.distance_to(man.position), default=None)


def _toward(a: Point, b: Point, feet: float) -> Point:
    d = a.distance_to(b)
    if d < 1e-9:
        return a
    return Point(a.x + (b.x - a.x) / d * feet, a.y + (b.y - a.y) / d * feet)


def chase_target(state: GameState, defender: Player, man_at: Point, screener: Player) -> Point:
    """Where his technique takes him, with his man at `man_at`: attached to him, trailing
    or locking, he has him in view (he is playing him, not the ball). `u`, the way the
    screen sends his man (screen spot to its straight read), says which side is which:
    a locker sits above both his man and the screen (ahead of him on it)."""
    at = screener.screen_at or screener.position
    spot = read_spot(state, screener, "straight")
    if defender.chase == "under":
        return goal_side(spot, state.basket, GUARD_DISTANCE)
    d = at.distance_to(spot) or 1.0
    ux, uy = (spot.x - at.x) / d, (spot.y - at.y) / d
    if defender.chase == "lock":
        along = (man_at.x - at.x) * ux + (man_at.y - at.y) * uy
        ahead = man_at if along >= 0 else at  # the farther up the run: his man or the screen
        return Point(ahead.x + ux * LOCK_GAP, ahead.y + uy * LOCK_GAP)
    lead = LEAD * tilt(defender.profile.on_ball_d, TRAIL_K)
    man = state.player(defender.assignment)  # he runs at where his man is going ...
    return Point(man_at.x + man.velocity.x * lead, man_at.y + man.velocity.y * lead)


def chase_screens(state: GameState, rng: random.Random) -> GameState:
    """Defenders whose man has an off-ball screen coming pick their technique (once per
    screen) and play it; the rest forget theirs."""
    players = []
    for d in state.players:
        man = state.player(d.assignment) if plays_man(state, d) else None
        screener = _screener(state, man) if man is not None else None
        if screener is None:
            if d.chase is not None:
                d = replace(d, chase=None)
            players.append(d)
            continue
        if d.chase is None:
            d = replace(d, chase=pick(d, rng))
            log.debug("tick %d %s plays %s's screen for %s: %s", state.tick, d.id,
                      screener.id, man.id, d.chase)
        if d.held_until <= state.tick:
            d = replace(d, target=chase_target(state, d, man.position, screener))
        players.append(d)
    return replace(state, players=tuple(players))

