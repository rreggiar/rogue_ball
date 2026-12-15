"""The user's on-ball choices right now, as key + label lines for the HUD. Pure; no pygame.

Labels take their key from the keymap, so rebinding a key changes what the panel shows.
An action with no key bound is left out. A pass a defender would jump is marked
"lane risk" (the same read the sim makes when the ball is thrown).
"""

from dataclasses import dataclass

from rogue_ball.input import (
    Action,
    AttackRim,
    CallDefense,
    CallPressure,
    PassTo,
    Quit,
    SendCut,
    TakeShot,
    TogglePause,
)
from rogue_ball.sim.commands import Command, Cut, Drive, Pass, SetDefense, SetPressure, Shoot
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.shooting import shot_odds
from rogue_ball.sim.state import BallHeld, GameState, Pressure, Scheme, Team
from rogue_ball.sim.step import TICK_HZ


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
    mates = [m for m in state.team(user_team) if m.id != holder.id]
    for mate in mates:
        slot = int(mate.id.split("-")[1])
        label = f"pass to {slot}: defender {_nearest_defender(state, mate.id):.0f} ft"
        if lane_risk(state, holder.id, mate.id, TICK_HZ) is not None:
            label += ", lane risk"
        choices.append((PassTo(slot), label))
    options = []
    for action, label in choices:
        key = key_for(keymap, action)
        if key is not None:
            options.append(Option(key, label))
    cuts = [(key_for(keymap, SendCut(int(m.id.split("-")[1]))), m.id.split("-")[1]) for m in mates]
    cuts = [(k, slot) for k, slot in cuts if k is not None]
    if cuts:
        options.append(Option("/".join(k for k, _ in cuts),
                              "back-cut " + "/".join(slot for _, slot in cuts)))
    return options


def defense_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    """The defensive calls (scheme, then pressure), while the user's team is on defense;
    the current scheme and pressure are marked."""
    if state.offense is user_team:
        return []
    choices = [(CallDefense(s), str(s), s is state.calls[user_team]) for s in Scheme]
    choices += [(CallPressure(p), str(p), p is state.calls.pressure(user_team)) for p in Pressure]
    options = []
    for action, label, current in choices:
        key = key_for(keymap, action)
        if key is not None:
            options.append(Option(key, f"{label} (current)" if current else label))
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
        case Cut():
            return f"cut {cmd.player.split('-')[1]}"
        case SetDefense():
            return f"defense: {cmd.scheme}"
        case SetPressure():
            return f"pressure: {cmd.pressure}"
    return repr(cmd)
