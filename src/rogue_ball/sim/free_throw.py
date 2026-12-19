"""Free throws: the one technical free throw after a defensive three seconds
(sim/three_seconds.py), taken by the offense's best shooter (its man with the best
mid-range rating, the first in its roster on a tie), and the fouled shooter's own after a
shooting foul (sim/fouls.py). He makes it with FREE_THROW odds if he is an average shooter, tilted
by that rating (FREE_THROW_K: 0.64 for the worst shooter to 0.95 for the best; NBA
players run from about 0.5 to 0.93). The point goes on the score at once: the sim stops no
clock for it.
"""

import logging
import random

from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import FreeThrow
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import GameState, Player, Team

log = logging.getLogger(__name__)

FREE_THROW = 0.78  # NBA free-throw percentage, 2019-22 seasons
FREE_THROW_K = 0.4  # mid-range touch: odds x0.82 to x1.22


def best_shooter(state: GameState, team: Team) -> Player:
    """`team`'s man with the best mid-range rating: who takes a technical free throw."""
    return max(state.team(team), key=lambda p: p.profile.mid)


def free_throw_odds(shooter: Player) -> float:
    return FREE_THROW * tilt(shooter.profile.mid, FREE_THROW_K)


def free_throw(state: GameState, rng: random.Random,
               shooter: Player | None = None) -> tuple[GameState, FreeThrow]:
    """`shooter` (the offense's best shooter, if none) takes one free throw; a make scores
    a point."""
    shooter = shooter or best_shooter(state, state.offense)
    made = rng.random() < free_throw_odds(shooter)
    if made:
        state = replace(state, score=state.score.add(state.offense, 1))
    log.debug("tick %d free throw by %s: %s", state.tick, shooter.id, "made" if made else "missed")
    return state, FreeThrow(state.tick, shooter.id, made, state.score.home, state.score.away)
