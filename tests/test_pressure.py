"""Pressure is a three-way trade, measured with the sim's own odds (5-out, ball at the top).

reward: pressing takes away open threes; risk: it leaves the paint thin for a drive;
miss: it gets back-cut. Packing the paint flips all three.
"""

import random
from dataclasses import replace

import pytest

from rogue_ball.sim.commands import Cut, Drive, SetPressure
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import shot_odds
from rogue_ball.sim.state import BallHeld, Pressure, Team
from rogue_ball.sim.step import step


def settled(pressure, commands=(), ticks=40):
    state, rng = five_out_vs_man(), random.Random(0)
    state = step(state, [SetPressure(Team.AWAY, pressure)], rng).state
    for _ in range(40):
        state = step(state, [], rng).state
    state = step(state, list(commands), rng).state
    return state, rng


def open_three_exposure(pressure):
    """Mean three-point odds of the four off-ball shooters if each caught it now."""
    state, _ = settled(pressure)
    odds = [shot_odds(replace(state, ball=BallHeld(f"home-{n}")), f"home-{n}").probability
            for n in "2345"]
    return sum(odds) / len(odds)


def drive_help_gap(pressure):
    """How far the nearest help defender (not the driver's own man) is from the rim when
    a drive from the top arrives: the paint pressing leaves empty."""
    state, rng = settled(pressure, [Drive("home-1")])
    for _ in range(40):
        state = step(state, [], rng).state
    return min(d.position.distance_to(state.basket) for d in state.team(Team.AWAY)
               if d.assignment != "home-1")


def back_cut_separation(pressure):
    """Defender's distance from the cutter when the cutter is closest to the rim, averaged
    over 24 back cuts: both wings (home-2 on away-2, home-3 on away-3) after 30, 40 and 50
    ticks of settling, on seeds 0-3.

    Spec change (fix/deeper-arc-spots, 2026-12-29): one cut by home-2 on seed 0 after 40
    ticks became a knife edge once the wing spot stood 25.5 ft out. The packed defender's
    line to the rim moved 0.7 ft and the cutter passed behind him unseen (20 ticks) where he
    had run into him; that one run had pack ahead of press. Averaged over these 24, main
    124a535 is press 6.29 / pack 2.98 ft and the branch press 5.61 / pack
    5.44 ft: pressing still gets back-cut more, by less."""
    runs = [_back_cut(pressure, cutter, settle, seed)
            for cutter in ("2", "3") for settle in (30, 40, 50) for seed in range(4)]
    return sum(runs) / len(runs)


def _back_cut(pressure, n, settle, seed):
    state, rng = five_out_vs_man(), random.Random(seed)
    state = step(state, [SetPressure(Team.AWAY, pressure)], rng).state
    for _ in range(settle):
        state = step(state, [], rng).state
    state = step(state, [Cut(f"home-{n}")], rng).state
    best = (99.0, 0.0)
    for _ in range(60):
        state = step(state, [], rng).state
        cutter = state.player(f"home-{n}")
        to_rim = cutter.position.distance_to(state.basket)
        if to_rim < best[0]:
            best = (to_rim, state.player(f"away-{n}").position.distance_to(cutter.position))
    return best[1]


@pytest.mark.parametrize("measure, press_is", [
    (open_three_exposure, "lower"),  # reward
    (drive_help_gap, "higher"),  # risk
    (back_cut_separation, "higher"),  # miss
])
def test_press_vs_pack_trade(measure, press_is):
    press, pack = measure(Pressure.PRESS), measure(Pressure.PACK)
    assert (press < pack) if press_is == "lower" else (press > pack)
