"""The calls and plays menus: every call, nested under short mnemonic keys. Pure; no pygame.

    /  calls   o offense   a alignment (opens the alignment search), p pace (toggle),
                           g glass, h handlers, i inbounder
               d defense   s scheme, p pressure, c screens, h help, t transition,
                           d double, n deny, m matchups (our 1-5, then their 1-5
                           or n: natural)
               t timeout   (late, from the backcourt: a advance to the 28, h here)
               v view      r ratings, c callouts, b box score
    P  plays   p pnr, o off ball, i iso; then the play (1-9); then who comes for its
               hand-offs or off its off-ball screens (1-5, or d: as the play has it);
               then its screeners (1-5)

Each level lists its keys in the HUD panel, the call on now marked. Backspace or escape
backs out a level (out of the top level: closes). Taking a call closes the menu. The game
stands still while a menu is open (`clock.MenuPause`).

The tree is rebuilt from the state on every key, so the marks are current; the menu itself
is only the keys pressed so far (`OpenMenu.path`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rogue_ball.fastcopy import replace
from rogue_ball.input import (
    Action,
    CallBreakDefense,
    CallCoverage,
    CallDefense,
    CallDeny,
    CallDouble,
    CallFoul,
    CallGlass,
    CallHandlers,
    CallHelp,
    CallInbounder,
    CallMatchup,
    CallPickup,
    CallPressure,
    PostUpMate,
    RunPlay,
    SearchAlignments,
    TakeTimeout,
    ToggleBoxScore,
    ToggleCallouts,
    TogglePace,
    ToggleRatings,
)
from rogue_ball.options import Option
from rogue_ball.sim.common_fouls import foul_text
from rogue_ball.sim.matchups import matchups_text
from rogue_ball.sim.pickup import pickups_text
from rogue_ball.sim.plays import CATEGORIES, Play
from rogue_ball.sim.state import (
    BallHeld,
    BreakDefense,
    Coverage,
    FoulCall,
    GameState,
    Glass,
    Help,
    Pickup,
    Pressure,
    Scheme,
    Team,
)
from rogue_ball.sim.step import TICK_HZ
from rogue_ball.sim.timeouts import can_advance, can_call, timeouts_left

SLOTS = range(1, 6)
BACK_KEYS = ("backspace", "escape")

SCHEME_KEYS = {Scheme.MAN: "m", Scheme.ZONE_2_3: "z"}
PRESSURE_KEYS = {Pressure.PACK: "p", Pressure.NORMAL: "n", Pressure.PRESS: "s"}
COVERAGE_KEYS = {Coverage.DROP: "d", Coverage.HEDGE: "h", Coverage.SWITCH: "s",
                 Coverage.BLITZ: "b", Coverage.ICE: "i"}
HELP_KEYS = {Help.STAY_HOME: "s", Help.NORMAL: "n", Help.LOAD: "l"}
PICKUP_KEYS = {Pickup.ARC: "a", Pickup.HIGH: "h", Pickup.HALF: "f"}
BREAK_KEYS = {BreakDefense.NORMAL: "n", BreakDefense.GET_BACK: "g", BreakDefense.PRESS: "p"}
GLASS_KEYS = {Glass.CRASH: "c", Glass.BALANCE: "b", Glass.BACK: "g"}
CATEGORY_KEYS = {"pnr": "p", "off ball": "o", "iso": "i", "post": "b"}  # b: the block
UNCATEGORISED = ("u", "uncategorised")  # listed only if a play has no category


@dataclass(frozen=True)
class Menu:
    title: str
    entries: tuple["Entry", ...]
    empty: str = ""  # shown when there are no entries


@dataclass(frozen=True)
class Entry:
    key: str
    label: str
    then: "Menu | Action"  # a level down, or the call to make
    current: bool = False


@dataclass(frozen=True)
class OpenMenu:
    root: str  # "calls" or "plays"
    path: tuple[str, ...] = ()  # the keys pressed so far


@dataclass(frozen=True)
class Pressed:
    menu: OpenMenu | None  # None: the menu is closed
    action: Action | None = None  # set when a call is taken


def handler_slot(state: GameState, team: Team) -> int | None:
    """Slot of `team`'s ball handler, or None if `team` does not hold the ball."""
    ball = state.ball
    if isinstance(ball, BallHeld) and state.player(ball.holder).team is team:
        return int(ball.holder.split("-")[1])
    return None


