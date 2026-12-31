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

The dribble costs the cut, not the burst (`footwork`): a man bouncing the ball speeds up
along his run as freely as one without it, but the part of his acceleration that turns or
stops his run is held to his handle's share of it while he dribbles (`dribbling`: started,
not picked up, not gathering in stride). FOOTWORK at an average handle, more with a better
one (FOOTWORK_K): an elite handle cuts nearly like a man without the ball, a poor one
swings wide and stops long (sim/movement.py `steer`).
"""

import logging

from rogue_ball.fastcopy import replace
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

# feet past his pull-up: a target this far off is a run, not a stop. A steer, drive or pull
# back aims 8 ft or more off; braking from a sprint on the catch drifts the pull-up up to
# ~3 ft off the catch's aim (a detour round a man turns his run), not a dribble.
DRIBBLE_FROM = 4.0
FOOTWORK = 0.7  # placeholder: share of his acceleration an average handle can turn or stop
#   his run with on the dribble (the stage 4 dribble-footwork anchor)
FOOTWORK_K = 1.0  # placeholder: handle against the league: 0.52 at 0.2, 0.95 at 0.8, all of it from 0.86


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


def dribbling(state: GameState, p: Player) -> bool:
    """`p` holds the ball on a live dribble: started, not picked up, not gathering in stride."""
    ball = state.ball
    return (isinstance(ball, BallHeld) and ball.holder == p.id and ball.dribbled
            and not ball.picked_up and not ball.stride)


def footwork(p: Player) -> float:
    """The share of his acceleration `p` can turn or stop his run with on the dribble, by
    his handle (FOOTWORK); on a drop step (sim/post.py), by his post skill: the spin is
    post footwork."""
    skill = p.profile.post if p.drop_step is not None else p.profile.handle
    return min(1.0, FOOTWORK * tilt(skill, FOOTWORK_K))
