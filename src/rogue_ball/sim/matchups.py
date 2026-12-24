"""Called matchups: a coach's standing call of who guards whom in man (`SetMatchup`).

Each defender slot may be called on one of the opponent's slots, or left to the natural
matchup (None, the default). The calls stay one man per defender: calling a defender onto
a man hands whoever was called on that man the defender's old call.

The call holds the way the natural matchup does, by the same mechanics:
- The break deals men by the race (sim/transition.py `match_up`), a called man CALL_PULL
  cheaper: a defender takes his called man when it costs him little of the race, not
  when it would leave an open man running past him.
- Once the break or a switch, a help rotation or a scramble has crossed it, the defenders
  get back to their called men as they get back to their natural ones (sim/swaps.py): the
  match-up call, a crossed pair's paths crossing, a screen between their men
  (sim/defense.py `switches`).
  All three price a deal by `fit`: the misfit (sim/mismatch.py), less CALLED for a
  defender on his called man, so a deal that keeps a call beats any that breaks one, and a
  called defender is never traded off his man for size. How soon he gets back is the
  defenders' awareness and discipline, as before; he never leaves the ball to do it.
The break and broken plays may cross a call for a while; in a zone it does nothing.
"""

from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import SetMatchup
from rogue_ball.sim.events import CommandRejected, Event, MatchupSet
from rogue_ball.sim.mismatch import CROSSED, misfit
from rogue_ball.sim.state import GameState, Player

SLOTS = range(1, 6)
CALLED = 5.0  # placeholder seconds of misfit a called matchup outweighs: more than any size gap


def _slot(player_id: str) -> int:
    return int(player_id.rsplit("-", 1)[1])


def called_man(state: GameState, defender: Player) -> str | None:
    """The id of the man `defender` is called on, or None."""
    slot = state.matchups[defender.team][_slot(defender.id) - 1]
    return None if slot is None else f"{defender.team.opponent}-{slot}"


def fit(state: GameState, defender: Player, man: Player) -> float:
    """Seconds: the misfit of `defender` on `man` (`mismatch.misfit`), less CALLED if he is
    the man `defender` is called on."""
    return misfit(defender, man) - (CALLED if called_man(state, defender) == man.id else 0.0)


def fits_crossed(state: GameState, a: Player, x: Player, b: Player, y: Player) -> bool:
    """`a` on `x` and `b` on `y` would each rather have the other's man, by `fit`: the
    natural cross (`mismatch.crossed`), or a called man to get back to."""
    return fit(state, a, x) + fit(state, b, y) - fit(state, a, y) - fit(state, b, x) >= CROSSED


def apply_matchup_call(state: GameState, cmd: SetMatchup) -> tuple[GameState, Event]:
    if cmd.defender not in SLOTS or (cmd.man is not None and cmd.man not in SLOTS):
        return state, CommandRejected(state.tick, repr(cmd), "matchups are slots 1-5")
    calls = list(state.matchups[cmd.team])
    old = calls[cmd.defender - 1]
    if cmd.man is not None and cmd.man in calls:
        calls[calls.index(cmd.man)] = old  # whoever had him takes the defender's old call
    calls[cmd.defender - 1] = cmd.man
    calls = tuple(calls)
    state = replace(state, matchups=state.matchups.set(cmd.team, calls))
    return state, MatchupSet(state.tick, str(cmd.team), calls)


def matchups_text(calls: tuple[int | None, ...]) -> str:
    """The calls for the panels and the log, e.g. "2 on 5, 5 on 2"; "natural" if none."""
    called = [f"{d} on {m}" for d, m in zip(SLOTS, calls, strict=True) if m is not None]
    return ", ".join(called) or "natural"
