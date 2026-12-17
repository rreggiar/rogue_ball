"""Map key presses to actions through a rebindable keymap. Pure; no pygame.

Sim actions (`PassTo`, `TakeShot`, `AttackRim`, `PullOut`, `SendCut`, `RunPlay`, `CallDefense`,
`CallPressure`, `CallCoverage`, `CallBreakDefense`, `CallGlass`, `CallAlignment`, `TogglePace`, `CycleInbounder`, `CycleHelp`,
`CallHelp`, `CallDouble`, `CallDeny`, `CallHandlers`) become sim commands via
`action_to_command`; app actions (`SearchPlays`, `SearchDefense`, `SearchAlignments`, `PickHandlers`, `TogglePause`, `ToggleRatings`, `ToggleCallouts`, `ToggleBoxScore`, `Quit`)
are handled by the app itself.

Keys are named as `pygame.key.name` reports them ("1", "q", "space", ...), except ":",
named by the character it types (a shifted key on most layouts), so a keymap
can later be loaded from a settings file without touching this module.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass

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
from rogue_ball.sim.plays import Play, load_playbook
from rogue_ball.sim.state import (
    BallHeld,
    BallOut,
    BreakDefense,
    Coverage,
    GameState,
    Glass,
    Help,
    Pace,
    Pressure,
    Scheme,
    Team,
)

log = logging.getLogger(__name__)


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
class PullOut:
    """Input action: the ball-handler pulls back, away from the rim."""


@dataclass(frozen=True)
class SendCut:
    """Input action: the teammate wearing this number (1-5) back-cuts; `through`, he cuts
    through and the outs rotate (a double tap; see `DoubleTap`)."""

    slot: int
    through: bool = False


@dataclass(frozen=True)
class RunPlay:
    """Input action: the user's team runs this play from the playbook (by name), with
    these slots (1-5) as its screeners in order (empty: each role plays its own slot)."""

    name: str
    screeners: tuple[int, ...] = ()


@dataclass(frozen=True)
class CallCoverage:
    """Input action: the user's team plays screens with this coverage."""

    coverage: Coverage


@dataclass(frozen=True)
class CallPressure:
    """Input action: call the user's team's defensive pressure."""

    pressure: Pressure


@dataclass(frozen=True)
class CallDefense:
    """Input action: the user's team plays this scheme on defense (from now on)."""

    scheme: Scheme


@dataclass(frozen=True)
class CallBreakDefense:
    """Input action: how the user's team defends the other team's break (from now on)."""

    call: BreakDefense


@dataclass(frozen=True)
class CallGlass:
    """Input action: what the user's team does when it shoots (crash or get back)."""

    glass: Glass


@dataclass(frozen=True)
class CallAlignment:
    """Input action: the user's team spreads in this alignment (from now on)."""

    name: str


@dataclass(frozen=True)
class TogglePace:
    """Input action: flip the user's team between pushing and pulling the ball up."""


@dataclass(frozen=True)
class CycleInbounder:
    """Input action: step the user's inbounder after a make: default, then slots 1-5."""


@dataclass(frozen=True)
class CycleHelp:
    """Input action: step the user's help call on a beaten drive: stay home, normal, load up."""


@dataclass(frozen=True)
class CallHelp:
    """Input action: set the user's help call (from the defense menu)."""

    help: Help


@dataclass(frozen=True)
class CallDouble:
    """Input action: double the opponent in `slot` when he has the ball (None: no double)."""

    slot: int | None


@dataclass(frozen=True)
class CallDeny:
    """Input action: deny the opponent in `slot` the ball (None: no one)."""

    slot: int | None


@dataclass(frozen=True)
class CallHandlers:
    """Input action: the user's ball handlers by slot, primary then secondary (from the
    handlers menu)."""

    primary: int
    secondary: int


@dataclass(frozen=True)
class SearchDefense:
    """App action: open the defense menu (see `defense_search`)."""


@dataclass(frozen=True)
class SearchAlignments:
    """App action: open the alignment search (see `alignment_search`)."""


@dataclass(frozen=True)
class PickHandlers:
    """App action: open the handlers menu (see `handler_search`)."""


@dataclass(frozen=True)
class SearchPlays:
    """App action: open the play search (see `play_search`)."""


@dataclass(frozen=True)
class TogglePause:
    """App action: pause or resume the sim clock."""


@dataclass(frozen=True)
class ToggleRatings:
    """App action: show or hide the player ratings overview on the pause screen."""


@dataclass(frozen=True)
class ToggleCallouts:
    """App action: show or hide the debug callouts (what each player is doing)."""


@dataclass(frozen=True)
class ToggleBoxScore:
    """App action: show or hide the box score in the bottom-right corner."""


@dataclass(frozen=True)
class Quit:
    """App action: close the game."""


SimAction = (PassTo | TakeShot | AttackRim | PullOut | SendCut | RunPlay | CallDefense
             | CallPressure | CallCoverage | CallBreakDefense | CallGlass | CallAlignment | TogglePace
             | CycleInbounder | CycleHelp | CallHelp | CallDouble | CallDeny | CallHandlers)
AppAction = (SearchPlays | SearchDefense | SearchAlignments | PickHandlers | TogglePause
             | ToggleRatings | ToggleCallouts | ToggleBoxScore | Quit)
Action = SimAction | AppAction

def next_inbounder(slot: int | None) -> int | None:
    """The inbounder after `slot` in the cycle default (None), 1, 2, 3, 4, 5, default."""
    if slot is None:
        return 1
    return slot + 1 if slot < 5 else None


