"""Who handles the ball: each team's primary and secondary handler, a standing coach's call
(`SetHandlers`, by slot; 1 and 2 by default).

The sim reads the call wherever a team needs a handler: the primary is the outlet man in
transition (sim/breaks.py) and receives every throw-in, after a make, a five-second count
or a shot-clock violation (sim/inbound.py, sim/shot_clock.py); the secondary receives it
when the primary is the one taking it out. Both teams set it with the same command.
"""

from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import SetHandlers
from rogue_ball.sim.events import CommandRejected, Event, HandlersSet
from rogue_ball.sim.state import GameState, Team

SLOTS = range(1, 6)


def primary(state: GameState, team: Team) -> str:
    """The id of `team`'s primary handler."""
    return f"{team}-{state.handlers[team][0]}"


def secondary(state: GameState, team: Team) -> str:
    """The id of `team`'s secondary handler."""
    return f"{team}-{state.handlers[team][1]}"


def receiver_for(state: GameState, team: Team, inbounder: str) -> str:
    """Who `team` throws it in to: its primary handler, or its secondary if the primary is
    the `inbounder`."""
    first = primary(state, team)
    return first if first != inbounder else secondary(state, team)


def apply_handlers_call(state: GameState, cmd: SetHandlers) -> tuple[GameState, Event]:
    if cmd.primary not in SLOTS or cmd.secondary not in SLOTS or cmd.primary == cmd.secondary:
        return state, CommandRejected(state.tick, repr(cmd),
                                      "handlers must be two different slots 1-5")
    state = replace(state, handlers=state.handlers.set(cmd.team, (cmd.primary, cmd.secondary)))
    return state, HandlersSet(state.tick, str(cmd.team), cmd.primary, cmd.secondary)