def _choices(title: str, keys: Mapping, call, current) -> Menu:
    """A level of standing calls: one entry per enum value, keyed by `keys`."""
    return Menu(title, tuple(Entry(key, str(value), call(value), value is current)
                             for value, key in keys.items()))


def _whom(title: str, call, current: int | None, none_label: str) -> Menu:
    """Their player in slot 1-5, or n for no one."""
    entries = [Entry(str(s), f"their {s}", call(s), current == s) for s in SLOTS]
    return Menu(title, (*entries, Entry("n", none_label, call(None), current is None)))


def _matchups(calls: tuple[int | None, ...]) -> Menu:
    """Our defender in slot 1-5, then whom he guards (their 1-5, or n: the natural matchup)."""
    def whom(defender: int) -> Menu:
        return _whom(f"our {defender} guards?", lambda man: CallMatchup(defender, man),
                     calls[defender - 1], "natural")
    return Menu("matchup: our who?", tuple(
        Entry(str(d), f"our {d} ({'natural' if m is None else f'on their {m}'})", whom(d))
        for d, m in zip(SLOTS, calls, strict=True)))


def _pickups(calls: tuple[Pickup, ...]) -> Menu:
    """Their player in slot 1-5, then where we meet him (at the arc, high, half court)."""
    def where(man: int) -> Menu:
        return _choices(f"pick up their {man}", PICKUP_KEYS,
                        lambda pickup: CallPickup(man, pickup), calls[man - 1])
    return Menu("pick up: their who?", tuple(
        Entry(str(m), f"their {m} ({p})", where(m)) for m, p in zip(SLOTS, calls, strict=True)))


def _foul(call: FoulCall) -> Menu:
    """Foul on purpose: their player in slot 1-5 when he has it, a: whoever has it, o: off."""
    entries = [Entry(str(s), f"their {s}", CallFoul(True, s), call == FoulCall(True, s))
               for s in SLOTS]
    return Menu("foul whom?", (*entries,
                               Entry("a", "whoever has it", CallFoul(True), call == FoulCall(True)),
                               Entry("o", "no foul", CallFoul(False), not call.on)))


def _handlers(current: tuple[int, int]) -> Menu:
    def secondary(primary: int) -> Menu:
        return Menu(f"primary {primary}; secondary?",
                    tuple(Entry(str(s), str(s), CallHandlers(primary, s), s == current[1])
                          for s in SLOTS if s != primary))
    return Menu("primary handler?",
                tuple(Entry(str(s), str(s), secondary(s), s == current[0]) for s in SLOTS))


def _inbounder(current: int | None) -> Menu:
    entries = [Entry(str(s), str(s), CallInbounder(s), current == s) for s in SLOTS]
    return Menu("inbounder after a make?",
                (Entry("d", "default", CallInbounder(None), current is None), *entries))


def offense_menu(state: GameState, team: Team) -> Menu:
    """Standing offensive calls; each holds until called again, so they work on defense too
    (for the next trip)."""
    glass, pace = state.glass[team], state.pace[team]
    slot = state.inbound[team]
    return Menu("offense", (
        Entry("a", f"alignment ({state.alignment[team]})", SearchAlignments()),
        Entry("p", f"pace: {pace} (toggle)", TogglePace()),
        Entry("g", f"glass ({glass})", _choices("glass", GLASS_KEYS, CallGlass, glass)),
        Entry("h", "handlers ({}, {})".format(*state.handlers[team]),
              _handlers(state.handlers[team])),
        Entry("i", f"inbounder ({'default' if slot is None else slot})", _inbounder(slot)),
    ))


