"""Commands: the only way the UI or an AI changes the game. Applied at tick boundaries."""

from dataclasses import dataclass

from rogue_ball.sim.plays import Play
from rogue_ball.sim.state import (
    BreakDefense,
    Coverage,
    Glass,
    Help,
    Pace,
    Pickup,
    Pressure,
    Scheme,
    Team,
)


@dataclass(frozen=True)
class Command:
    pass


@dataclass(frozen=True)
class Pass(Command):
    passer: str
    receiver: str
    misread: bool = False  # he saw every lane as open deciding it: thrown as his usual pass


@dataclass(frozen=True)
class Shoot(Command):
    shooter: str


@dataclass(frozen=True)
class Drive(Command):
    """The ball-handler attacks the rim."""

    player: str


@dataclass(frozen=True)
class PullBack(Command):
    """The ball-handler retreats straight away from the rim, to make space."""

    player: str


@dataclass(frozen=True)
class ShotFake(Command):
    """The ball-handler shows the shot: the man closing on him may bite (sim/fake.py)."""

    player: str


@dataclass(frozen=True)
class Steer(Command):
    """The ball-handler runs where he is pointed: (dx, dy) is a direction on the court,
    (0, 0) stops him. Free control by the user (sim/driving.py)."""

    player: str
    dx: float
    dy: float


@dataclass(frozen=True)
class Cut(Command):
    """An off-ball offensive player back-cuts to the rim, then returns to his alignment
    spot; cutting `through`, he comes out on the far side and the outs rotate to fill."""

    player: str
    through: bool = False


@dataclass(frozen=True)
class Relocate(Command):
    """An off-ball offensive player whose defender has left him to help on a drive moves
    behind the help: a drift along the arc, or a dive to the dunker spot (sim/relocate.py)."""

    player: str


@dataclass(frozen=True)
class HandOff(Command):
    """The ball-handler hands the ball to a teammate: at once if he is in reach, else as
    soon as the teammate running at him for it gets there (sim/handoff.py)."""

    giver: str
    receiver: str


@dataclass(frozen=True)
class ComeOff(Command):
    """A cutter's read coming off an off-ball screen: curl, straight, fade or back (cut). `screener` names the screen (floppy has two), else the nearest set for him
    (sim/offscreens.py)."""

    player: str
    read: str
    screener: str | None = None


@dataclass(frozen=True)
class FlipScreen(Command):
    """A ball screener re-sets his screen on the handler's other side, once per screen: the
    answer to his man's guard jumping it (ice). The user's key or the computer's read."""

    screener: str


@dataclass(frozen=True)
class SetDefense(Command):
    """A team's defensive call; takes effect immediately and lasts until changed."""

    team: Team
    scheme: Scheme


@dataclass(frozen=True)
class SetPressure(Command):
    """A team's defensive pressure; takes effect immediately and lasts until changed."""

    team: Team
    pressure: Pressure


@dataclass(frozen=True)
class SetCoverage(Command):
    """A team's screen coverage; takes effect immediately and lasts until changed."""

    team: Team
    coverage: Coverage


@dataclass(frozen=True)
class SetDouble(Command):
    """Double the opponent in `slot` whenever he has the ball in the half court (None: no
    double); takes effect immediately and lasts until changed."""

    team: Team
    slot: int | None


@dataclass(frozen=True)
class SetDeny(Command):
    """Keep the ball from the opponent in `slot` (None: no one): his defender denies him,
    stays home and picks him up in transition; takes effect immediately, lasts until changed."""

    team: Team
    slot: int | None


@dataclass(frozen=True)
class SetFoul(Command):
    """Foul on purpose (`on`): the team's man nearest the ball fouls the holder, or only
    the opponent in `slot` when he has it (None: whoever has it), as soon as he can reach
    him off the shot. Lasts until changed (sim/common_fouls.py)."""

    team: Team
    on: bool
    slot: int | None = None


@dataclass(frozen=True)
class SetHelp(Command):
    """How readily a team helps on a beaten drive; takes effect immediately, lasts until changed."""

    team: Team
    help: Help


@dataclass(frozen=True)
class SetGlass(Command):
    """A team's glass call for when it shoots; lasts until changed."""

    team: Team
    glass: Glass


@dataclass(frozen=True)
class SetBreakDefense(Command):
    """How a team defends the other team's break; lasts until changed."""

    team: Team
    call: BreakDefense


@dataclass(frozen=True)
class SetPace(Command):
    """A team's pace after it gets the ball (push or pull); lasts until changed."""

    team: Team
    pace: Pace


@dataclass(frozen=True)
class SetAlignment(Command):
    """A team's offensive alignment, by name (see `alignments.ALIGNMENTS`); lasts until
    changed. Plays are run out of it and do not change it."""

    team: Team
    name: str


@dataclass(frozen=True)
class SetInbounder(Command):
    """Who throws the ball in for a team after the other team scores: a slot (1-5), or
    None for the player nearest the rim other than the point guard; lasts until changed."""

    team: Team
    slot: int | None


@dataclass(frozen=True)
class SetHandlers(Command):
    """A team's ball handlers by slot, primary then secondary (two different slots 1-5);
    lasts until changed."""

    team: Team
    primary: int
    secondary: int


@dataclass(frozen=True)
class SetMatchup(Command):
    """In man, call a team's defender in slot `defender` (1-5) onto the opponent in slot
    `man` (None: no call, the natural matchup); whoever was called on that man takes the
    defender's old call. Lasts until changed (sim/matchups.py)."""

    team: Team
    defender: int
    man: int | None


@dataclass(frozen=True)
class CallTimeout(Command):
    """A team calls a timeout (sim/timeouts.py): granted with the ball dead, or live in
    its own hands. `advance`: in the last two minutes, throw in from the 28-ft hash in the
    frontcourt, if the ball is still in the backcourt (NBA rule 5-VI.7)."""

    team: Team
    advance: bool = False


@dataclass(frozen=True)
class SetPickup(Command):
    """In man, how far from the rim a team's defenders meet the opponent in slot `man`
    (1-5): at the arc (the default), high, or at half court. Lasts until changed
    (sim/pickup.py)."""

    team: Team
    man: int
    pickup: Pickup


@dataclass(frozen=True)
class CallPlay(Command):
    """The offense starts a play; it replaces any play in progress. Passing, shooting
    and driving stay available throughout. `screeners` (player ids) fill the play's
    screener roles in order; empty leaves every role to its own slot. `receivers` fill its
    hand-off receiver roles (`Play.receiver_roles`) the same way."""

    team: Team
    play: Play
    screeners: tuple[str, ...] = ()
    receivers: tuple[str, ...] = ()


@dataclass(frozen=True)
class PostUp(Command):
    """A player posts up (sim/post.py). Off the ball he runs to the ball-side block and
    seals his defender there for an entry; with the ball (dribble alive, in the frontcourt,
    within post range) he turns his back to the basket where he stands. A posting holder
    backs down with `Drive` and shoots a hook or turnaround with `Shoot`."""

    player: str


@dataclass(frozen=True)
class PostMove(Command):
    """A posting holder's move: `move` is "drop step" (spin baseline past his defender to
    the rim) or "face up" (turn to face the rim and play from there)."""

    player: str
    move: str
