"""The game: PERIODS quarters of PERIOD_SECONDS, then OVERTIME_SECONDS overtimes until
someone leads at a buzzer (`GameState.game`; a state without one plays on forever, as the
measurement harnesses run).

The period's clock runs with the sim's: every tick is game time, except while free throws
are shot (sim/fouls.py); NBA clocks also stop on other dead balls, the sim's do not. At the
buzzer a shot already in the air plays out and counts, and its free throws are shot; one
still being gathered does not count. Then the period is over. Each period starts
with a throw-in from under the rim the team with the ball defends, as after a make, the
ball to the side that did not open the game in the 2nd and 3rd, and to the side that did
in the 4th and every overtime (NBA rule 5, by the opening tip; this sim starts the game
with the home side's ball). The teams do not change ends at the half.
"""

import logging
import math

from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import Event, GameOver, PeriodEnded, PossessionStarted
from rogue_ball.sim.handlers import receiver_for
from rogue_ball.sim.inbound import inbound_spot
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.setup import BASKETS
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallFreeThrow,
    BallShot,
    GameClock,
    GameState,
    Team,
)

log = logging.getLogger(__name__)

PERIODS = 4
PERIOD_SECONDS = 120.0  # two-minute quarters (user, 2026-12-17)
OVERTIME_SECONDS = 60.0  # in proportion to the NBA's 5 minutes against its 12-minute quarters


def period_seconds(period: int) -> float:
    return PERIOD_SECONDS if period <= PERIODS else OVERTIME_SECONDS


def start_game(state: GameState, tick_hz: int) -> GameState:
    """`state` with the 1st period's clock running from now; whoever has the ball opened."""
    ends = state.tick + math.ceil(PERIOD_SECONDS * tick_hz)
    return replace(state, game=GameClock(1, ends, state.offense))


def game_seconds_left(state: GameState, tick_hz: int) -> float | None:
    """Seconds left in the period, or None without a game clock."""
    if state.game is None:
        return None
    return 0.0 if state.game.final else max(0.0, (state.game.ends - state.tick) / tick_hz)


def starts_period(game: GameClock, period: int) -> Team:
    """Who has the ball to start `period`."""
    return game.opening.opponent if period in (2, 3) else game.opening


def run_game_clock(state: GameState, tick_hz: int) -> tuple[GameState, list[Event]]:
    """End the period at its buzzer, once any shot in the air has come down; start the next
    or end the game. The clock is stopped for free throws."""
    game = state.game
    if game is not None and not game.final and isinstance(state.ball, BallAtLine | BallFreeThrow):
        return replace(state, game=replace(game, ends=game.ends + 1)), []
    if game is None or game.final or state.tick < game.ends or isinstance(state.ball, BallShot):
        return state, []
    home, away = state.score.home, state.score.away
    ended = PeriodEnded(state.tick, game.period, home, away)
    log.debug("tick %d end of period %d: %d-%d", state.tick, game.period, home, away)
    if game.period >= PERIODS and home != away:
        return replace(state, game=replace(game, final=True), shot_clock_ends=None), \
            [ended, GameOver(state.tick, home, away)]
    period = game.period + 1
    state, started = _throw_in(state, starts_period(game, period))
    ends = state.tick + math.ceil(period_seconds(period) * tick_hz)
    return replace(state, game=replace(game, period=period, ends=ends)), [ended, started]


def _throw_in(state: GameState, team: Team) -> tuple[GameState, PossessionStarted]:
    """`team` takes the ball out under the rim it defends, its man nearest it inbounding."""
    rim = BASKETS[team.opponent]
    spot = inbound_spot(rim, 1.0)
    inbounder = min(state.team(team), key=lambda p: p.position.distance_to(spot))
    state = change_possession(state, team, inbounder.id)
    ball = BallDead(spot, spot, state.tick, state.tick + 1, inbounder.id,
                    receiver_for(state, team, inbounder.id), spot)
    return replace(state, ball=ball), PossessionStarted(state.tick, str(team), state.possession)
