"""Assists: bookkeeping of who set up a made basket. Reads the tick's events; decides nothing.

The NBA credits an assist for a pass that leads directly to a basket. Here that is measured,
not judged. A made field goal is assisted (`Assisted`, emitted right after its `ShotMade`)
when all of these hold:

- the scorer's last catch came from a teammate: a pass (`PassCaught`, an inbound pass
  included) or a hand-off (`HandedOff`);
- he let the shot go within ASSIST_WINDOW of that catch;
- he did not make his own shot after it: no `BeatenOnBall` (he beat his man), `DriveStarted`
  or `PostedUp` with the ball later than CATCH_AND_GO after the catch (a drive on the catch,
  and beating the closeout on it, is the attack the pass made), and no called isolation
  for him (a running iso play casting him as its handler);
- the possession was unbroken from the catch to the basket: no shot by anyone else, no miss
  or block, rebound, turnover, foul shot, end of period or change of possession.

A free throw is never assisted; an and-one basket can be (its `ShotMade` comes before the
free throw). The chance is kept on `GameState.assist`.
"""

import logging
from collections.abc import Iterable

from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import (
    Assisted,
    Backcourt,
    BallStripped,
    BeatenOnBall,
    DefensiveThreeSeconds,
    DriveStarted,
    Event,
    FiveSeconds,
    FreeThrow,
    GameOver,
    HandedOff,
    KnockedLoose,
    LooseBallRecovered,
    OutOfBounds,
    PassCaught,
    PassDeflected,
    PassStolen,
    PeriodEnded,
    PossessionStarted,
    PostedUp,
    Rebound,
    ShotBlocked,
    ShotClockViolation,
    ShotMade,
    ShotMissed,
    ShotTaken,
    ThreeSeconds,
)
from rogue_ball.sim.state import AssistChance, GameState

log = logging.getLogger(__name__)

ASSIST_WINDOW = 3.0  # placeholder seconds, catch to release: longer is his own shot
CATCH_AND_GO = 1.0  # placeholder seconds after the catch: an attack begun by then is the pass's

# Any of these between the catch and the basket breaks the chain.
BREAKS = (Rebound, LooseBallRecovered, ShotMissed, ShotBlocked, PassStolen, BallStripped,
          KnockedLoose, PassDeflected, ShotClockViolation, FiveSeconds, ThreeSeconds, OutOfBounds, Backcourt, DefensiveThreeSeconds, FreeThrow,
          PeriodEnded, GameOver, PossessionStarted)


def _created(event: Event, chance: AssistChance, tick_hz: int) -> bool:
    """`event` is the scorer making his own shot, past the attack the pass made."""
    match event:
        case BeatenOnBall(holder=who) | DriveStarted(player=who):
            pass
        case PostedUp(player=who, ball=True):
            pass
        case _:
            return False
    return who == chance.scorer and event.tick - chance.caught > CATCH_AND_GO * tick_hz


def _on_iso(state: GameState, chance: AssistChance) -> bool:
    """The scorer is the handler of a called isolation that is running."""
    play = state.play
    return play is not None and play.play.category == "iso" and play.cast[0] == chance.scorer


def _assisted(chance: AssistChance, shooter: str, tick_hz: int) -> bool:
    return (chance.scorer == shooter and chance.shot is not None and chance.created is None
            and chance.shot - chance.caught <= ASSIST_WINDOW * tick_hz)


def track_assists(state: GameState, events: Iterable[Event],
                  tick_hz: int) -> tuple[GameState, list[Event]]:
    """The tick's events with an `Assisted` after each assisted `ShotMade`, and the state
    with the assist chance carried on."""
    chance = state.assist
    out: list[Event] = []
    for e in events:
        out.append(e)
        match e:
            case PassCaught(passer=passer, receiver=receiver) | HandedOff(giver=passer, receiver=receiver):
                chance = AssistChance(passer, receiver, e.tick)
            case ShotMade(shooter=shooter) if chance is not None:
                if _assisted(chance, shooter, tick_hz):
                    out.append(Assisted(e.tick, chance.passer, shooter))
                    log.debug("tick %d: %s assists %s (caught %d, shot %d)", e.tick,
                              chance.passer, shooter, chance.caught, chance.shot)
                chance = None
            case ShotTaken(shooter=shooter) if chance is not None:
                chance = replace(chance, shot=e.tick) if shooter == chance.scorer else None
            case _ if isinstance(e, BREAKS):
                chance = None
            case _ if chance is not None and chance.created is None and _created(e, chance, tick_hz):
                chance = replace(chance, created=e.tick)
    if chance is not None and chance.created is None and _on_iso(state, chance):
        chance = replace(chance, created=state.tick)
    if chance is not state.assist:
        state = replace(state, assist=chance)
    return state, out