def defense_menu(state: GameState, team: Team) -> Menu:
    """Standing defensive calls; made on offense, they hold for the next defense."""
    calls = state.calls
    double, deny = calls.double(team), calls.deny(team)
    return Menu("defense", (
        Entry("s", f"scheme ({calls[team]})",
              _choices("scheme", SCHEME_KEYS, CallDefense, calls[team])),
        Entry("p", f"pressure ({calls.pressure(team)})",
              _choices("pressure", PRESSURE_KEYS, CallPressure, calls.pressure(team))),
        Entry("c", f"screens ({calls.coverage(team)})",
              _choices("screens", COVERAGE_KEYS, CallCoverage, calls.coverage(team))),
        Entry("h", f"help ({calls.help(team)})",
              _choices("help", HELP_KEYS, CallHelp, calls.help(team))),
        Entry("t", f"transition ({calls.break_defense(team)})",
              _choices("transition", BREAK_KEYS, CallBreakDefense, calls.break_defense(team))),
        Entry("d", f"double ({'none' if double is None else double})",
              _whom("double whom?", CallDouble, double, "no double")),
        Entry("n", f"deny ({'none' if deny is None else deny})",
              _whom("deny whom?", CallDeny, deny, "no deny")),
        Entry("m", f"matchups ({matchups_text(state.matchups[team])})",
              _matchups(state.matchups[team])),
        Entry("u", f"pick up ({pickups_text(state.pickups[team])})",
              _pickups(state.pickups[team])),
        Entry("f", f"foul ({foul_text(state.fouls[team])})", _foul(state.fouls[team])),
    ))


def view_menu() -> Menu:
    return Menu("view", (Entry("r", "ratings (toggle)", ToggleRatings()),
                         Entry("c", "callouts (toggle)", ToggleCallouts()),
                         Entry("b", "box score (toggle)", ToggleBoxScore())))


def timeout_entry(state: GameState, team: Team) -> Entry:
    """Call a timeout (sim/timeouts.py); when it could move the throw-in up to the 28-ft
    hash (late, from the backcourt), a choice: advance, or take it out here."""
    left = timeouts_left(state, team, TICK_HZ)
    label = f"timeout ({left} left)" if can_call(state, team, TICK_HZ) \
        else f"timeout ({left} left; not now)"
    if not can_advance(state, team, TICK_HZ):
        return Entry("t", label, TakeTimeout())
    return Entry("t", label, Menu("timeout", (Entry("a", "advance to the 28", TakeTimeout(True)),
                                              Entry("h", "throw it in here", TakeTimeout()))))


def calls_menu(state: GameState, team: Team) -> Menu:
    return Menu("calls", (Entry("o", "offense", offense_menu(state, team)),
                          Entry("d", "defense", defense_menu(state, team)),
                          timeout_entry(state, team),
                          Entry("v", "view", view_menu())))


def _screeners(play: Play, handler: int | None, receivers: tuple[int, ...] = (),
               picked: tuple[int, ...] = ()) -> Menu | RunPlay:
    """Who sets each screen, in order; the handler, a man already picked and the play's
    chosen receivers cannot."""
    roles = play.screener_roles
    if len(picked) == len(roles):
        return RunPlay(play.name, picked, receivers)
    free = [s for s in SLOTS if s != handler and s not in picked and s not in receivers]
    title = (f"{picked[-1]} screens" if picked
             else _receiver_label(play, receivers[-1], len(receivers) - 1) if receivers
             else play.name)  # a breadcrumb in the panel
    return Menu(title, tuple(Entry(str(s), f"sets screen {len(picked) + 1} of {len(roles)}",
                                   _screeners(play, handler, receivers, (*picked, s)))
                             for s in free))


def _receiver_label(play: Play, slot: int, index: int) -> str:
    """'hand off to 2' for a hand-off receiver, '2 comes off' for an off-ball cutter."""
    if play.receiver_roles[index] in play.cutter_roles:
        return f"{slot} comes off"
    return f"hand off to {slot}"


