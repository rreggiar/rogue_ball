"""Triple threat and the dribble: a new holder has not dribbled yet.

Every hold starts in triple threat (`BallHeld.dribbled` False): a catch off a pass or a
hand-off, a rebound, a pick-up after a make. From there he can shoot, pass, shot-fake or
put the ball on the floor. The dribble starts the first tick he is headed somewhere he
would not reach by stopping: his target more than DRIBBLE_FROM past where he would pull up
(`Player.pull_up`). One rule for whatever sent him (a steer, a drive, a pull back, a cutter
going on to the rim with it, a post-up): a man moving with the ball is dribbling. Braking
to a stop on the catch is not a dribble (`passing.caught_run` aims him at his pull-up).

What it changes: a shot fake from triple threat keeps his dribble (he can still put it
down); a fake after he has dribbled ends it (`picked_up`: pass or shoot only, sim/fake.py).
Once started, the dribble is his for the rest of the hold.
"""

import logging

from rogue_ball.fastcopy import replace
from rogue_ball.sim.state import BallHeld, GameState

log = logging.getLogger(__name__)

# feet past his pull-up: a target this far off is a run, not a stop. A steer, drive or pull
# back aims 8 ft or more off; braking from a sprint on the catch drifts the pull-up up to
# ~3 ft off the catch's aim (a detour round a man turns his run), not a dribble.
DRIBBLE_FROM = 4.0


def start_dribble(state: GameState) -> GameState:
    """Mark the holder's dribble started once he is headed somewhere (module docstring)."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.dribbled or ball.picked_up:
        return state
    holder = state.player(ball.holder)
    if holder.target.distance_to(holder.pull_up) <= DRIBBLE_FROM:
        return state
    log.debug("tick %d %s puts it on the floor", state.tick, holder.id)
    return replace(state, ball=replace(ball, dribbled=True))
