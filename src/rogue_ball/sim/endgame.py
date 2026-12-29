"""Playing the score and the clock: what a coach changes when the game, not the possession,
is what's at stake. The autopilot asks this module (sim/autopilot.py); it only re-weighs
the holder's options and makes the defense's foul call (`SetFoul`), the user's levers.

Offense (`adjust`, on the holder's options in expected points; None is holding):

- Run it out: ahead in the 4th or overtime with the game clock under the shot clock (the
  shot clock off, NBA rule 7-II.9: the game clock is shorter than it would show; a 14
  reset with 20 s left still runs), the game ends before his team has to shoot: he holds
  and moves it only by passing (sim/autopilot.py prices each stand against his man's
  press). Points cannot help; a miss gives the ball back.
- Milk it: ahead late (the NBA's last 2:00 of the 4th or overtime, scaled to the quarter's
  length like the clock's own late window), every second used is
  one the other team does not get. Until the shot clock is down to MILK_SHOT_SECONDS he
  takes no three and no shot under GOOD_SHOT (a layup, an open look), holding for one;
  then he plays it as any late clock, for the best look he can get.
- Last shot: tied, or behind by a basket or less (any period, or any score before the 4th),
  with the game clock under the shot clock, nobody else gets the ball if he times it: he
  holds until LAST_SHOT_SECONDS, then attacks.
  Down three he needs a three: from THREE_ONLY_SECONDS no two is worth taking.
- Hurry: behind late by more than one score with too little time to wait (TRIP_SECONDS a
  score he needs), he takes the first good look: holding is worth no more than HURRY_REST.
- Two for one: with TWO_FOR_ONE game seconds left (end of any period), shooting now leaves
  the other team its full trip and his team a last one; he takes the first good look. Every
  study puts the window in the last 30-40 s; a shot by 28 s leaves time for the last trip
  (Sasan and Swartzentruber 2024, arXiv 2412.08840; kenpom.com, "Investigating the value
  of two-for-ones": worth about a quarter possession).

Defense (`foul_call`): behind in the 4th or overtime, once the leader can run out the clock
(the game clock under its shot clock, FOUL_EARLY seconds of slack), stopping the clock is
the only way back: foul, at once, whoever has it unless a worse free-throw shooter is
holding it with FOUL_PICK_SECONDS to spare. Not when the deficit is past catching
(CATCH_UP points a score, EXCHANGE_SECONDS an exchange). Up three in the last
UP_THREE_SECONDS, foul before the shot: two free throws cannot tie (Annis 2006, Journal of
Quantitative Analysis in Sports, finds fouling the better choice; a later NBA study
finds little difference either way). Up four or more, never.

Only the milking window scales with the quarter. The rest are real seconds: the time a
trip, a shot or a foul-and-free-throws exchange takes, set against the 24 s shot clock
(which the user keeps unscaled; off only when the game clock is shorter, 7-II.9).
"""

import math

from rogue_ball import court
from rogue_ball.sim.commands import Command, Drive, Pass, PostMove, PostUp, Shoot, ShotFake
from rogue_ball.sim.free_throw import free_throw_odds
from rogue_ball.sim.periods import PERIODS, game_seconds_left, late_seconds
from rogue_ball.sim.shot_clock import SHOT_CLOCK_SECONDS, remaining
from rogue_ball.sim.state import BallHeld, FoulCall, GameState, Player, Team