def _receivers(play: Play, handler: int | None,
               picked: tuple[int, ...] = ()) -> Menu | RunPlay:
    """Who comes for each hand-off or off each off-ball screen, in order (not the handler),
    then the screeners (`_screeners`). Before the first pick, d leaves them as the play
    names them."""
    roles = play.receiver_roles
    if len(picked) == len(roles):
        return _screeners(play, handler, picked)
    free = [s for s in SLOTS if s != handler and s not in picked]
    entries = [Entry(str(s), _receiver_label(play, s, len(picked)),
                     _receivers(play, handler, (*picked, s)))
               for s in free]
    if not picked:
        entries.append(Entry("d", "as the play has it", _screeners(play, handler)))
    title = _receiver_label(play, picked[-1], len(picked) - 1) if picked else play.name
    return Menu(title, tuple(entries))


def _category(title: str, plays: Sequence[Play], handler: int | None,
              running: str | None) -> Menu:
    return Menu(title, tuple(Entry(str(i), p.name, _receivers(p, handler), p.name == running)
                             for i, p in enumerate(plays[:9], start=1)), empty="none yet")


POST_UP_KEY = "m"  # in the post category: post a man up, no play


def _with_post_ups(entry: Entry, handler: int | None) -> Entry:
    """The post category, and under POST_UP_KEY any man but the handler sent to post up."""
    whom = Menu("post up", tuple(Entry(str(s), f"{s} posts up", PostUpMate(s))
                                 for s in SLOTS if s != handler))
    menu = entry.then
    return replace(entry, then=replace(menu, entries=(
        *menu.entries, Entry(POST_UP_KEY, "post a man up", whom))))


def plays_menu(state: GameState, team: Team, playbook: Mapping[str, Play]) -> Menu:
    """The playbook by category; a category with no plays says so."""
    handler = handler_slot(state, team)
    running = state.play.play.name if state.play is not None else None
    entries = [Entry(CATEGORY_KEYS[c], c,
                     _category(c, [p for p in playbook.values() if p.category == c],
                               handler, running))
               for c in CATEGORIES]
    entries = [_with_post_ups(e, handler) if e.label == "post" else e for e in entries]
    loose = [p for p in playbook.values() if p.category is None]
    if loose:
        key, title = UNCATEGORISED
        entries.append(Entry(key, title, _category(title, loose, handler, running)))
    return Menu("plays", tuple(entries))


def _levels(root: Menu, path: tuple[str, ...]) -> list[Menu] | None:
    """The levels `path` walks through, root first, or None if the tree no longer has it."""
    levels = [root]
    for key in path:
        then = next((e.then for e in levels[-1].entries if e.key == key), None)
        if not isinstance(then, Menu):
            return None
        levels.append(then)
    return levels


def press(menu: OpenMenu, root: Menu, key: str) -> Pressed:
    """Apply one key press (`key` as the keymap names it) to the open menu over `root`."""
    if key in BACK_KEYS:
        return Pressed(OpenMenu(menu.root, menu.path[:-1]) if menu.path else None)
    levels = _levels(root, menu.path)
    if levels is None:
        return Pressed(None)
    entry = next((e for e in levels[-1].entries if e.key == key), None)
    if entry is None:
        return Pressed(menu)
    if isinstance(entry.then, Menu):
        return Pressed(OpenMenu(menu.root, (*menu.path, key)))
    return Pressed(None, entry.then)


def panel(menu: OpenMenu, root: Menu) -> tuple[str, list[Option]]:
    """Title and key + label lines for the HUD: what each key does at this level."""
    levels = _levels(root, menu.path) or [root]
    level = levels[-1]
    rows = [Option(e.key, f"{e.label} (current)" if e.current else e.label)
            for e in level.entries]
    if not rows and level.empty:
        rows = [Option("", level.empty)]
    back = "close" if not menu.path else "back"
    return " > ".join(m.title for m in levels), [*rows, Option("esc", back)]
