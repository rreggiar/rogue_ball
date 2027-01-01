"""Reading a miss: when a man under the glass knows a shot is coming off and starts for it.

Crashers and boxers read it the same way (sim/glass.py, sim/rebounding.py, sim/boxout.py).
He reads the miss once he sees the ball (sim/vision.py `sees`) and has had his read time
since it went up, or since it came off the rim for a man going after a carom he was not
already after: his reaction time (sim/reaction.py, his awareness) shortened by his
rebounding (READ_K), so a good rebounder starts first. A missed free throw he has
watched all the way from the line, longer than any read.

The man who knocked it loose (a strip or a tip, BallLoose `stripped_by`; a block,
`blocked_by`) knows where he hit it: he reads only how it came off, TOUCH_SHARE of the read,
on his reaction time (awareness), shorter the better his hands (TOUCH_K), not his
rebounding (`touch_ticks`).

A pass nobody caught is read from the throw (BallLoose `thrown_tick`), as a miss is from the
shot: where it will miss him is there to be read in its flight. How soon is the reader's:
his reaction time again shortened by his awareness (PASS_READ_K, on top of sim/reaction.py
REACT_K: 4.0 in all, so 1.5 s from the release for the least aware, 0.06 s for the most)
and by his hands (PASS_HANDS_K), so a poor reader is still late after it misses
(`pass_read_ticks`).
"""

from rogue_ball.sim.profile import tilt
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.state import BallLoose, GameState, Player, ball_position
from rogue_ball.sim.vision import sees

READ_K = 1.0  # placeholder: rebounding's tilt on his read time, x0.61 worst .. x1.65 best
READ_HZ = 20  # sim ticks a second (sim/step.py TICK_HZ), for the read clock
TOUCH_SHARE = 0.8  # fit: of his reaction time, what the man who touched it still needs
# (docs/working_plan.md, "Final refit": BallStripped against the NBA's Lost Ball steals)
TOUCH_K = 1.0  # hands' tilt on that read, x0.61 worst .. x1.65 best
PASS_READ_K = 2.0  # awareness's further tilt on reading a pass's miss from the throw (steep)
PASS_HANDS_K = 1.0  # hands' tilt on that read


def read_ticks(p: Player) -> int:
    """Ticks `p` takes to read a miss: his reaction time (awareness), shorter the better a
    rebounder he is."""
    return round(reaction_ticks(p, READ_HZ) / tilt(p.profile.rebounding, READ_K))


def touch_ticks(p: Player) -> int:
    """Ticks `p` takes to read a ball he knocked loose himself: TOUCH_SHARE of his reaction
    time (awareness), shorter the better his hands."""
    return round(TOUCH_SHARE * reaction_ticks(p, READ_HZ) / tilt(p.profile.hands, TOUCH_K))


def pass_read_ticks(p: Player) -> int:
    """Ticks from the throw `p` takes to read where a pass will miss: his reaction time,
    much shorter (or longer) by his awareness, and by his hands."""
    return round(reaction_ticks(p, READ_HZ) / (tilt(p.profile.awareness, PASS_READ_K)
                                               * tilt(p.profile.hands, PASS_HANDS_K)))


def has_read(state: GameState, p: Player) -> bool:
    """`p` has read the miss (module notes)."""
    ball = state.ball
    loose = isinstance(ball, BallLoose)
    watched = loose and ball.free_throw
    touched = loose and p.id in (ball.stripped_by, ball.blocked_by)
    if loose and ball.thrown_tick is not None:
        read = state.tick - ball.thrown_tick >= pass_read_ticks(p)
        return read and sees(p, ball_position(state))
    need = touch_ticks(p) if touched else read_ticks(p)
    read = watched or state.tick - ball.launch_tick >= need
    return read and sees(p, ball_position(state))
