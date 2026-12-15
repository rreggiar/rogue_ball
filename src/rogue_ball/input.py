"""Map key presses to sim commands through a rebindable keymap. Pure; no pygame.

Keys are named as `pygame.key.name` reports them ("1", "q", "space", ...), so a keymap
can later be loaded from a settings file without touching this module.
"""

from dataclasses import dataclass

from rogue_ball.sim.commands import Command, Pass
from rogue_ball.sim.state import BallHeld, GameState, Team


@dataclass(frozen=True)
class PassTo:
    """Input action: pass to the teammate wearing this number (1-5)."""

    slot: int


Action = PassTo

DEFAULT_KEYMAP: dict[str, Action] = {str(n): PassTo(n) for n in range(1, 6)}


def action_to_command(state: GameState, action: Action, user_team: Team) -> Command | None:
    """Turn an input action into a sim command, or None if it makes no sense right now."""
    if isinstance(action, PassTo):
        if not isinstance(state.ball, BallHeld):
            return None
        holder = state.player(state.ball.holder)
        target = f"{user_team}-{action.slot}"
        if holder.team is not user_team or target == holder.id:
            return None
        return Pass(holder.id, target)
    return None
