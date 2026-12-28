"""Map key presses to actions through a rebindable keymap. Pure; no pygame.

Sim actions (`PassTo`, `TakeShot`, `FakeShot`, `AttackRim`, `PullOut`, `PostUpHere`, `MakePostMove`,
`PostUpMate`, `SendCut`, `SendRelocate`, `ComeOffScreen`, `FlipTheScreen`, `RunPlay`, `CallDefense`,
`CallPressure`, `CallCoverage`, `CallBreakDefense`, `CallGlass`, `CallAlignment`, `TogglePace`,
`CallInbounder`, `CallHelp`, `CallDouble`, `CallDeny`, `CallHandlers`) become sim commands via
`action_to_command`; app actions (`OpenCalls`, `OpenPlays`, `SearchAlignments`, `TogglePause`,
`ToggleRatings`, `ToggleCallouts`, `ToggleBoxScore`, `Quit`) are handled by the app itself.

The keymap binds only what must be instant in live play (pass, shoot, S (shift-s) the shot fake, drive, pull back,
cuts, the post up and post moves on f / g / v, the read off an off-ball screen: c curl, x straight, z fade, b back-cut; F (shift-f) flips the ball screen; shift + a cut key relocates that man behind the help; pause, quit) plus the two menu keys: `/` opens the calls menu and `p` the plays menu
(`command_menu`); every other call lives there. d drives and a pulls back; h/j/k/l and the
arrows steer the ball-handler (the app reads them first, rogue_ball/steering.py), so they
are left unbound here. A number key on a teammate running at the holder
for a hand-off (or in reach of him) hands it off instead of passing (sim/handoff.py); a
drive keeps it.

Keys are named as `pygame.key.name` reports them ("1", "q", "space", ...), except capital
letters, named by the character they type ("P"; see `key_name`), so a keymap can later be
loaded from a settings file without touching this module.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from rogue_ball.sim.commands import (
    CallPlay,
    CallTimeout,
    ComeOff,
    Command,
    Cut,
    Drive,
    FlipScreen,
    HandOff,
    Pass,
    PostMove,
    PostUp,
    PullBack,
    Relocate,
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
from rogue_ball.sim.handoff import can_hand_off
from rogue_ball.sim.offscreens import off_ball_screener
from rogue_ball.sim.plays import Play, load_playbook
from rogue_ball.sim.screens import ball_screen
from rogue_ball.sim.state import (
    BallHeld,
    BallInFlight,
    BallOut,
    BreakDefense,
    Coverage,
    GameState,
    Glass,
    Help,
    Pace,
    Pickup,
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
class FakeShot:
    """Input action: the ball-handler shows the shot (a shot fake)."""


@dataclass(frozen=True)
class AttackRim:
    """Input action: the ball-handler drives to the rim."""


@dataclass(frozen=True)
class PullOut:
    """Input action: the ball-handler pulls back, away from the rim."""


@dataclass(frozen=True)
class PostUpHere:
    """Input action: the ball-handler posts up where he stands (back to the basket)."""


@dataclass(frozen=True)
class MakePostMove:
    """Input action: the posting ball-handler's move: "drop step" or "face up"."""

    move: str


@dataclass(frozen=True)
class PostUpMate:
    """Input action: the teammate wearing this number (1-5) runs to the ball-side block
    and posts up (the plays menu's post category)."""

    slot: int


@dataclass(frozen=True)
class SendCut:
    """Input action: the teammate wearing this number (1-5) back-cuts; `through`, he cuts
    through and the outs rotate (a double tap; see `DoubleTap`)."""

    slot: int
    through: bool = False


@dataclass(frozen=True)
class SendRelocate:
    """Input action: the teammate wearing this number (1-5), his man gone to help on a
    drive, relocates behind the help: drift or dive (sim/relocate.py)."""

    slot: int


@dataclass(frozen=True)
class ComeOffScreen:
    """Input action: the teammate coming off an off-ball screen takes this read off it
    (curl, straight or fade; sim/offscreens.py)."""

    read: str


@dataclass(frozen=True)
class FlipTheScreen:
    """Input action: the teammate setting a ball screen for the user's handler flips it to
    the handler's other side (the answer to ice; `FlipScreen`)."""


