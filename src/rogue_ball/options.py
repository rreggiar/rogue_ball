"""The user's on-ball choices right now, as key + label lines for the HUD. Pure; no pygame.

Labels take their key from the keymap, so rebinding a key changes what the panel shows.
An action with no key bound is left out.
"""

from dataclasses import dataclass

from rogue_ball.input import Action, AttackRim, CallDefense, PassTo, Quit, TakeShot, TogglePause
from rogue_ball.sim.commands import Command, Drive, Pass, SetDefense, Shoot
from rogue_ball.sim.shooting import shot_odds
from rogue_ball.sim.state import BallHeld, GameState, Scheme, Team


@dataclass(frozen=True)
class Option:
    key: str
    label: str


def key_for(keymap: dict[str, Action], action: Action) -> str | None:
    return next((k for k, a in keymap.items() if a == action), None)


def _nearest_defender(state: GameState, player_id: str) -> float:
    p = state.player(player_id)
    return min(d.position.distance_to(p.position) for d in state.team(p.team.opponent))


def on_ball_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    if not isinstance(state.ball, BallHeld):
        return []
    holder = state.player(state.ball.holder)
    if holder.team is not user_team:
        return []
    odds = shot_odds(state, holder.id)
    choices: list[tuple[Action, str]] = [
        (TakeShot(), f"shoot: {odds.zone} {odds.probability:.0%}"),
        (AttackRim(), "drive to the rim"),
    ]
    for mate in state.team(user_team):
        if mate.id != holder.id:
            slot = int(mate.id.split("-")[1])
            gap = _nearest_defender(state, mate.id)
            choices.append((PassTo(slot), f"pass to {slot}: defender {gap:.0f} ft"))
    options = []
    for action, label in choices:
        key = key_for(keymap, action)
        if key is not None:
            options.append(Option(key, label))
    return options


def defense_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    """The defensive calls, while the user's team is on defense; the current one is marked."""
    if state.offense is user_team:
        return []
    current = state.calls[user_team]
    options = []
    for scheme in Scheme:
        key = key_for(keymap, CallDefense(scheme))
        if key is not None:
            options.append(Option(key, f"{scheme} (current)" if scheme is current else str(scheme)))
    return options


def hint_line(keymap: dict[str, Action]) -> str:
    """App keys (pause, quit) for the bottom hint, read from the keymap."""
    parts = [(key_for(keymap, TogglePause()), "pause"), (key_for(keymap, Quit()), "quit")]
    return "   ".join(f"{k.upper()} {what}" for k, what in parts if k is not None)


def command_label(cmd: Command) -> str:
    """Short text for a queued command."""
    match cmd:
        case Pass():
            return f"pass to {cmd.receiver.split('-')[1]}"
        case Shoot():
            return "shoot"
        case Drive():
            return "drive"
        case SetDefense():
            return f"defense: {cmd.scheme}"
    return repr(cmd)
