"""The user's on-ball choices right now, as key + label lines for the HUD. Pure; no pygame.

Labels take their key from the keymap, so rebinding a key changes what the panel shows.
An action with no key bound is left out. A pass a defender would jump is marked
"lane risk" (the same read the sim makes when the ball is thrown). The drive line shows the
on-ball duel odds against the nearest defender (sim/onball.py), so a mismatch is visible.
"""

from dataclasses import dataclass

from rogue_ball.input import (
    Action,
    AttackRim,
    CallBreakDefense,
    CallCoverage,
    CallDefense,
    CallGlass,
    CallPressure,
    CycleHelp,
    CycleInbounder,
    PassTo,
    PickHandlers,
    PullOut,
    Quit,
    SearchAlignments,
    SearchDefense,
    SearchPlays,
    SendCut,
    TakeShot,
    ToggleBoxScore,
    ToggleCallouts,
    TogglePace,
    TogglePause,
)
from rogue_ball.sim.breaks import numbers, outlet_man, wants_outlet
from rogue_ball.sim.commands import (
    CallPlay,
    Command,
    Cut,
    Drive,
    Pass,
    PullBack,
    SetAlignment,
    SetBreakDefense,
    SetCoverage,
    SetDefense,
    SetDeny,
    SetDouble,
    SetGlass,
    SetHandlers,
    SetHelp,
    SetInbounder,
    SetPace,
    SetPressure,
    Shoot,
)
from rogue_ball.sim.inbound import COUNT_SECONDS, count
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.onball import duel_odds, in_post
from rogue_ball.sim.shooting import shot_odds
from rogue_ball.sim.state import (
    BallHeld,
    BallOut,
    BreakDefense,
    Coverage,
    GameState,
    Glass,
    Pressure,
    Scheme,
    Team,
)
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


def _pass_choice(state: GameState, passer: str, mate: str, verb: str) -> tuple[Action, str]:
    slot = int(mate.split("-")[1])
    label = f"{verb} to {slot}: defender {_nearest_defender(state, mate):.0f} ft"
    if lane_risk(state, passer, mate, TICK_HZ) is not None:
        label += ", lane risk"
    return PassTo(slot), label


def _drive_label(state: GameState, holder_id: str) -> str:
    """'drive at 5: beat 34%, strip 0.4%': per-duel odds against the nearest defender;
    'post up at 5: ...' close to the rim, where the post odds apply."""
    holder = state.player(holder_id)
    defender = min(state.team(holder.team.opponent),
                   key=lambda d: d.position.distance_to(holder.position))
    post = in_post(state, holder)
    odds = duel_odds(defender, holder, post)
    return (f"{'post up' if post else 'drive'} at {defender.id.split('-')[1]}: "
            f"beat {odds.beaten:.0%}, strip {odds.strip:.1%}")


def _keyed(keymap: dict[str, Action], choices: list[tuple[Action, str]]) -> list[Option]:
    keyed = ((key_for(keymap, action), label) for action, label in choices)
    return [Option(key, label) for key, label in keyed if key is not None]


def on_ball_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    if isinstance(state.ball, BallOut):
        inbounder = state.player(state.ball.inbounder)
        if inbounder.team is not user_team:
            return []
        left = max(0.0, COUNT_SECONDS - count(state, TICK_HZ))
        return [Option("", f"count: {left:.1f} s left")] + _keyed(
            keymap, [_pass_choice(state, inbounder.id, m.id, "inbound")
                     for m in state.team(user_team) if m.id != inbounder.id])
    if not isinstance(state.ball, BallHeld):
        return []
    holder = state.player(state.ball.holder)
    if holder.team is not user_team:
        return []
    odds = shot_odds(state, holder.id)
    read = numbers(state)
    shown = [Option("", f"numbers: {read[0]} on {read[1]}")] if read is not None else []
    choices: list[tuple[Action, str]] = [
        (TakeShot(), f"shoot: {odds.zone} {odds.probability:.0%}"),
        (AttackRim(), _drive_label(state, holder.id)),
        (PullOut(), "pull back"),
    ]
    mates = [m for m in state.team(user_team) if m.id != holder.id]
    outlet = outlet_man(state, user_team) if wants_outlet(state) else None
    choices += [_pass_choice(state, holder.id, m.id, "outlet" if m.id == outlet else "pass")
                for m in mates]
    options = _keyed(keymap, choices)
    cuts = [(key_for(keymap, SendCut(int(m.id.split("-")[1]))), m.id.split("-")[1]) for m in mates]
    cuts = [(k, slot) for k, slot in cuts if k is not None]
    if cuts:
        options.append(Option("/".join(k for k, _ in cuts),
                              "back-cut " + "/".join(slot for _, slot in cuts) + " (twice: through)"))
    return shown + options


def _marked(keymap: dict[str, Action], choices: list[tuple[Action, str, bool]],
            mark: str) -> list[Option]:
    options = []
    for action, label, current in choices:
        key = key_for(keymap, action)
        if key is not None:
            options.append(Option(key, f"{label} ({mark})" if current else label))
    return options


