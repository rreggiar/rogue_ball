"""The user's choices right now, as key + label lines for the HUD. Pure; no pygame.

The live keys (shoot, drive, pull back, passes, cuts, the read off an off-ball screen) come
first, then the plays and calls menu keys with the standing calls on now (`command_menu` lists each level once open).

Labels take their key from the keymap, so rebinding a key changes what the panel shows.
An action with no key bound is left out. A pass a defender would jump is marked
"lane risk" (the same read the sim makes when the ball is thrown). The drive line shows the
on-ball duel odds against the nearest defender (sim/onball.py), so a mismatch is visible.
"""

from dataclasses import dataclass

from rogue_ball.input import (
    Action,
    AttackRim,
    ComeOffScreen,
    FakeShot,
    FlipTheScreen,
    MakePostMove,
    OpenCalls,
    OpenPlays,
    PassTo,
    PostUpHere,
    PullOut,
    Quit,
    SendCut,
    TakeShot,
    ToggleBoxScore,
    ToggleCallouts,
    TogglePause,
    ball_screener,
    off_screen_cutter,
)
from rogue_ball.sim.breaks import numbers, outlet_man, wants_outlet
from rogue_ball.sim.commands import (
    CallPlay,
    CallTimeout,
    ComeOff,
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
    SetFoul,
    SetGlass,
    SetHandlers,
    SetHelp,
    SetInbounder,
    SetMatchup,
    SetPace,
    SetPickup,
    SetPressure,
    Shoot,
    ShotFake,
)
from rogue_ball.sim.common_fouls import foul_text
from rogue_ball.sim.fake import bite_odds, fakeable
from rogue_ball.sim.handoff import can_hand_off
from rogue_ball.sim.inbound import COUNT_SECONDS, count
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.matchups import matchups_text
from rogue_ball.sim.offscreens import READS
from rogue_ball.sim.onball import drive_beat, duel_odds, in_post
from rogue_ball.sim.pickup import pickups_text
from rogue_ball.sim.post import back_down_pace, can_post, drop_beat, post_defender
from rogue_ball.sim.shooting import shot_odds
from rogue_ball.sim.state import BallHeld, BallOut, FoulCall, GameState, Player, Team
from rogue_ball.sim.step import TICK_HZ
from rogue_ball.sim.timeouts import timeouts_left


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
    """'drive at 5: beat 34%, strip 0.4%': the drive's beat share (`drive_beat`) and the
    per-duel strip against the nearest defender; 'post up at 5: ...' close to the rim,
    where the post duel's odds apply."""
    holder = state.player(holder_id)
    defender = min(state.team(holder.team.opponent),
                   key=lambda d: d.position.distance_to(holder.position))
    post = in_post(state, holder)
    odds = duel_odds(defender, holder, post)
    return (f"{'post up' if post else 'drive'} at {defender.id.split('-')[1]}: "
            f"beat {odds.beaten if post else drive_beat(defender, holder):.0%}, "
            f"strip {odds.strip:.1%}")


def post_choices(state: GameState, holder_id: str) -> list[tuple[Action, str]]:
    """Posting: the drop step and the face up, with the odds against the man on his back
    (sim/post.py); otherwise the post up, where he can."""
    holder = state.player(holder_id)
    if not holder.posting:
        return [] if can_post(state, holder) is not None else [(PostUpHere(), "post up")]
    defender = post_defender(state, holder)
    drop = "drop step" if defender is None else \
        f"drop step on {defender.id.split('-')[1]}: {drop_beat(state, holder, defender):.0%}"
    return [(MakePostMove("drop step"), drop), (MakePostMove("face up"), "face up")]


def _back_down_label(state: GameState, holder_id: str) -> str:
    holder = state.player(holder_id)
    defender = post_defender(state, holder)
    if defender is None:
        return "back down"
    return (f"back down {defender.id.split('-')[1]}: {back_down_pace(holder, defender):.1f} ft/s, "
            f"strip {duel_odds(defender, holder, post=True).strip:.1%}")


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
        (AttackRim(), _back_down_label(state, holder.id) if holder.posting
         else _drive_label(state, holder.id)),
        (PullOut(), "pull back"),
        *fake_choices(state, holder),
        *post_choices(state, holder.id),
    ]
    mates = [m for m in state.team(user_team) if m.id != holder.id]
    outlet = outlet_man(state, user_team) if wants_outlet(state) else None
    choices += [_pass_choice(state, holder.id, m.id, "outlet" if m.id == outlet
                             else "hand off" if can_hand_off(state, holder.id, m.id) else "pass")
                for m in mates]
    options = _keyed(keymap, choices)
    cuts = [(key_for(keymap, SendCut(int(m.id.split("-")[1]))), m.id.split("-")[1]) for m in mates]
    cuts = [(k, slot) for k, slot in cuts if k is not None]
    if cuts:
        options.append(Option("/".join(k for k, _ in cuts),
                              "back-cut " + "/".join(slot for _, slot in cuts) + " (twice: through)"))
    cutter = off_screen_cutter(state, user_team)
    reads = [(key_for(keymap, ComeOffScreen(r)), r) for r in READS]
    reads = [(k, r) for k, r in reads if k is not None]
    screener, flip = ball_screener(state, user_team), key_for(keymap, FlipTheScreen())
    if screener is not None and flip is not None and not state.player(screener).screen_flipped:
        options.append(Option(flip, f"{screener.split('-')[1]} flips the screen"))
    if cutter is not None and reads:
        options.append(Option("/".join(k for k, _ in reads),
                              f"{cutter.split('-')[1]} off the screen: "
                              + "/".join(r for _, r in reads)))
    return shown + options


