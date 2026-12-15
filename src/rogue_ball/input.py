"""Map key presses to actions through a rebindable keymap. Pure; no pygame.

Sim actions (`PassTo`, `TakeShot`, `AttackRim`, `SendCut`, `CallDefense`,
`CallPressure`) become sim commands via `action_to_command`;
app actions (`TogglePause`, `Quit`) are handled by the app itself.

Keys are named as `pygame.key.name` reports them ("1", "q", "space", ...), so a keymap
can later be loaded from a settings file without touching this module.
"""

from dataclasses import dataclass

from rogue_ball.sim.commands import Command, Cut, Drive, Pass, SetDefense, SetPressure, Shoot
from rogue_ball.sim.state import BallHeld, GameState, Pressure, Scheme, Team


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
class SendCut:
    """Input action: the teammate wearing this number (1-5) back-cuts."""

    slot: int


@dataclass(frozen=True)
class CallPressure:
    """Input action: call the user's team's defensive pressure."""

    pressure: Pressure


@dataclass(frozen=True)
class CallDefense:
    """Input action: the user's team plays this scheme on defense (from now on)."""

    scheme: Scheme


@dataclass(frozen=True)
class TogglePause:
    """App action: pause or resume the sim clock."""


@dataclass(frozen=True)
class Quit:
    """App action: close the game."""


SimAction = PassTo | TakeShot | AttackRim | SendCut | CallDefense | CallPressure
AppAction = TogglePause | Quit
Action = SimAction | AppAction

DEFAULT_KEYMAP: dict[str, Action] = {
    **{str(n): PassTo(n) for n in range(1, 6)},
    "s": TakeShot(),
    "d": AttackRim(),
    **{key: SendCut(n) for n, key in enumerate("qwert", start=1)},
    "m": CallDefense(Scheme.MAN),
    "z": CallDefense(Scheme.ZONE_2_3),
    "k": CallPressure(Pressure.PACK),
    "n": CallPressure(Pressure.NORMAL),
    "p": CallPressure(Pressure.PRESS),
    "space": TogglePause(),
    "escape": Quit(),
}


def action_to_command(state: GameState, action: SimAction, user_team: Team) -> Command | None:
    """Turn an input action into a sim command, or None if it makes no sense right now."""
    if isinstance(action, CallDefense):
        return SetDefense(user_team, action.scheme)
    if isinstance(action, CallPressure):
        return SetPressure(user_team, action.pressure)
    if isinstance(action, SendCut):
        cutter = f"{user_team}-{action.slot}"
        holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
        return Cut(cutter) if state.offense is user_team and cutter != holder else None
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
