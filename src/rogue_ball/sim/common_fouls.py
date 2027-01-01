"""Common fouls: personal fouls off the shot, committed on purpose (`SetFoul`), and the
team fouls that put the other team in the bonus.

A team trailing late fouls to stop the clock and get the ball back; a team up three in the
last seconds may foul before the shot so the other team cannot tie with a three (see
sim/endgame.py for when the coach calls it). The call is the user's lever and the
computer's alike: with it on, the defense's man nearest the holder goes at him
(`chase_to_foul`) and fouls him once he is within reach, half his wingspan, and not
gathering a shot (a foul on the shot is a shooting foul: sim/shooting.py). Only the holder
is fouled: a foul away from the ball in the last two minutes draws a free throw and the
ball (NBA rule 12B-X), which no coach wants, so the sim has none.

Each called personal foul is a team foul (shooting fouls too). NBA rule 12B-V: a team is
allowed four team fouls a period (three in overtime) without penalty; from the next, the
team fouled shoots two (the bonus). In the last 2:00 of a period a team under its limit is
allowed one more foul without penalty, the next puts the other team in the bonus. Out of
the bonus the offense keeps the ball and throws it in, the clock held over (NBA rule
7-IV.5.a: the shot clock stays, or goes to 14 if lower) in the frontcourt; in the backcourt
it gets a fresh 24 (rule 7-IV.3). The throw-in is from the sideline nearest the foul, no
nearer the baseline than the free-throw line extended (rule 12B, penalty; sim/inbound.py
`sideline_spot`). Every common foul stops the game clock (sim/periods.py `WHISTLES`).
"""

import logging

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.bounds import in_backcourt
from rogue_ball.sim.commands import SetFoul
from rogue_ball.sim.events import CommandRejected, CommonFoul, Event, FoulSet, ShootingFoul
from rogue_ball.sim.fouls import send_to_line
from rogue_ball.sim.handlers import receiver_for
from rogue_ball.sim.hands import arm
from rogue_ball.sim.inbound import sideline_spot
from rogue_ball.sim.periods import PERIODS, late_seconds
from rogue_ball.sim.shot_clock import SHOT_CLOCK_SECONDS, held_over
from rogue_ball.sim.state import BallDead, BallHeld, FoulCall, GameState, Player

log = logging.getLogger(__name__)

PERIOD_LIMIT = 4  # team fouls a regulation period allows without penalty (rule 12B-V.a)
OVERTIME_LIMIT = 3  # in an overtime period
LATE_SECONDS = 120.0  # NBA: the last 2:00 of a period, one foul more without penalty
# (12B-V.b); scaled to the quarter's length (periods.late_seconds)
BONUS_SHOTS = 2


def apply_foul_call(state: GameState, cmd: SetFoul) -> tuple[GameState, Event]:
    if cmd.slot is not None and cmd.slot not in range(1, 6):
        return state, CommandRejected(state.tick, repr(cmd), "foul slot must be 1-5")
    call = FoulCall(cmd.on, cmd.slot if cmd.on else None)
    state = replace(state, fouls=state.fouls.set(cmd.team, call))
    return state, FoulSet(state.tick, str(cmd.team), call.on, call.slot)


def foul_text(call: FoulCall) -> str:
    """The call, as the menus and the play-by-play show it."""
    if not call.on:
        return "off"
    return "whoever has it" if call.slot is None else f"their {call.slot}"


def _late(state: GameState, tick_hz: int) -> bool:
    return state.game is not None and \
        state.game.left <= late_seconds(LATE_SECONDS) * tick_hz


def in_bonus(state: GameState, fouling, tick_hz: int) -> bool:
    """`fouling`'s next personal foul gives the other team free throws (rule 12B-V)."""
    overtime = state.game is not None and state.game.period > PERIODS
    limit = OVERTIME_LIMIT if overtime else PERIOD_LIMIT
    fouls = state.team_fouls
    return fouls[fouling] >= limit or (_late(state, tick_hz) and fouls.late(fouling) >= 1)