def play_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    """The plays-menu key, while the user's team is on offense, with the running play
    named. Calling one never blocks passing, shooting or driving."""
    if state.offense is not user_team:
        return []
    key = key_for(keymap, OpenPlays())
    if key is None:
        return []
    notes = ["shift"] if key.isupper() else []  # the panel shows every key in capitals
    if state.play is not None:
        notes.append(f"running: {state.play.play.name}")
    return [Option(key, "plays" + (f" ({'; '.join(notes)})" if notes else ""))]


def calls_options(state: GameState, keymap: dict[str, Action], user_team: Team) -> list[Option]:
    """The calls-menu key, then the standing calls on now (each set from that menu): the
    offensive ones on offense, the defensive ones on defense."""
    key = key_for(keymap, OpenCalls())
    menu = [Option(key, "calls: o offense, d defense, t timeout, v view")] if key is not None else []
    if state.offense is user_team:
        slot = state.inbound[user_team]
        lines = [f"alignment: {state.alignment[user_team]}",
                 f"pace: {state.pace[user_team]}",
                 f"glass: {state.glass[user_team]}",
                 "handlers: {}, {}".format(*state.handlers[user_team]),
                 f"inbounder: {'default' if slot is None else slot}"]
    else:
        calls = state.calls
        double, deny = calls.double(user_team), calls.deny(user_team)
        lines = [f"scheme: {calls[user_team]}",
                 f"pressure: {calls.pressure(user_team)}",
                 f"screens: {calls.coverage(user_team)}",
                 f"help: {calls.help(user_team)}",
                 f"transition: {calls.break_defense(user_team)}",
                 f"double: {'none' if double is None else double}",
                 f"deny: {'none' if deny is None else deny}",
                 f"matchups: {matchups_text(state.matchups[user_team])}",
                 f"pick up: {pickups_text(state.pickups[user_team])}",
                 f"foul: {foul_text(state.fouls[user_team])}"]
    lines.append(f"timeouts: {timeouts_left(state, user_team, TICK_HZ)} left")
    return menu + [Option("", line) for line in lines]


def hint_line(keymap: dict[str, Action]) -> str:
    """App keys (pause, callouts, box score, quit) for the bottom hint, read from the keymap."""
    parts = [(key_for(keymap, TogglePause()), "pause"),
             (key_for(keymap, ToggleCallouts()), "callouts"),
             (key_for(keymap, ToggleBoxScore()), "box score"), (key_for(keymap, Quit()), "quit")]
    return "   ".join(f"{k.upper()} {what}" for k, what in parts if k is not None)


def fake_choices(state: GameState, holder: Player) -> list[tuple[Action, str]]:
    """The shot fake, while a man closing on him can be sold (sim/fake.py) and he has not
    faked on this hold: the nearest such man's odds of biting, and whether it ends his
    dribble (he has dribbled this hold, sim/dribble.py)."""
    sold = fakeable(state, holder)
    if not sold or state.ball.faked_at is not None:
        return []
    closer = min(sold, key=lambda d: d.position.distance_to(holder.position))
    odds = bite_odds(state, closer, holder)
    ends = ", ends dribble" if state.ball.dribbled else ""
    return [(FakeShot(), f"shot fake: {closer.id.split('-')[1]} bites {odds:.0%}{ends}")]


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
        case ShotFake():
            return "shot fake"
        case Cut():
            return f"cut {cmd.player.split('-')[1]}"
        case ComeOff():
            return f"{cmd.player.split('-')[1]} off the screen: {cmd.read}"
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
        case SetFoul():
            return f"foul: {foul_text(FoulCall(cmd.on, cmd.slot))}"
        case SetDeny():
            return f"deny: {'none' if cmd.slot is None else cmd.slot}"
        case SetHelp():
            return f"help: {cmd.help}"
        case SetMatchup():
            return f"matchup: {cmd.defender} on {'natural' if cmd.man is None else cmd.man}"
        case SetPickup():
            return f"pick up: their {cmd.man} {cmd.pickup}"
        case SetHandlers():
            return f"handlers: {cmd.primary}, {cmd.secondary}"
        case SetInbounder():
            return f"inbounder: {'default' if cmd.slot is None else cmd.slot}"
        case CallTimeout():
            return "timeout, advance to the 28" if cmd.advance else "timeout"
        case CallPlay():
            screens = ", ".join(s.split("-")[1] for s in cmd.screeners)
            return f"play: {cmd.play.name}" + (f" (screens: {screens})" if screens else "")
    return repr(cmd)
