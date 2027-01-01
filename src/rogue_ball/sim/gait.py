"""Gaits: how fast a player goes for what he is doing, as shares of his pace (`max_speed`,
the speed rating: 14.5-17.5 ft/s by slot).

    jog     JOG of pace     no job: an off-ball man re-aligning in the half court
    run     RUN of pace     a job: a screen, a post-up, a hand-off run, a relocation, a
                            play's move, off-ball defense, bringing it up without a push
    burst   his pace        a real burst (sim/movement.py `bursting`): a drive, a cut at
                            the rim, a roll, a read off a screen, on-ball defense and the
                            closeout, help, a trap, a load, a lane jump, chasing a man who
                            bursts, the race for a rebound or a loose ball, meeting a pass
                            he would miss; by his motor but in a duel with the ball
    sprint  pace x `sprint_multiple`   a race a push or get-back call needs won
                            (sim/movement.py `racing`), behind the play in transition
                            (sim/transition.py `running_back`), a defender over
                            RECOVER_FROM off his spot

Tracking puts game play far below a sprint: the 16 ft/s "sprint" band holds ~1% of ACB
time and 11.6-16 ft/s ~5% (Ibanez et al. 2023), and high intensity is 8-11% of live time
(Ferioli et al. 2020); game sprints are short, mostly 0.5-2.4 s (Taylor et al. 2017). So
a job is run at RUN, 12.5 ft/s for an average pace (16 ft/s): the Ibanez "run" band, and
only bursts go at pace. Pace scales every gait, so the speed rating keeps its meaning.

A man the offense's action needs somewhere on time goes at the share of his pace that gets
him there in time (`on_time`), never under RUN: sim/movement.py `deadline` reads the clock
from the play's own timing (its next step waits on him, or on seconds he is moving within)
and, bringing it up, from the handler's time to the half court. With no clock on him he
jogs or runs as above. Effort sets how hard he goes at it: his motor tilts the jog and
the run (`effort`, EFFORT_K), as it does the sprint (`sprint_multiple`) and every burst
but a duel with the ball (a drive, on-ball defense: sim/movement.py `in_duel`), which is his
pace whatever his motor.

A race estimate reads the gait of the job it prices: `run_speed` for a man who will be
running (a post man to his block, a hand-off runner, a defender crossing the lane), his
pace for one who will burst (a driver, a helper, a closeout), `chase_speed` for a
defender sent to a new man.
"""

from rogue_ball.sim.breaks import sprint_multiple
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import Player

RUN = 0.78  # of his pace: a job is run at this (12.5 ft/s for a 16 ft/s pace)
JOG = 0.6  # of his pace: a man with no job jogs to his spot
RECOVER_FROM = 10.0  # feet: a defender this far from his spot sprints to it
EFFORT_K = 0.3  # placeholder: motor tilts the jog and the run, x0.86 for none to x1.16 for the most


def effort(p: Player) -> float:
    """How much harder than an average man `p` jogs and runs: his motor."""
    return tilt(p.profile.motor, EFFORT_K)


def jog_share(p: Player) -> float:
    """Share of his pace `p` jogs at, by his effort."""
    return min(1.0, JOG * effort(p))


def run_share(p: Player) -> float:
    """Share of his pace `p` runs a job at, by his effort."""
    return min(1.0, RUN * effort(p))


def on_time(p: Player, dist: float, eta: float) -> float:
    """Share of his pace that gets `p` `dist` feet in `eta` seconds: no less than his run,
    no more than his pace."""
    if eta <= 0.0:
        return 1.0
    return min(1.0, max(run_share(p), dist / (eta * p.max_speed)))


def run_speed(p: Player) -> float:
    """Feet per second `p` runs a job at."""
    return run_share(p) * p.max_speed


def sprint_speed(p: Player) -> float:
    """Feet per second `p` sprints at: his pace, by his motor (`sprint_multiple`)."""
    return p.max_speed * sprint_multiple(p)


def chase_speed(p: Player, gap: float) -> float:
    """Feet per second a defender goes `gap` feet to a new spot at: a sprint from over
    RECOVER_FROM away (sim/movement.py `recovering`), else a run."""
    return sprint_speed(p) if gap > RECOVER_FROM else run_speed(p)
