"""Reading a miss: when a man under the glass knows a shot is coming off and starts for it.

Crashers and boxers read it the same way (sim/glass.py, sim/rebounding.py, sim/boxout.py).
He reads the miss once he sees the ball (sim/vision.py `sees`) and has had his read time
since it went up, or since it came off the rim for a man going after a carom he was not
already after: his reaction time (sim/reaction.py, his awareness) shortened by his
rebounding (READ_K), so a good rebounder starts first. A missed free throw he has
watched all the way from the line, longer than any read.
"""

from rogue_ball.sim.profile import tilt
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.state import BallLoose, GameState, Player, ball_position
from rogue_ball.sim.vision import sees

READ_K = 1.0  # placeholder: rebounding's tilt on his read time, x0.61 worst .. x1.65 best
READ_HZ = 20  # sim ticks a second (sim/step.py TICK_HZ), for the read clock


def read_ticks(p: Player) -> int:
    """Ticks `p` takes to read a miss: his reaction time (awareness), shorter the better a
    rebounder he is."""
    return round(reaction_ticks(p, READ_HZ) / tilt(p.profile.rebounding, READ_K))


def has_read(state: GameState, p: Player) -> bool:
    """`p` has read the miss (module notes)."""
    ball = state.ball
    watched = isinstance(ball, BallLoose) and ball.free_throw
    read = watched or state.tick - ball.launch_tick >= read_ticks(p)
    return read and sees(p, ball_position(state))
