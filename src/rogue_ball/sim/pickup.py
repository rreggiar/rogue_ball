"""Pickup points: a coach's standing call, opponent by opponent, of how far from the rim
his defenders meet that man in man (`SetPickup`).

The default is at the arc (ARC): a defender gets back and waits for his man a step outside
the three-point line, on the ball and off it, in the break and the half court, instead of
running out to meet him wherever he is (user report, eyes.jsonl: the ball's defender stood
3.4 ft off it however deep it was, 37 ft out with the ball 40-45 ft out, and the break
picked the ball up at half court for everyone). A shooter dangerous from deep is picked up
HIGH, or at HALF court; a man who cannot shoot from there is let come.

It is the coach's counter to one man; the team's pressure call (sim/defense.py
`defender_pressure`) is how tightly all of them guard. Where a defender's spot lies past
his man's pickup point it is pulled in along its line to the rim (`defense.no_deeper`):
he still plays his man, just from no deeper than that. Off the ball he waits inside it, as
deep as he can and still meet his man there (`defense.waiting_point`; user log move.jsonl:
met at the point, all five stood on one line at the arc). It does not hold back what other
calls send out: screen coverage, the deny, a trap, the full-court press.
"""

from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import SetPickup
from rogue_ball.sim.events import CommandRejected, Event, PickupSet
from rogue_ball.sim.state import GameState, Pickup, Player

SLOTS = range(1, 6)
PICKUP_DEPTH = {  # feet from the rim
    Pickup.ARC: 28.0,  # a step outside the top of the arc (23.75 ft)
    Pickup.HIGH: 34.0,
    Pickup.HALF: 40.0,  # about half court (41.75 ft from the rim)
}


def pickup_depth(state: GameState, man: Player) -> float:
    """Feet from the rim: no deeper than this do `man`'s defenders meet him."""
    slot = int(man.id.rsplit("-", 1)[1])
    return PICKUP_DEPTH[state.pickups[man.team.opponent][slot - 1]]


def apply_pickup_call(state: GameState, cmd: SetPickup) -> tuple[GameState, Event]:
    if cmd.man not in SLOTS:
        return state, CommandRejected(state.tick, repr(cmd), "pickups are slots 1-5")
    calls = list(state.pickups[cmd.team])
    calls[cmd.man - 1] = cmd.pickup
    calls = tuple(calls)
    state = replace(state, pickups=state.pickups.set(cmd.team, calls))
    return state, PickupSet(state.tick, str(cmd.team), cmd.man, str(cmd.pickup))


def pickups_text(calls: tuple[Pickup, ...]) -> str:
    """The calls for the panels and the log, e.g. "2 high, 5 half court"; "at the arc" if
    none differ from the default."""
    called = [f"{m} {p}" for m, p in zip(SLOTS, calls, strict=True) if p is not Pickup.ARC]
    return ", ".join(called) or str(Pickup.ARC)