def count_team_fouls(state: GameState, events: list[Event], tick_hz: int) -> GameState:
    """Charge this tick's called personal fouls to the defense."""
    late = _late(state, tick_hz)
    fouls = state.team_fouls
    for e in events:
        if isinstance(e, ShootingFoul | CommonFoul):
            fouls = fouls.add(state.player(e.defender).team, late)
    return state if fouls is state.team_fouls else replace(state, team_fouls=fouls)


def _target(state: GameState) -> Player | None:
    """The holder the defense has called to foul, if he has the ball."""
    ball = state.ball
    if not isinstance(ball, BallHeld):
        return None
    call = state.fouls[state.offense.opponent]
    holder = state.player(ball.holder)
    if not call.on or (call.slot is not None and holder.id != f"{holder.team}-{call.slot}"):
        return None
    return holder


def fouler(state: GameState, holder: Player) -> Player:
    """The defender who goes to foul: the one nearest the holder."""
    return min(state.team(holder.team.opponent),
               key=lambda p: p.position.distance_to(holder.position))


def reach(defender: Player) -> float:
    """Feet, centre to centre, at which he can get a hand on a man: his arm (sim/hands.py)."""
    return arm(defender)


def chase_to_foul(state: GameState) -> GameState:
    """With the call on and its man holding the ball, the nearest defender runs at him."""
    holder = _target(state)
    if holder is None:
        return state
    man = fouler(state, holder)
    players = tuple(replace(p, target=holder.position, route=()) if p.id == man.id else p
                    for p in state.players)
    return replace(state, players=players)


def commit_foul(state: GameState, tick_hz: int) -> tuple[GameState, list[Event]]:
    """The called foul, once the fouler is within reach of the holder and the holder is
    not gathering a shot: two free throws in the bonus, else the offense's ball."""
    holder = _target(state)
    if holder is None or state.ball.shot_at is not None:
        return state, []
    man = fouler(state, holder)
    if man.position.distance_to(holder.position) > reach(man):
        return state, []
    log.debug("tick %d %s fouls %s on purpose", state.tick, man.id, holder.id)
    return personal_foul(state, holder, man, tick_hz)


def personal_foul(state: GameState, holder: Player, man: Player, tick_hz: int,
                  call: str | None = None) -> tuple[GameState, list[Event]]:
    """`man` fouls `holder` off the shot: two free throws in the bonus, else the offense's
    ball (the intentional foul above, and a contact off the shot, a block or a reach-in:
    sim/contact_fouls.py, `call` its sim/referees.py kind)."""
    bonus = in_bonus(state, man.team, tick_hz)
    at = holder.position
    shots = BONUS_SHOTS if bonus else 0
    log.debug("tick %d %s fouls %s: %d free throws", state.tick, man.id, holder.id, shots)
    event = CommonFoul(state.tick, holder.id, man.id, shots, round(at.x, 1), round(at.y, 1), call)
    if bonus:
        return send_to_line(state, holder.id, shots, tick_hz), [event]
    return _offense_keeps(state, at, tick_hz), [event]


def _defended_rim(state: GameState) -> Point:
    return court.RIGHT_RIM if state.basket == court.LEFT_RIM else court.LEFT_RIM


def _offense_keeps(state: GameState, at: Point, tick_hz: int) -> GameState:
    """Out of the bonus the offense throws it in by its man nearest the foul, from the
    sideline nearest it, no nearer the baseline than the free-throw line extended (rule
    12B): the shot clock held over, or, fouled in the backcourt, a fresh clock."""
    backcourt = in_backcourt(state, at.x)
    rim = _defended_rim(state) if backcourt else state.basket
    offense = state.offense
    inbounder = min(state.team(offense), key=lambda p: p.position.distance_to(at))
    ball = BallDead(at, at, state.tick, state.tick + 1, inbounder.id,
                    receiver_for(state, offense, inbounder.id), sideline_spot(at, rim),
                    handed=True)
    clock = SHOT_CLOCK_SECONDS if backcourt else held_over(state, tick_hz)
    return replace(state, ball=ball, play=None, shot_clock_ends=None, shot_clock_next=clock)
