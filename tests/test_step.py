import random
import subprocess
import sys

from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.step import step


def run(ticks, seed):
    state, rng = five_out_vs_man(), random.Random(seed)
    for _ in range(ticks):
        state = step(state, [], rng).state
    return state


def test_tick_advances():
    assert run(7, seed=0).tick == 7


def test_same_seed_same_state():
    assert run(50, seed=3) == run(50, seed=3)


def test_sim_does_not_import_pygame():
    code = ("import sys, rogue_ball.sim.step, rogue_ball.sim.setup; "
            "assert 'pygame' not in sys.modules")
    subprocess.run([sys.executable, "-c", code], check=True)