@dataclass(frozen=True)
class RunPlay:
    """Input action: the user's team runs this play from the playbook (by name), with
    these slots (1-5) as its screeners in order (empty: each role plays its own slot), and
    these as the men coming for its hand-offs (empty: as the play names them)."""

    name: str
    screeners: tuple[int, ...] = ()
    receivers: tuple[int, ...] = ()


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
class CallInbounder:
    """Input action: who throws it in after a make: the slot (1-5), or None for the default."""

    slot: int | None


@dataclass(frozen=True)
class CallHelp:
    """Input action: the user's help call on a beaten drive."""

    help: Help


@dataclass(frozen=True)
class CallDouble:
    """Input action: double the opponent in `slot` when he has the ball (None: no double)."""

    slot: int | None


@dataclass(frozen=True)
class CallFoul:
    """Input action: foul on purpose (`on`): their man in `slot` when he has the ball, or
    whoever has it (None)."""

    on: bool
    slot: int | None = None


@dataclass(frozen=True)
class CallDeny:
    """Input action: deny the opponent in `slot` the ball (None: no one)."""

    slot: int | None


@dataclass(frozen=True)
class CallPickup:
    """Input action: in man, meet their player in slot `man` at `pickup`."""

    man: int
    pickup: Pickup


@dataclass(frozen=True)
class TakeTimeout:
    """Input action: call a timeout; `advance`: throw in from the 28-ft hash (late in the
    game, from the backcourt; sim/timeouts.py)."""

    advance: bool = False


@dataclass(frozen=True)
class CallMatchup:
    """Input action: in man, our defender in slot `defender` guards their `man` (None: no
    call, the natural matchup)."""

    defender: int
    man: int | None


@dataclass(frozen=True)
class CallHandlers:
    """Input action: the user's ball handlers by slot, primary then secondary (from the
    handlers menu)."""

    primary: int
    secondary: int


@dataclass(frozen=True)
class OpenCalls:
    """App action: open the calls menu (offense, defense, view; see `command_menu`)."""


@dataclass(frozen=True)
class OpenPlays:
    """App action: open the plays menu (by category; see `command_menu`)."""


@dataclass(frozen=True)
class SearchAlignments:
    """App action: open the alignment search (see `alignment_search`)."""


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


SimAction = (PassTo | TakeShot | FakeShot | AttackRim | PullOut | PostUpHere | MakePostMove | PostUpMate | SendCut
             | SendRelocate
             | ComeOffScreen | FlipTheScreen | RunPlay | CallDefense
             | CallPressure | CallCoverage | CallBreakDefense | CallGlass | CallAlignment | TogglePace
             | CallInbounder | CallHelp | CallDouble | CallDeny | CallFoul | CallMatchup | CallPickup
             | CallHandlers | TakeTimeout)
AppAction = (OpenCalls | OpenPlays | SearchAlignments | TogglePause
             | ToggleRatings | ToggleCallouts | ToggleBoxScore | Quit)
Action = SimAction | AppAction


def key_name(name: str, text: str) -> str:
    """A key press's keymap name: `name` as pygame reports it, except a capital letter,
    named by the character it types, so P (shift-p) and p are different keys."""
    return text if len(text) == 1 and text.isupper() else name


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
    **{str(n): PassTo(n) for n in range(1, 6)},  # top row: the ball goes to that number
    **{key: SendCut(n) for n, key in enumerate("qwert", start=1)},  # under each number
    **{key: SendRelocate(n) for n, key in enumerate("QWERT", start=1)},  # shift: behind the help
    "a": PullOut(),  # home row, left hand: pull back, shoot, drive (h/j/k/l steer)
    "s": TakeShot(),
    "S": FakeShot(),  # shift-s: show the shot
    "d": AttackRim(),
    "f": PostUpHere(),  # with the ball near the rim; posting, `d` backs down and `s` is a hook
    "g": MakePostMove("drop step"),
    "v": MakePostMove("face up"),
    "c": ComeOffScreen("curl"),  # the man coming off an off-ball screen: his read
    "x": ComeOffScreen("straight"),
    "z": ComeOffScreen("fade"),
    "b": ComeOffScreen("back"),
    "F": FlipTheScreen(),  # shift-f: the ball screener flips his screen to the handler's other side
    "/": OpenCalls(),
    "p": OpenPlays(),
    "space": TogglePause(),
    "tab": ToggleRatings(),  # the overview on the pause screen
    "escape": Quit(),
}