def play_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    """The play-search key, while the user's team is on offense, with the running play
    named. Calling one never blocks passing, shooting or driving."""
    if state.offense is not user_team:
        return []
    key = key_for(keymap, SearchPlays())
    if key is None:
        return []
    label = "call a play"
    if state.play is not None:
        label += f" (running: {state.play.play.name})"
    return [Option(key, label)]


def alignment_options(state: GameState, keymap: dict[str, Action],
                      user_team: Team) -> list[Option]:
    """The alignment-search key, on offense or defense (a call made on defense waits for
    the next possession), with the current alignment named."""
    key = key_for(keymap, SearchAlignments())
    if key is None:
        return []
    return [Option(key, f"alignment ({state.alignment[user_team]})")]


def pace_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    """The pace toggle (push or pull the ball up), on offense or on defense."""
    key = key_for(keymap, TogglePace())
    if key is None:
        return []
    return [Option(key, f"pace: {state.pace[user_team]} (toggle)")]


def inbounder_options(state: GameState, keymap: dict[str, Action],
                      user_team: Team) -> list[Option]:
    """The inbounder key (who throws it in after a make), with the current choice named."""
    key = key_for(keymap, CycleInbounder())
    if key is None:
        return []
    slot = state.inbound[user_team]
    return [Option(key, f"inbounder: {'default' if slot is None else slot} (cycle)")]


def handler_options(state: GameState, keymap: dict[str, Action],
                    user_team: Team) -> list[Option]:
    """The handlers menu key, on offense or defense, with the current call named."""
    key = key_for(keymap, PickHandlers())
    if key is None:
        return []
    return [Option(key, "handlers: {}, {} (menu)".format(*state.handlers[user_team]))]


def glass_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    """The glass calls (crash or get back on a shot), while the user's team is on offense;
    the current one is marked."""
    if state.offense is not user_team:
        return []
    choices = [(CallGlass(g), str(g), g is state.glass[user_team]) for g in Glass]
    return _marked(keymap, choices, "current")


def defense_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    """The defensive calls (scheme, pressure, screen coverage, break defense, help), while the
    user's team is on defense; the current ones are marked. Last, the defense menu's key,
    with the double and the deny named (they are called only from the menu)."""
    if state.offense is user_team:
        return []
    calls = state.calls
    choices = [(CallDefense(s), str(s), s is calls[user_team]) for s in Scheme]
    choices += [(CallPressure(p), str(p), p is calls.pressure(user_team)) for p in Pressure]
    choices += [(CallCoverage(c), f"{c} screens", c is calls.coverage(user_team))
                for c in Coverage]
    choices += [(CallBreakDefense(b), f"break: {b}", b is calls.break_defense(user_team))
                for b in BreakDefense]
    options = _marked(keymap, choices, "current")
    key = key_for(keymap, CycleHelp())
    if key is not None:
        options.append(Option(key, f"help: {calls.help(user_team)} (cycle)"))
    key = key_for(keymap, SearchDefense())
    if key is not None:
        double, deny = calls.double(user_team), calls.deny(user_team)
        options.append(Option(key, f"defense menu (double: {'none' if double is None else double}"
                                   f", deny: {'none' if deny is None else deny})"))
    return options


def hint_line(keymap: dict[str, Action]) -> str:
    """App keys (pause, callouts, box score, quit) for the bottom hint, read from the keymap."""
    parts = [(key_for(keymap, TogglePause()), "pause"),
             (key_for(keymap, ToggleCallouts()), "callouts"),
             (key_for(keymap, ToggleBoxScore()), "box score"), (key_for(keymap, Quit()), "quit")]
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
        case PullBack():
            return "pull back"
        case Cut():
            return f"cut {cmd.player.split('-')[1]}"
        case SetDefense():
            return f"defense: {cmd.scheme}"
        case SetPressure():
            return f"pressure: {cmd.pressure}"
        case SetGlass():
            return f"glass: {cmd.glass}"
        case SetPace():
            return f"pace: {cmd.pace}"
        case SetBreakDefense():
            return f"break: {cmd.call}"
        case SetAlignment():
            return f"alignment: {cmd.name}"
        case SetCoverage():
            return f"coverage: {cmd.coverage}"
        case SetDouble():
            return f"double: {'none' if cmd.slot is None else cmd.slot}"
        case SetDeny():
            return f"deny: {'none' if cmd.slot is None else cmd.slot}"
        case SetHelp():
            return f"help: {cmd.help}"
        case SetHandlers():
            return f"handlers: {cmd.primary}, {cmd.secondary}"
        case SetInbounder():
            return f"inbounder: {'default' if cmd.slot is None else cmd.slot}"
        case CallPlay():
            screens = ", ".join(s.split("-")[1] for s in cmd.screeners)
            return f"play: {cmd.play.name}" + (f" (screens: {screens})" if screens else "")
    return repr(cmd)
