"""The computer's timeouts: when its coach calls one (sim/timeouts.py has the rules).

He calls one for three reasons, the ones coaches give:
- to stop a run: the other team has scored RUN_POINTS unanswered and he has the ball dead
  after their basket (no timeout spent on the defensive end). Only before the 4th, and
  only with more than RESERVE left, so the late timeouts are kept for the end (the 4th
  allows two, sim/timeouts.py);
- to get out of trouble, at most once a possession: his inbounder has had it
  TROUBLE_COUNT seconds with nobody open (before the autopilot forces it at
  inbound.FORCE_SECONDS: a five-second call is a turnover), or his handler has picked up
  his dribble in a trap in the backcourt or within TRAP_NEAR_HALF feet of half court
  (where the trap is meant to force a backcourt violation or a turnover);
- late, to advance the ball: in the last LATE_SECONDS of a period in which the rules
  allow it (rule 5-VI.7), trailing or tied, with the ball out of bounds in his backcourt,
  he calls one and throws in from the 28-ft hash, saving the time it takes to bring it up.

The coach uses the user's lever (`CallTimeout`), and only when the referees would grant
it (`can_call`). The endgame offense, when there is one, can call the same lever through
`advance_now` and `timeouts.can_advance`.
"""

import logging
from dataclasses import dataclass, field

from rogue_ball import court
from rogue_ball.sim.commands import CallTimeout
from rogue_ball.sim.events import CoachRead
from rogue_ball.sim.inbound import autopilot_throw, count
from rogue_ball.sim.periods import PERIODS, game_seconds_left
from rogue_ball.sim.state import BallDead, BallHeld, BallOut, GameState, Team
from rogue_ball.sim.timeouts import can_advance, can_call, timeouts_left

log = logging.getLogger(__name__)

RUN_POINTS = 8  # an 8-0 run: the usual trigger for a timeout to stop one
RESERVE = 2  # timeouts kept back for the end
TROUBLE_COUNT = 3.5  # seconds on the five-second count with nobody open
TRAP_NEAR_HALF = 6.0  # feet past half court a trap still pins him against the line
LATE_SECONDS = 24.0  # a shot clock or less left: every second counts


@dataclass
class TimeoutCoach:
    """`team`'s timeouts. `run_from`: the score (ours, theirs) when the current run against
    us started (our last basket, or the last timeout we spent on it)."""

    team: Team
    run_from: tuple[int, int] = (0, 0)
    rescued: int | None = None  # the possession he last called one to get out of trouble
    reads: list[CoachRead] = field(default_factory=list)

    def call(self, state: GameState, tick_hz: int) -> CallTimeout | None:
        """A timeout now, or None."""
        ours, theirs = state.score[self.team], state.score[self.team.opponent]
        if ours != self.run_from[0]:
            self.run_from = (ours, theirs)  # we scored: the run is over
        if not can_call(state, self.team, tick_hz):
            return None
        reason, advance = self._why(state, tick_hz, ours, theirs)
        if reason is None:
            return None
        if reason.startswith("run"):
            self.run_from = (ours, theirs)
        elif reason != "advance":
            self.rescued = state.possession
        log.debug("tick %d %s timeout: %s", state.tick, self.team, reason)
        self.reads.append(CoachRead(state.tick, str(self.team),
                                    ["timeout" + (" advance" if advance else "")], reason))
        return CallTimeout(self.team, advance)

    def _why(self, state: GameState, tick_hz: int, ours: int,
             theirs: int) -> tuple[str | None, bool]:
        if state.offense is not self.team:
            return None, False
        if advance_now(state, self.team, tick_hz):
            return "advance", True
        if self.rescued != state.possession:
            trouble = _trouble(state, tick_hz)
            if trouble is not None:
                return trouble, False
        run = theirs - self.run_from[1]
        early = state.game.period < PERIODS
        if early and run >= RUN_POINTS and isinstance(state.ball, BallDead) \
                and timeouts_left(state, self.team, tick_hz) > RESERVE:
            return f"run {run}-0", False
        return None, False


def advance_now(state: GameState, team: Team, tick_hz: int) -> bool:
    """Late, trailing or tied, the ball out of bounds in `team`'s backcourt: advance it."""
    if not isinstance(state.ball, BallDead | BallOut) or not can_advance(state, team, tick_hz):
        return False
    left = game_seconds_left(state, tick_hz)
    behind = state.score[team] <= state.score[team.opponent]
    return behind and left is not None and left <= LATE_SECONDS


def _trouble(state: GameState, tick_hz: int) -> str | None:
    """Why his ball is in danger now, or None."""
    ball = state.ball
    if isinstance(ball, BallOut) and count(state, tick_hz) >= TROUBLE_COUNT \
            and autopilot_throw(state, tick_hz) is None:
        return "nobody open on the inbound"
    trap = state.trapping
    if isinstance(ball, BallHeld) and ball.picked_up and trap is not None \
            and trap.holder == ball.holder and trap.trapper is not None:
        toward = -1.0 if state.basket.x < court.HALF_LENGTH else 1.0
        past = (state.player(ball.holder).position.x - court.HALF_LENGTH) * toward
        if past <= TRAP_NEAR_HALF:
            return "trapped, dribble dead, at half court"
    return None