def ball_screener(state: GameState, user_team: Team) -> str | None:
    """The user's man setting a ball screen (left or right) for the user's handler, on
    offense; of two, the nearer the handler."""
    if state.offense is not user_team or not isinstance(state.ball, BallHeld):
        return None
    holder = state.player(state.ball.holder)
    screeners = [(s.position.distance_to(holder.position), s.id) for s in state.team(user_team)
                 if ball_screen(state, s) and s.screen_side in ("left", "right")
                 and s.screen_for == holder.id]
    return min(screeners, default=(None, None))[1]


def off_screen_cutter(state: GameState, user_team: Team) -> str | None:
    """The user's man coming off an off-ball screen set for him (not the holder), on
    offense: of those, the nearest his screener."""
    if state.offense is not user_team:
        return None
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    cutters = [(off_ball_screener(state, p), p) for p in state.team(user_team) if p.id != holder]
    cutters = [(s.position.distance_to(p.position), p.id) for s, p in cutters if s is not None]
    return min(cutters, default=(None, None))[1]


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
        receivers = tuple(f"{user_team}-{slot}" for slot in action.receivers)
        return CallPlay(user_team, playbook[action.name], screeners, receivers)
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
    if isinstance(action, CallFoul):
        return SetFoul(user_team, action.on, action.slot)
    if isinstance(action, CallDeny):
        return SetDeny(user_team, action.slot)
    if isinstance(action, CallMatchup):
        return SetMatchup(user_team, action.defender, action.man)
    if isinstance(action, CallPickup):
        return SetPickup(user_team, action.man, action.pickup)
    if isinstance(action, CallHandlers):
        return SetHandlers(user_team, action.primary, action.secondary)
    if isinstance(action, TakeTimeout):
        return CallTimeout(user_team, action.advance)
    if isinstance(action, CallInbounder):
        return SetInbounder(user_team, action.slot)
    if isinstance(action, SendCut):
        cutter = f"{user_team}-{action.slot}"
        holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
        ours = state.offense is user_team and cutter != holder
        return Cut(cutter, action.through) if ours else None
    if isinstance(action, SendRelocate):
        mover = f"{user_team}-{action.slot}"
        return Relocate(mover) if state.offense is user_team else None
    if isinstance(action, PostUpMate):
        return PostUp(f"{user_team}-{action.slot}") if state.offense is user_team else None
    if isinstance(action, ComeOffScreen):
        cutter = off_screen_cutter(state, user_team)
        return None if cutter is None else ComeOff(cutter, action.read)
    if isinstance(action, FlipTheScreen):
        screener = ball_screener(state, user_team)
        return None if screener is None else FlipScreen(screener)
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
    if isinstance(action, FakeShot):
        return ShotFake(holder.id)
    if isinstance(action, AttackRim):
        return Drive(holder.id)
    if isinstance(action, PullOut):
        return PullBack(holder.id)
    if isinstance(action, PostUpHere):
        return PostUp(holder.id)
    if isinstance(action, MakePostMove):
        return PostMove(holder.id, action.move)
    target = f"{user_team}-{action.slot}"
    if target == holder.id:
        return None
    return HandOff(holder.id, target) if can_hand_off(state, holder.id, target) else Pass(holder.id, target)


BALL_ACTIONS = (PassTo, TakeShot, FakeShot, AttackRim, PullOut, PostUpHere, MakePostMove)  # need it in hand


def for_the_catch(state: GameState, action: Action, user_team: Team) -> bool:
    """A ball key pressed while a pass is in the air to one of `user_team`: the app holds it
    and sends it on the catch, rather than dropping it (user, 2026-12-24: "I hit
    move/shoot/pass key etc but need to hit again")."""
    ball = state.ball
    return (isinstance(action, BALL_ACTIONS) and isinstance(ball, BallInFlight)
            and state.player(ball.receiver).team is user_team)