def next_help(call: Help) -> Help:
    """The help call after `call`, in the cycle stay home, normal, load up, stay home."""
    calls = list(Help)
    return calls[(calls.index(call) + 1) % len(calls)]


DOUBLE_TAP = 0.35  # seconds: a second press of the same cut key this soon cuts through


@dataclass
class DoubleTap:
    """Turns a second press of the same cut key within DOUBLE_TAP seconds into a cut
    through. The first press cuts at once; the second upgrades it. `now` is wall time,
    so it works paused too."""

    last: tuple[SendCut, float] | None = None

    def read(self, action: Action, now: float) -> Action:
        if not isinstance(action, SendCut):
            return action
        if self.last is not None and self.last[0] == action and now - self.last[1] <= DOUBLE_TAP:
            self.last = None
            return SendCut(action.slot, through=True)
        self.last = (action, now)
        return action


DEFAULT_PLAYBOOK: dict[str, Play] = load_playbook()

DEFAULT_KEYMAP: dict[str, Action] = {
    **{str(n): PassTo(n) for n in range(1, 6)},
    "s": TakeShot(),
    "k": AttackRim(),
    "j": PullOut(),
    **{key: SendCut(n) for n, key in enumerate("qwert", start=1)},
    "m": CallDefense(Scheme.MAN),
    "z": CallDefense(Scheme.ZONE_2_3),
    "l": CallPressure(Pressure.PACK),
    "n": CallPressure(Pressure.NORMAL),
    "p": CallPressure(Pressure.PRESS),
    "b": CallCoverage(Coverage.DROP),
    "h": CallCoverage(Coverage.HEDGE),
    "x": CallCoverage(Coverage.SWITCH),
    "d": CallCoverage(Coverage.BLITZ),
    "u": CallBreakDefense(BreakDefense.NORMAL),
    "y": CallBreakDefense(BreakDefense.GET_BACK),
    "o": CallBreakDefense(BreakDefense.PRESS),
    "c": CallGlass(Glass.CRASH),
    "v": CallGlass(Glass.BALANCE),
    "g": CallGlass(Glass.BACK),
    "/": SearchPlays(),
    ":": SearchDefense(),
    "a": SearchAlignments(),
    ",": PickHandlers(),
    "f": TogglePace(),
    "i": CycleInbounder(),
    ".": CycleHelp(),
    "`": ToggleCallouts(),
    "=": ToggleBoxScore(),
    "space": TogglePause(),
    "tab": ToggleRatings(),
    "escape": Quit(),
}


def action_to_command(state: GameState, action: SimAction, user_team: Team,
                      playbook: Mapping[str, Play] = DEFAULT_PLAYBOOK) -> Command | None:
    """Turn an input action into a sim command, or None if it makes no sense right now."""
    if isinstance(action, RunPlay):
        if action.name not in playbook:
            log.warning("no play named %r in the playbook", action.name)
            return None
        if state.offense is not user_team:
            return None
        screeners = tuple(f"{user_team}-{slot}" for slot in action.screeners)
        return CallPlay(user_team, playbook[action.name], screeners)
    if isinstance(action, CallCoverage):
        return SetCoverage(user_team, action.coverage)
    if isinstance(action, CallDefense):
        return SetDefense(user_team, action.scheme)
    if isinstance(action, CallPressure):
        return SetPressure(user_team, action.pressure)
    if isinstance(action, CallBreakDefense):
        return SetBreakDefense(user_team, action.call)
    if isinstance(action, CallGlass):
        return SetGlass(user_team, action.glass)
    if isinstance(action, CallAlignment):
        return SetAlignment(user_team, action.name)
    if isinstance(action, TogglePace):
        pace = Pace.PULL if state.pace[user_team] is Pace.PUSH else Pace.PUSH
        return SetPace(user_team, pace)
    if isinstance(action, CallHelp):
        return SetHelp(user_team, action.help)
    if isinstance(action, CallDouble):
        return SetDouble(user_team, action.slot)
    if isinstance(action, CallDeny):
        return SetDeny(user_team, action.slot)
    if isinstance(action, CycleHelp):
        return SetHelp(user_team, next_help(state.calls.help(user_team)))
    if isinstance(action, CallHandlers):
        return SetHandlers(user_team, action.primary, action.secondary)
    if isinstance(action, CycleInbounder):
        return SetInbounder(user_team, next_inbounder(state.inbound[user_team]))
    if isinstance(action, SendCut):
        cutter = f"{user_team}-{action.slot}"
        holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
        ours = state.offense is user_team and cutter != holder
        return Cut(cutter, action.through) if ours else None
    if isinstance(state.ball, BallOut):  # throwing it in: number keys only
        inbounder = state.ball.inbounder
        target = f"{user_team}-{action.slot}" if isinstance(action, PassTo) else inbounder
        ours = state.player(inbounder).team is user_team
        return Pass(inbounder, target) if ours and target != inbounder else None
    if not isinstance(state.ball, BallHeld):
        return None
    holder = state.player(state.ball.holder)
    if holder.team is not user_team:
        return None
    if isinstance(action, TakeShot):
        return Shoot(holder.id)
    if isinstance(action, AttackRim):
        return Drive(holder.id)
    if isinstance(action, PullOut):
        return PullBack(holder.id)
    target = f"{user_team}-{action.slot}"
    return None if target == holder.id else Pass(holder.id, target)