MILK_SECONDS = 120.0  # NBA seconds: the last 2:00, scaled to the quarter (periods.late_seconds)
MILK_SHOT_SECONDS = 8.0  # placeholder: shot-clock seconds from which a leader shoots freely
GOOD_SHOT = 1.3  # placeholder expected points: a look worth taking early while milking
HOLD = 10.0  # holding, when only holding wins: above any option
LAST_SHOT_SECONDS = 6.0  # placeholder: game seconds at which the last shot is started
THREE_ONLY_SECONDS = 10.0  # placeholder: down three, from here only a three will do
TRIP_SECONDS = 12.0  # placeholder: game seconds a score needs (a trip and a foul back)
TWO_FOR_ONE = (28.0, 36.0)  # game seconds: shoot early to get the period's last trip too
HURRY_REST = 0.5  # holding's worth in a hurry: sim/autopilot.py's CLOCK_PAR (measured)
FOUL_EARLY = 2.0  # seconds of game clock over the leader's shot clock at which to foul
FOUL_PICK_SECONDS = 12.0  # placeholder: with more left, wait for a worse shooter to have it
FOUL_PICK_EDGE = 0.1  # free-throw odds: a man this much worse is worth waiting for
UP_THREE_SECONDS = 5.0  # placeholder: up three, foul before the shot from here
CATCH_UP = 3  # points a trip can get back, at best
EXCHANGE_SECONDS = 8.0  # placeholder: free throws at one end and a quick trip at the other


def _margin(state: GameState, team: Team) -> int:
    return state.score[team] - state.score[team.opponent]


def _final(state: GameState) -> bool:
    return state.game.period >= PERIODS


def shot_left(state: GameState, tick_hz: int) -> float | None:
    """Shot-clock seconds the offense has, or will start with on its next catch; None if it
    is off for the rest of the trip (the game clock runs out first, NBA rule 7-II.9)."""
    left = remaining(state, tick_hz)
    if left is not None:
        return left
    start = state.shot_clock_next or SHOT_CLOCK_SECONDS
    game = game_seconds_left(state, tick_hz)
    if isinstance(state.ball, BallHeld) or (game is not None and game <= start):
        return None
    return start


def runs_out(state: GameState, tick_hz: int) -> bool:
    """The game clock runs out before the offense's shot clock does."""
    shot = shot_left(state, tick_hz)
    return shot is None or game_seconds_left(state, tick_hz) <= shot


def mode(state: GameState, team: Team, tick_hz: int) -> str | None:
    """How `team`'s offense plays the clock now (see the module docstring), or None."""
    if state.game is None or state.game.final:
        return None
    seconds = game_seconds_left(state, tick_hz)
    margin = _margin(state, team)
    final = _final(state)
    if final and margin > 0:
        if runs_out(state, tick_hz):
            return "run out"
        return "milk" if seconds <= late_seconds(MILK_SECONDS) else None
    if runs_out(state, tick_hz) and (not final or margin >= -CATCH_UP):
        return "last shot"
    if final and margin < 0 and seconds <= math.ceil(-margin / CATCH_UP) * TRIP_SECONDS:
        return "hurry"
    if TWO_FOR_ONE[0] <= seconds <= TWO_FOR_ONE[1]:
        return "two for one"
    return None


def _three(state: GameState, holder: Player) -> bool:
    return court.is_three_point(holder.position, state.basket)


def _no_attack(values: dict) -> dict:
    """Only holding and moving it on. HOLD puts holding above any option; the computer
    then prices the stand against its risk (sim/autopilot.py `_hold_out`)."""
    kept = {o: v for o, v in values.items() if isinstance(o, Pass)}
    return {None: HOLD, **kept}


def adjust(state: GameState, holder: Player, values: dict[Command | None, float],
           tick_hz: int) -> dict[Command | None, float]:
    """The holder's options re-weighed for the score and the clock."""
    how = mode(state, holder.team, tick_hz)
    if how is None:
        return values
    seconds = game_seconds_left(state, tick_hz)
    if how == "run out":
        return _no_attack(values)
    if how == "milk":
        shot = shot_left(state, tick_hz)
        if shot is not None and shot <= MILK_SHOT_SECONDS:
            return values
        shoot = Shoot(holder.id)
        values = dict(values)
        if shoot in values and (_three(state, holder) or values[shoot] < GOOD_SHOT):
            del values[shoot]
        values.pop(ShotFake(holder.id), None)
        values[None] = max(values.get(None, 0.0), HURRY_REST)
        return values
    if how == "last shot":
        if seconds > LAST_SHOT_SECONDS:
            return _no_attack(values)
        return _down_three(state, holder, values, tick_hz)
    values = dict(values)  # hurry, two for one: the first good look
    if None in values:
        values[None] = min(values[None], HURRY_REST)
    return _down_three(state, holder, values, tick_hz)


