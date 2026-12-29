"""Gaits: how fast a player goes for what he is doing, as shares of his pace (`max_speed`,
the speed rating: 14.5-17.5 ft/s by slot).

    jog     JOG of pace     no job: an off-ball man re-aligning in the half court
    run     RUN of pace     a job: a screen, a post-up, a hand-off run, a relocation, a
                            play's move, off-ball defense, bringing it up without a push
    burst   his pace        a real burst (sim/movement.py `bursting`): a drive, a cut at
                            the rim, a roll, a read off a screen, on-ball defense and the
                            closeout, help, a trap, a load, a lane jump, chasing a man who
                            bursts, a rebound or a loose ball, meeting a pass he would miss
    sprint  pace x `sprint_multiple`   a push, getting back (sim/transition.py
                            `running_back`), a defender over RECOVER_FROM off his spot

Tracking puts game play far below a sprint: the 16 ft/s "sprint" band holds ~1% of ACB
time and 11.6-16 ft/s ~5% (Ibanez et al. 2023), and high intensity is 8-11% of live time
(Ferioli et al. 2020); game sprints are short, mostly 0.5-2.4 s (Taylor et al. 2017). So
a job is run at RUN, 12.5 ft/s for an average pace (16 ft/s): the Ibanez "run" band, and
only bursts go at pace. Pace scales every gait, so the speed rating keeps its meaning.

A race estimate reads the gait of the job it prices: `run_speed` for a man who will be
running (a post man to his block, a hand-off runner, a defender crossing the lane), his
pace for one who will burst (a driver, a helper, a closeout), `chase_speed` for a
defender sent to a new man.
"""

from rogue_ball.sim.breaks import sprint_multiple
from rogue_ball.sim.state import Player

RUN = 0.78  # of his pace: a job is run at this (12.5 ft/s for a 16 ft/s pace)
JOG = 0.6  # of his pace: a man with no job jogs to his spot
RECOVER_FROM = 10.0  # feet: a defender this far from his spot sprints to it


def run_speed(p: Player) -> float:
    """Feet per second `p` runs a job at."""
    return RUN * p.max_speed


def sprint_speed(p: Player) -> float:
    """Feet per second `p` sprints at: his pace, by his motor (`sprint_multiple`)."""
    return p.max_speed * sprint_multiple(p)


def chase_speed(p: Player, gap: float) -> float:
    """Feet per second a defender goes `gap` feet to a new spot at: a sprint from over
    RECOVER_FROM away (sim/movement.py `recovering`), else a run."""
    return sprint_speed(p) if gap > RECOVER_FROM else run_speed(p)
