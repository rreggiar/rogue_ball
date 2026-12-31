"""The game: PERIODS quarters of PERIOD_SECONDS, then OVERTIME_SECONDS overtimes until
someone leads at a buzzer (`GameState.game`; a state without one plays on forever, as the
measurement harnesses run).

The period's clock (`GameClock.left`, ticks) runs as an NBA game clock does (NBA rule 5):
- it stops whenever a whistle sounds (section V.1): a foul (the free throws are shot with
  it stopped), a violation (the shot clock, three seconds, the lines, five seconds), and
  at the start of every period;
- after a made field goal it runs, except late in the 4th period and in every overtime:
  the NBA's last 2:00 (section V.2.b), scaled to the quarter's length (`late_seconds`);
- stopped, it starts again when a player touches the ball in bounds (section VIII.1): the
  catch of the throw-in, or the man who comes up with a missed last free throw. The sim
  reads a touch as a held ball (`BallHeld`).
A timeout stops it too (sim/timeouts.py). At the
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
from rogue_ball.sim.events import (
    Backcourt,
    Charge,
    CommonFoul,
    DefensiveThreeSeconds,
    Event,
    FiveSeconds,
    GameOver,
    OutOfBounds,
    PeriodEnded,
    PossessionStarted,
    ShootingFoul,
    ShotClockViolation,
    ShotMade,
    ThreeSeconds,
    TimeoutCalled,
)
from rogue_ball.sim.handlers import receiver_for
from rogue_ball.sim.inbound import inbound_spot
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.setup import BASKETS
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallFreeThrow,
    BallHeld,
    BallShot,
    GameClock,
    GameState,
    Team,
    TeamFouls,
)

log = logging.getLogger(__name__)

PERIODS = 4
PERIOD_SECONDS = 120.0  # two-minute quarters (user, 2026-12-17; the NBA's are 12, rule 5-II)
OVERTIME_SECONDS = 60.0  # in proportion to the NBA's 5 minutes against its 12-minute quarters
NBA_PERIOD_SECONDS = 720.0  # the NBA's 12-minute quarter (rule 5-II.1)
STOP_ON_MAKES_SECONDS = 120.0  # NBA rule 5-V.2.b: the clock stops on makes in the last 2:00
# of the 4th and of overtime. NBA seconds: the sim's window is `late_seconds` of it.
WHISTLES = (ShootingFoul, CommonFoul, Charge, ShotClockViolation, ThreeSeconds, DefensiveThreeSeconds,
            OutOfBounds, Backcourt, FiveSeconds,
            TimeoutCalled)  # the calls that stop the clock (rule 5-V.1)


def period_seconds(period: int) -> float:
    return PERIOD_SECONDS if period <= PERIODS else OVERTIME_SECONDS


def start_game(state: GameState, tick_hz: int) -> GameState:
    """`state` with the 1st period's clock set, to start at the first touch; whoever has
    the ball opened."""
    left = math.ceil(PERIOD_SECONDS * tick_hz)
    return replace(state, game=GameClock(1, left, state.offense))


def game_seconds_left(state: GameState, tick_hz: int) -> float | None:
    """Seconds left in the period, or None without a game clock."""
    if state.game is None:
        return None
    return 0.0 if state.game.final else state.game.left / tick_hz


def late_seconds(nba_seconds: float) -> float:
    """A late-game window the NBA states in seconds of its 12-minute quarter, scaled to this
    game's quarter: the same share of the period (user, 2026-12-28: game length is
    flexible). A 12-minute game gets the NBA's value; two-minute quarters get a sixth of
    it. Overtime uses the same window as regulation, as the NBA's last 2:00 does. Only
    windows that say how late it is scale; the shot clock and the time it takes to get a
    shot up are real seconds and do not."""
    return nba_seconds * PERIOD_SECONDS / NBA_PERIOD_SECONDS


def late_in_game(game: GameClock, tick_hz: int) -> bool:
    """The last STOP_ON_MAKES_SECONDS (scaled) of the 4th period or an overtime."""
    return game.period >= PERIODS and \
        game.left <= late_seconds(STOP_ON_MAKES_SECONDS) * tick_hz


def stops(game: GameClock, events: list[Event], tick_hz: int) -> bool:
    """A whistle this tick, or a make late in the game: the clock stops."""
    return any(isinstance(e, WHISTLES) for e in events) or (
        late_in_game(game, tick_hz) and any(isinstance(e, ShotMade) for e in events))


def tick_clock(state: GameState, events: list[Event], tick_hz: int) -> GameClock:
    """The game clock after this tick: stopped by a whistle or a late make, started by a
    touch in bounds, and run down a tick while it runs."""
    game = state.game
    if stops(game, events, tick_hz):
        running = False
    else:
        running = game.running or isinstance(state.ball, BallHeld)
    left = max(0, game.left - 1) if running else game.left
    return replace(game, left=left, running=running)


def starts_period(game: GameClock, period: int) -> Team:
    """Who has the ball to start `period`."""
    return game.opening.opponent if period in (2, 3) else game.opening


def run_game_clock(state: GameState, events: list[Event],
                   tick_hz: int) -> tuple[GameState, list[Event]]:
    """Run the clock a tick over this tick's `events`; end the period at its buzzer, once
    any shot in the air has come down; start the next or end the game."""
    if state.game is None or state.game.final:
        return state, []
    game = tick_clock(state, events, tick_hz)
    state = replace(state, game=game)
    if game.left > 0 or isinstance(state.ball, BallShot | BallAtLine | BallFreeThrow):
        return state, []
    home, away = state.score.home, state.score.away
    ended = PeriodEnded(state.tick, game.period, home, away)
    log.debug("tick %d end of period %d: %d-%d", state.tick, game.period, home, away)
    if game.period >= PERIODS and home != away:
        return replace(state, game=replace(game, final=True), shot_clock_ends=None), \
            [ended, GameOver(state.tick, home, away)]
    period = game.period + 1
    state, started = _throw_in(state, starts_period(game, period))
    left = math.ceil(period_seconds(period) * tick_hz)
    return replace(state, game=replace(game, period=period, left=left, running=False),
                   team_fouls=TeamFouls()), [ended, started]


def _throw_in(state: GameState, team: Team) -> tuple[GameState, PossessionStarted]:
    """`team` takes the ball out under the rim it defends, its man nearest it inbounding."""
    rim = BASKETS[team.opponent]
    spot = inbound_spot(rim, 1.0)
    inbounder = min(state.team(team), key=lambda p: p.position.distance_to(spot))
    state = change_possession(state, team, inbounder.id)
    ball = BallDead(spot, spot, state.tick, state.tick + 1, inbounder.id,
                    receiver_for(state, team, inbounder.id), spot)
    return replace(state, ball=ball), PossessionStarted(state.tick, str(team), state.possession)