def needs_three(state: GameState, team: Team, tick_hz: int) -> bool:
    """`team` is down three in the 4th or overtime with THREE_ONLY_SECONDS or less: only
    a three ties it (sim/autopilot.py then skips its end-of-clock heave from inside the
    arc and hunts a three instead)."""
    if state.game is None or state.game.final or not _final(state):
        return False
    return (_margin(state, team) == -3
            and game_seconds_left(state, tick_hz) <= THREE_ONLY_SECONDS)


def _down_three(state: GameState, holder: Player, values: dict, tick_hz: int) -> dict:
    """Down three with THREE_ONLY_SECONDS or less, a two does not tie: no two, no drive,
    no post-up, and a pass to a man inside the arc is only the possession going on (at
    most HURRY_REST): his look is a two (user log 2026-12-28, Q4 tick 10655: down three,
    the ball went inside to a 13-ft two that was made and lost by one)."""
    if not needs_three(state, holder.team, tick_hz):
        return values
    twos = (Drive, PostMove, PostUp)
    kept = {}
    for o, v in values.items():
        if isinstance(o, twos) or (isinstance(o, Shoot) and not _three(state, holder)):
            continue
        if isinstance(o, Pass) and not court.is_three_point(state.player(o.receiver).position,
                                                           state.basket):
            v = min(v, HURRY_REST)
        kept[o] = v
    return kept


def holding_for(state: GameState, team: Team, tick_hz: int) -> float | None:
    """Game seconds `team` means to hold before it attacks, while only holding and moving
    it on are in play (`_no_attack`): to the horn running it out, to LAST_SHOT_SECONDS
    waiting for the last shot; None otherwise. sim/autopilot.py prices a stand over it."""
    how = mode(state, team, tick_hz)
    seconds = game_seconds_left(state, tick_hz)
    if how == "run out":
        return seconds
    if how == "last shot" and seconds > LAST_SHOT_SECONDS:
        return seconds - LAST_SHOT_SECONDS
    return None


def running_out(state: GameState, team: Team, tick_hz: int) -> bool:
    """`team` should not shoot at all: it is running out the clock or waiting for its
    last shot (sim/autopilot.py skips its end-of-clock heave and its break attack)."""
    how = mode(state, team, tick_hz)
    return how == "run out" or (how == "last shot"
                                and game_seconds_left(state, tick_hz) > LAST_SHOT_SECONDS)


def foul_call(state: GameState, team: Team, tick_hz: int) -> FoulCall:
    """Whether `team`, on defense, should foul on purpose now, and whom."""
    if state.game is None or state.game.final or not _final(state):
        return FoulCall()
    seconds = game_seconds_left(state, tick_hz)
    margin = _margin(state, team)
    if margin == CATCH_UP and seconds <= UP_THREE_SECONDS:
        return FoulCall(True)
    if margin >= 0:
        return FoulCall()
    shot = shot_left(state, tick_hz)
    leader_can_wait = shot is None or seconds <= shot + FOUL_EARLY
    catchable = -margin <= CATCH_UP * (1 + int(seconds // EXCHANGE_SECONDS))
    if not (leader_can_wait and catchable):
        return FoulCall()
    return FoulCall(True, _pick(state, team, seconds))


def _pick(state: GameState, team: Team, seconds: float) -> int | None:
    """Their worst free-throw shooter's slot, if he is worth waiting for, else None."""
    if seconds <= FOUL_PICK_SECONDS or not isinstance(state.ball, BallHeld):
        return None
    them = state.team(team.opponent)
    worst = min(them, key=free_throw_odds)
    holder = state.player(state.ball.holder)
    if free_throw_odds(holder) - free_throw_odds(worst) < FOUL_PICK_EDGE:
        return None
    return int(worst.id.rsplit("-", 1)[1])
