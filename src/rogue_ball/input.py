"""Map key presses to actions through a rebindable keymap. Pure; no pygame.

Sim actions (`PassTo`, `TakeShot`, `AttackRim`) become sim commands via `action_to_command`;
app actions (`TogglePause`, `Quit`) are handled by the app itself.

Keys are named as `pygame.key.name` reports them ("1", "q", "space", ...), so a keymap
can later be loaded from a settings file without touching this module.
"""

from dataclasses import dataclass

from rogue_ball.sim.commands import Command, Drive, Pass, Shoot
from rogue_ball.sim.state import BallHeld, GameState, Team


@dataclass(frozen=True)
class PassTo:
    """Input action: pass to the teammate wearing this number (1-5)."""

    slot: int


@dataclass(frozen=True)
class TakeShot:
    """Input action: the ball-handler shoots."""


@dataclass(frozen=True)
class AttackRim:
    """Input action: the ball-handler drives to the rim."""


@dataclass(frozen=True)
class TogglePause:
    """App action: pause or resume the sim clock."""


@dataclass(frozen=True)
class Quit:
    """App action: close the game."""


SimAction = PassTo | TakeShot | AttackRim
AppAction = TogglePause | Quit
Action = SimAction | AppAction

DEFAULT_KEYMAP: dict[str, Action] = {
    **{str(n): PassTo(n) for n in range(1, 6)},
    "s": TakeShot(),
    "d": AttackRim(),
    "space": TogglePause(),
    "escape": Quit(),
}


def action_to_command(state: GameState, action: SimAction, user_team: Team) -> Command | None:
    """Turn an input action into a sim command, or None if it makes no sense right now."""
    if not isinstance(state.ball, BallHeld):
        return None
    holder = state.player(state.ball.holder)
    if holder.team is not user_team:
        return None
    if isinstance(action, TakeShot):
        return Shoot(holder.id)
    if isinstance(action, AttackRim):
        return Drive(holder.id)
    target = f"{user_team}-{action.slot}"
    return None if target == holder.id else Pass(holder.id, target)
