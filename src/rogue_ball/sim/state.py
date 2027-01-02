"""Immutable game state. Positions in court feet, headings in radians (see court.py)."""

import math
from dataclasses import dataclass, field
from enum import StrEnum

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.alignments import DEFAULT_ALIGNMENT
from rogue_ball.sim.ball_path import BallPath
from rogue_ball.sim.pass_types import PassType
from rogue_ball.sim.plays import Play
from rogue_ball.sim.profile import Profile


class Team(StrEnum):
    HOME = "home"
    AWAY = "away"

    @property
    def opponent(self) -> "Team":
        return Team.AWAY if self is Team.HOME else Team.HOME


BASE_RADIUS = 1.0  # feet of court a RADIUS_WEIGHT body takes, centre to edge
RADIUS_WEIGHT = 215.0  # lb


PULL_UP_INSIDE = 1.0  # feet: a pull-up stays this far inside the lines (driving.INSIDE_LINES)

@dataclass(frozen=True)
class Body:
    """A player's size: his slot's archetype, or sampled around it (setup.sample_body).
    The defaults are the roster mean, the mean of setup.ARCHETYPES (sampling is centred on
    them): code that scales by "an average body" (Body()) is at 1.0 for a typical player."""

    height_in: float = 78.9
    weight_lb: float = 220.8
    wingspan_in: float = 83.2

    @property
    def radius(self) -> float:
        """Feet: how much floor the body occupies; grows with weight."""
        return BASE_RADIUS * math.sqrt(self.weight_lb / RADIUS_WEIGHT)

    @property
    def reach(self) -> float:
        """Feet: standing reach, approximated as 0.8 x height + 0.5 x wingspan."""
        return (0.8 * self.height_in + 0.5 * self.wingspan_in) / 12.0


@dataclass(frozen=True)
class Player:
    id: str
    team: Team
    position: Point
    heading: float
    target_heading: float
    turn_rate: float  # radians per second
    target: Point  # where the player is trying to go
    velocity: Point  # feet per second, as an (x, y) vector
    max_speed: float  # feet per second
    acceleration: float  # feet per second squared
    assignment: str | None = None  # defenders: the offensive player they guard
    man_seen: Point | None = None  # man defenders: where they last saw their man
    unseen_ticks: int = 0  # man defenders: ticks since they last saw their man
    man_run: Point = Point(0.0, 0.0)  # man defenders: his man's velocity as he reads it, lagging it (sim/vision.py)
    route: tuple[Point, ...] = ()  # waypoints after `target`, taken in order on arrival
    screen_for: str | None = None  # offense: the teammate he is screening for
    screen_side: str = "right"  # left / right of the screened player as he faces the rim,
    # or behind: the rim side of the screened player's defender
    screen_set: bool = False  # offense: the screen is set (he has arrived and stopped)
    screen_at: Point | None = None  # offense: an off-ball screen set at this floor spot
    screen_facing: float | None = None  # offense: radians, the way his set screen walls a defender (sim/screens.py)
    screen_flipped: bool = False  # offense: he has flipped this screen to the other side (`FlipScreen`)
    came_off: str | None = None  # offense: the off-ball screener whose screen he has read
    rolling: bool = False  # offense: rolling to the rim off a screen (until he arrives)
    held_until: int = 0  # tick until which he takes no new step: reacting to a beat or a fake (sim/movement.py)
    aloft_until: int = 0  # tick until which his feet are off the floor: his run carries him (sim/fake.py)
    hips: float | None = None  # radians, the way his hips are squared, which way he runs forward; None: with his heading (sim/hips.py)
    lead: float = 0.0  # his lead foot in stance: +1 right foot forward, -1 left, 0 square (sim/stance.py)
    screened_by: tuple[str, ...] = ()  # defense: screeners who already caught him (or he switched)
    chase: str | None = None  # defense: how he plays his man's off-ball screen (sim/chase.py)
    drop_step: tuple[str, int, float] | None = None  # offense: (his man, tick, side) of a drop step not yet past or stood up (sim/post.py)
    spin_read: float | None = None  # defense: the side (+1/-1, sim/post.py `spin_side`) he has committed to on his man's drop step; None: not yet
    closing: tuple[str, int] | None = None  # defense: (his man, tick) of the closeout he is running on him: the ball went to his man with him off (sim/closeout.py)
    closeout: float | None = None  # defense: how he has committed to arrive on that closeout (sim/defense.py SHORT, FLY, FLOWN: flown by); None: not yet
    dueled_by: str | None = None  # offense: the defender of his last on-ball duel
    fronted_by: tuple[str, ...] = ()  # offense: the defenders in front of his hip, each beaten when it gets past (sim/onball.py `hip_beat`)
    moved_at: int | None = None  # offense: tick of his last move on the ball, a hard redirect (sim/onball.py)
    moved_from: Point | None = None  # offense: the unit heading that move turned off; None from a stand
    in_lane_since: int | None = None  # tick his three-second count began, on offense or defense (sim/three_seconds.py)
    inside: Point | None = None  # offense: the spot in the lane he is working (his roll's end), stepping out of the lane and back in to it for his count (sim/three_seconds.py)
    inside_until: int = 0  # offense: the tick he gives up that spot, if the ball has not come (sim/three_seconds.py)
    cleared_on: tuple[str, int | None] | None = None  # defense: the look (holder, catch tick) he cleared the paint on (sim/three_seconds.py)
    cleared_to: float = 0.0  # defense: the side of the lane he cleared to, its y (sim/three_seconds.py)
    low_since: int | None = None  # defense: the tick he has held the low man's role since, recognized or not yet (sim/lowman.py)
    handoff_from: str | None = None  # offense: the teammate whose hand-off he is running at (sim/handoff.py)
    handed_off: bool = False  # offense: his screen is the body of a hand-off he just made (sim/handoff.py)
    posting: bool = False  # offense: posting up, back to the basket: sealing on the block, or backing down with the ball (sim/post.py)
    post_until: int = 0  # offense: off the ball, the tick his post-up ends unless the entry comes (sim/post.py)
    sent: bool = False  # offense: running where a play or an alignment call sent him: his part until he gets there (sim/spacing.py)
    body: Body = Body()
    profile: Profile = field(default_factory=Profile)  # skill and mental ratings (sim/profile.py)

    @property
    def squared(self) -> float:
        """The way his hips are squared (`hips`), his heading until stance sets them."""
        return self.heading if self.hips is None else self.hips

    @property
    def pull_up(self) -> Point:
        """Where he comes to rest if he stops now: on along his run by his braking distance
        (v^2 / 2a), kept PULL_UP_INSIDE inside the lines. A stop aimed at the spot he is on
        overruns it and walks back (user log steering_fixes.jsonl: a back step after every
        inbound catch). The tick's stride before he brakes still carries him a few inches
        past it, to settle back (0.4 ft at a sprint)."""
        speed = math.hypot(self.velocity.x, self.velocity.y)
        if speed == 0.0:
            return self.position
        brake = speed / (2.0 * self.acceleration)  # braking distance over speed
        rest = Point(self.position.x + self.velocity.x * brake,
                     self.position.y + self.velocity.y * brake)
        return court.keep_inside(rest, PULL_UP_INSIDE)


@dataclass(frozen=True)
class BallHeld:
    holder: str
    picked_up: bool = False  # he has stopped his dribble: he can pass or shoot, not move
    caught: int | None = None  # tick he caught it off a pass: his gather runs from here (sim/gather.py)
    gather: float | None = None  # seconds from that catch to his release, from his body at it (sim/gather.py)
    ready: bool = False  # he was set for that catch: feet and hips (sim/gather.py)
    shot_at: int | None = None  # tick his gathered shot goes up: he is committed to it
    stride: bool = False  # gathering that shot in his steps to the rim: he keeps moving
    handoff_to: str | None = None  # the teammate he hands it to once in reach (sim/handoff.py)
    reached_back: bool = False  # he caught a pass thrown behind his run: he sheds all his speed (sim/passing.py)
    faked_at: int | None = None  # tick he shot-faked on this hold: one fake a hold (sim/fake.py)
    dribbled: bool = False  # he has put it on the floor this hold; not yet: triple threat (sim/dribble.py)
    bitten: tuple[str, ...] = ()  # the defenders who left their feet on his fake (sim/fake.py)


@dataclass(frozen=True)
class LaneRead:
    """A defender jumping a pass: he heads for `point`, which the ball passes at `tick`."""

    defender: str
    point: Point
    tick: int


@dataclass(frozen=True)
class BallInFlight:
    passer: str
    receiver: str
    start: Point
    end: Point
    launch_tick: int
    arrival_tick: int
    read: LaneRead | None = None
    pass_type: PassType = PassType.CHEST  # how it was thrown, so how it flies (sim/pass_types.py)


@dataclass(frozen=True)
class BallShot:
    """A shot in the air. The outcome is rolled at release and revealed on arrival."""

    shooter: str
    start: Point
    end: Point  # the rim
    launch_tick: int
    arrival_tick: int
    made: bool
    points: int
    fouled_by: str | None = None  # a shooting foul (sim/fouls.py): free throws on arrival
    dunk: bool = False  # thrown down, not shot (ShotTaken.dunk): for the renderer


@dataclass(frozen=True)
class BallLoose:
    """A missed shot coming off the rim (or a blocked one, off the blocker): it falls at
    `end` on `arrival_tick` and lies there until someone gets to it. Or a pass nobody
    caught (`passed_by`), rolling on from where it came down, or one knocked from the
    handler's hands (`stripped_by`).

    With a `path` (sim/ball_path.py) the ball moves along it instead, off the rim and
    board, bouncing and rolling, from `launch_tick` (the path's time 0): `end` is then
    where it first comes down within an average man's reach on a jump, on `arrival_tick`.
    `chasing`: who has gone after it (sim/rebounding.py)."""

    start: Point  # the rim
    end: Point  # where it comes down
    launch_tick: int
    arrival_tick: int
    shooter: str | None = None  # whose miss it is: the glass call places him
    shot_distance: float = 0.0  # feet he shot it from
    blocked_by: str | None = None  # a blocked shot: it never reached the rim
    free_throw: bool = False  # a missed last free throw, off a lined-up lane
    dunk: bool = False  # a missed or blocked dunk: for the renderer
    passed_by: str | None = None  # a pass nobody caught (sim/passing.py): it rolls from `start`
    thrown_tick: int | None = None  # that pass's release: its miss is read from here (sim/miss_read.py)
    stripped_by: str | None = None  # knocked from `stripped_from`'s hands (sim/carom.py)
    stripped_from: str | None = None
    path: BallPath | None = None  # how it moves; None: straight from `start` to `end`
    chasing: frozenset[str] = frozenset()  # who is going after it

    @property
    def race(self) -> bool:
        """On the floor, not off the rim: a loose pass or a strip, a race for it rather
        than a board (sim/rebounding.py)."""
        return self.passed_by is not None or self.stripped_by is not None


@dataclass(frozen=True)
class BallDead:
    """After a make: the ball drops through the net to the floor under the rim (`end`) on
    `arrival_tick` and lies there until `inbounder` picks it up to throw it in from
    `spot`, out of bounds, to `receiver`. After a violation it is dead where it was
    (`end`), and the referee hands it to the inbounder at his spot (`handed`)."""

    start: Point  # the rim
    end: Point  # the floor under it
    launch_tick: int
    arrival_tick: int
    inbounder: str
    receiver: str
    spot: Point
    handed: bool = False


@dataclass(frozen=True)
class BallOut:
    """The inbounder has the dead ball and is taking it out to `spot` to throw it in. The
    five-second count runs from `since`, the tick he got it. `out`: the tick he reached his
    spot (None until then). `called`: a throw-in called before he was set, to this teammate;
    he makes it once he is. `handed`: the referee hands it to him at his spot (after a
    violation), so the count runs from `out`, the ball first at his disposal there. `steered`:
    once his handler steers the receiver, he goes where pointed, not back to meet it."""

    inbounder: str
    receiver: str
    spot: Point
    since: int
    called: str | None = None
    out: int | None = None
    handed: bool = False
    steered: bool = False  # the receiver is steered to get open (sim/driving.py launch_steer)


@dataclass(frozen=True)
class BallAtLine:
    """A shooting foul's free throws, between shots (sim/fouls.py): the shooter holds the
    dead ball at the line while the lane lines up, and shoots once it is `release_tick` and
    he is there. `left`: free throws still to take, the next included."""

    shooter: str
    left: int
    release_tick: int


@dataclass(frozen=True)
class BallFreeThrow:
    """A free throw in the air, from the line (`start`) to the rim (`end`); it is rolled on
    arrival. `left`: free throws still to take, this one included."""

    shooter: str
    start: Point
    end: Point
    launch_tick: int
    arrival_tick: int
    left: int


Ball = BallHeld | BallInFlight | BallShot | BallLoose | BallDead | BallOut | BallAtLine | BallFreeThrow


@dataclass(frozen=True)
class Score:
    home: int = 0
    away: int = 0

    def __getitem__(self, team: Team) -> int:
        return self.home if team is Team.HOME else self.away

    def add(self, team: Team, points: int) -> "Score":
        if team is Team.HOME:
            return Score(self.home + points, self.away)
        return Score(self.home, self.away + points)


class Scheme(StrEnum):
    """Defensive scheme a team can call."""

    MAN = "man"
    ZONE_2_3 = "2-3 zone"


class Pressure(StrEnum):
    """How hard a team's defenders guard their man: help (pack) vs denial (press)."""

    PACK = "pack the paint"
    NORMAL = "normal pressure"
    PRESS = "press shooters"


class BreakDefense(StrEnum):
    """How a team defends the other team's break (transition), against push or pull."""

    NORMAL = "normal transition"
    GET_BACK = "get back"  # sprint back
    PRESS = "full-court press"  # pick up the ball in the backcourt, deny the outlet


class Coverage(StrEnum):
    """How man defenders play a screen (pick and roll coverage)."""

    DROP = "drop"  # the screener's defender sinks toward the rim: contain the roll
    HEDGE = "hedge"  # he steps out in front of the handler until the screener leaves
    SWITCH = "switch"  # the two defenders swap men: no gap, but maybe a mismatch
    BLITZ = "blitz"  # he traps the handler with his defender (sim/trap.py); his man is tagged
    ICE = "ice"  # the handler's man jumps the screen side; the big drops on the side he is sent


class Help(StrEnum):
    """How readily a team's defenders leave their men to stop a drive that has beaten its
    defender (sim/help.py), and to rotate to the helper's man."""

    STAY_HOME = "stay home"  # help only off a poor shooter, and only if close
    NORMAL = "normal help"
    LOAD = "load up"  # help off anyone who can get there


class Glass(StrEnum):
    """What a team's players do when it shoots: chase the miss or get back on defense."""

    CRASH = "crash the glass"
    BALANCE = "balance the floor"
    BACK = "get back"



@dataclass(frozen=True)
class GlassCalls:
    """Each team's glass call, used when it shoots."""

    home: Glass = Glass.BALANCE
    away: Glass = Glass.BALANCE

    def __getitem__(self, team: Team) -> Glass:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, glass: Glass) -> "GlassCalls":
        return replace(self, **{str(team): glass})


class Pace(StrEnum):
    """How a team brings the ball up after it changes hands."""

    PUSH = "push"  # sprint: the wings fill the corner lanes, a big runs to the rim
    PULL = "pull"  # bring it up into the alignment at a normal pace


@dataclass(frozen=True)
class PaceCalls:
    """Each team's pace call, used whenever it gets the ball."""

    home: Pace = Pace.PULL
    away: Pace = Pace.PULL

    def __getitem__(self, team: Team) -> Pace:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, pace: Pace) -> "PaceCalls":
        return replace(self, **{str(team): pace})


DEFAULT_HANDLERS = (1, 2)


@dataclass(frozen=True)
class HandlerCalls:
    """Each team's ball handlers by slot: (primary, secondary). The primary is the outlet
    man and receives the throw-in; the secondary receives it when the primary takes it out.
    Lasts until changed (`SetHandlers`)."""

    home: tuple[int, int] = DEFAULT_HANDLERS
    away: tuple[int, int] = DEFAULT_HANDLERS

    def __getitem__(self, team: Team) -> tuple[int, int]:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, slots: tuple[int, int]) -> "HandlerCalls":
        return replace(self, **{str(team): slots})


@dataclass(frozen=True)
class InboundCalls:
    """Who throws the ball in after the other team scores: a slot (1-5) per team, or None
    for the default, the player nearest the rim other than the point guard."""

    home: int | None = None
    away: int | None = None

    def __getitem__(self, team: Team) -> int | None:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, slot: int | None) -> "InboundCalls":
        return replace(self, **{str(team): slot})


@dataclass(frozen=True)
class AlignmentCalls:
    """Each team's offensive alignment (a name in `alignments.ALIGNMENTS`): where its
    players spread when no play moves them. Lasts until changed; plays do not change it."""

    home: str = DEFAULT_ALIGNMENT
    away: str = DEFAULT_ALIGNMENT

    def __getitem__(self, team: Team) -> str:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, name: str) -> "AlignmentCalls":
        return replace(self, **{str(team): name})


NO_MATCHUPS: tuple[int | None, ...] = (None,) * 5


class Pickup(StrEnum):
    """How far from the rim a team's defenders meet one of the opponents (sim/pickup.py)."""

    ARC = "at the arc"
    HIGH = "high"
    HALF = "half court"


ALL_AT_THE_ARC: tuple[Pickup, ...] = (Pickup.ARC,) * 5


@dataclass(frozen=True)
class PickupCalls:
    """Each team's pickup point for each opponent: for the opponent's slot i, index i - 1.
    Lasts until changed (`SetPickup`)."""

    home: tuple[Pickup, ...] = ALL_AT_THE_ARC
    away: tuple[Pickup, ...] = ALL_AT_THE_ARC

    def __getitem__(self, team: Team) -> tuple[Pickup, ...]:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, calls: tuple[Pickup, ...]) -> "PickupCalls":
        return replace(self, **{str(team): calls})


@dataclass(frozen=True)
class FoulCall:
    """A team's call to foul on purpose (sim/common_fouls.py): `on`, its man nearest the
    ball goes and fouls the holder, `slot` the opponent's man to foul (None: whoever has
    it). Lasts until changed (`SetFoul`)."""

    on: bool = False
    slot: int | None = None


@dataclass(frozen=True)
class FoulCalls:
    home: FoulCall = FoulCall()
    away: FoulCall = FoulCall()

    def __getitem__(self, team: Team) -> FoulCall:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, call: FoulCall) -> "FoulCalls":
        return replace(self, **{str(team): call})


@dataclass(frozen=True)
class TeamFouls:
    """Each team's personal fouls this period, and those in its last two minutes, for the
    bonus (NBA rule 12B-V; sim/common_fouls.py `in_bonus`). Cleared at each period."""

    home: int = 0
    away: int = 0
    home_late: int = 0
    away_late: int = 0

    def __getitem__(self, team: Team) -> int:
        return self.home if team is Team.HOME else self.away

    def late(self, team: Team) -> int:
        return self.home_late if team is Team.HOME else self.away_late

    def add(self, team: Team, late: bool) -> "TeamFouls":
        changes = {str(team): self[team] + 1}
        if late:
            changes[f"{team}_late"] = self.late(team) + 1
        return replace(self, **changes)


@dataclass(frozen=True)
class Timeouts:
    """Each team's charged timeouts this game, as (period, ticks left on its clock) when
    each was called (sim/timeouts.py counts what is left from these)."""

    home: tuple[tuple[int, int], ...] = ()
    away: tuple[tuple[int, int], ...] = ()

    def __getitem__(self, team: Team) -> tuple[tuple[int, int], ...]:
        return self.home if team is Team.HOME else self.away

    def charge(self, team: Team, period: int, left: int) -> "Timeouts":
        return replace(self, **{str(team): (*self[team], (period, left))})


@dataclass(frozen=True)
class MatchupCalls:
    """Each team's called matchups in man (sim/matchups.py): for defender slot i, the
    opponent's slot he is called on (index i - 1), or None to leave him to the natural
    matchup. Lasts until changed (`SetMatchup`)."""

    home: tuple[int | None, ...] = NO_MATCHUPS
    away: tuple[int | None, ...] = NO_MATCHUPS

    def __getitem__(self, team: Team) -> tuple[int | None, ...]:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, calls: tuple[int | None, ...]) -> "MatchupCalls":
        return replace(self, **{str(team): calls})


PRESSURE_LEVEL = {Pressure.PACK: 0.2, Pressure.NORMAL: 0.5, Pressure.PRESS: 0.85}


@dataclass(frozen=True)
class DefenseCalls:
    """The scheme, pressure, screen coverage, break defense, help, double (the slot of
    the opponent to double when he has the ball, or None) and deny (the slot of the
    opponent kept from the ball, or None) each team plays on defense."""

    home: Scheme = Scheme.MAN
    away: Scheme = Scheme.MAN
    home_pressure: Pressure = Pressure.NORMAL
    away_pressure: Pressure = Pressure.NORMAL
    home_coverage: Coverage = Coverage.DROP
    away_coverage: Coverage = Coverage.DROP
    home_break: BreakDefense = BreakDefense.NORMAL
    away_break: BreakDefense = BreakDefense.NORMAL
    home_help: Help = Help.NORMAL
    away_help: Help = Help.NORMAL
    home_double: int | None = None
    away_double: int | None = None
    home_deny: int | None = None
    away_deny: int | None = None

    def __getitem__(self, team: Team) -> Scheme:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, scheme: Scheme) -> "DefenseCalls":
        return replace(self, **{str(team): scheme})

    def pressure(self, team: Team) -> Pressure:
        return self.home_pressure if team is Team.HOME else self.away_pressure

    def set_pressure(self, team: Team, pressure: Pressure) -> "DefenseCalls":
        return replace(self, **{f"{team}_pressure": pressure})

    def coverage(self, team: Team) -> Coverage:
        return self.home_coverage if team is Team.HOME else self.away_coverage

    def set_coverage(self, team: Team, coverage: Coverage) -> "DefenseCalls":
        return replace(self, **{f"{team}_coverage": coverage})

    def break_defense(self, team: Team) -> BreakDefense:
        return self.home_break if team is Team.HOME else self.away_break

    def set_break_defense(self, team: Team, call: BreakDefense) -> "DefenseCalls":
        return replace(self, **{f"{team}_break": call})

    def help(self, team: Team) -> Help:
        return self.home_help if team is Team.HOME else self.away_help

    def set_help(self, team: Team, call: Help) -> "DefenseCalls":
        return replace(self, **{f"{team}_help": call})

    def double(self, team: Team) -> int | None:
        return self.home_double if team is Team.HOME else self.away_double

    def set_double(self, team: Team, slot: int | None) -> "DefenseCalls":
        return replace(self, **{f"{team}_double": slot})

    def deny(self, team: Team) -> int | None:
        return self.home_deny if team is Team.HOME else self.away_deny

    def set_deny(self, team: Team, slot: int | None) -> "DefenseCalls":
        return replace(self, **{f"{team}_deny": slot})


@dataclass(frozen=True)
class RunningPlay:
    """The offense's play in progress: `index` is the next step, `step_tick` when the
    previous step fired (or the call). `cast[r - 1]` is the player in play role r. `hand`
    is -1 when the play runs mirrored, out of a left-leaning alignment."""

    play: Play
    index: int
    step_tick: int
    cast: tuple[str, ...]
    hand: int = 1


@dataclass(frozen=True)
class Helping:
    """A help episode in progress (sim/help.py): the drive by `holder` got loose at tick
    `since`; `helper` left his man to stop it at `helped_at`; `rotator` left his to pick up
    the helper's at `rotated_at`; `backfill` sank off his to split his man and the
    rotator's; `low`, the low man, left his on his read of it to meet it at the rim
    (sim/lowman.py `rotate_low_man`)."""

    holder: str
    since: int
    helper: str | None = None
    helped_at: int = 0
    rotator: str | None = None
    rotated_at: int = 0
    backfill: str | None = None
    low: str | None = None


@dataclass(frozen=True)
class Trapping:
    """A trap in progress (sim/trap.py): `holder` is to be trapped from tick `since`;
    `trapper` left his man to trap him at `trapped_at`; `rotator` left his to tag the
    trapper's. `double`: a double on a named man, not a blitz of a screen."""

    holder: str
    since: int
    trapper: str | None = None
    trapped_at: int = 0
    rotator: str | None = None
    double: bool = False


@dataclass(frozen=True)
class BoxingOut:
    """A box-out on a miss (sim/boxout.py): `defender` gets between `man`, a crasher, and
    the ball. `held` he holds him; else the crasher beat it and is by him."""

    defender: str
    man: str
    held: bool


@dataclass(frozen=True)
class Loading:
    """The roll covered from the weak side (sim/load.py): `low` left his man for the lane
    of `screener` (who screens for `holder` behind a hedge or a blitz, or with `tag` is any
    man loose to the rim); `splitter` guards his own man and the low man's; `nail`, the
    defender at the nail (sim/nail.py), races the low man to a skip to the low man's man."""

    holder: str
    screener: str
    low: str
    splitter: str | None = None
    tag: bool = False  # a tag on a man loose to the rim (any man coverage), not a coverage load
    since: int = 0  # tick the tag began: the low man goes after his reaction time
    settled_since: int | None = None  # tag: tick the runner stopped being loose
    nail: str | None = None  # the nail defender while the ball is held: the X-out's other man


@dataclass(frozen=True)
class AssistChance:
    """The scorer's last catch, from `passer` at tick `caught` (sim/assists.py). `created`:
    the tick he made his own shot after it (beat his man, drove late, posted, an iso);
    `shot`: the tick he let it go."""

    passer: str
    scorer: str
    caught: int
    created: int | None = None
    shot: int | None = None


@dataclass(frozen=True)
class GameClock:
    """The game's periods (sim/periods.py)."""

    period: int  # 1-4, then overtimes
    left: int  # ticks left on the period's clock
    opening: Team  # who had the ball to start the game
    final: bool = False  # the game is over
    running: bool = False  # the clock runs: stopped by a whistle, started by a touch


class Role(StrEnum):
    """A referee's spot in the crew (sim/referees.py)."""

    LEAD = "lead"  # on the baseline the offense attacks
    TRAIL = "trail"  # on his sideline, behind the ball
    SLOT = "slot"  # on the other sideline, at the free-throw line extended


@dataclass(frozen=True)
class Ref:
    id: str  # "ref-1".."ref-3": fixed for the game, while roles swap on a change of ends
    role: Role
    position: Point
    heading: float = 0.0  # radians: he watches the ball


@dataclass(frozen=True)
class Crew:
    """The game's three referees (sim/referees.py): a matchup setting, not a coach's call."""

    refs: tuple[Ref, ...]
    basket: Point  # the end they are set up at: a change of ends swaps lead and trail
    trail_side: float  # +1 or -1: the trail's sideline (y), the slot's the other
    accuracy: float = 0.5  # league percentile 0..1: how few calls the crew misses


@dataclass(frozen=True)
class GameState:
    tick: int
    players: tuple[Player, ...]
    ball: Ball
    offense: Team
    basket: Point  # the rim the offense attacks
    score: Score = Score()
    possession: int = 1  # count of possessions so far, starting at 1
    calls: DefenseCalls = DefenseCalls()
    glass: GlassCalls = GlassCalls()
    inbound: InboundCalls = InboundCalls()
    handlers: HandlerCalls = HandlerCalls()
    alignment: AlignmentCalls = AlignmentCalls()
    pace: PaceCalls = PaceCalls()
    matchups: MatchupCalls = MatchupCalls()
    pickups: PickupCalls = PickupCalls()
    fouls: FoulCalls = FoulCalls()  # calls to foul on purpose (sim/common_fouls.py)
    team_fouls: TeamFouls = TeamFouls()  # this period's, for the bonus
    timeouts: Timeouts = Timeouts()  # charged so far (sim/timeouts.py)
    play: RunningPlay | None = None
    transition: bool = False  # the ball changed hands and the new offense has not settled
    helping: Helping | None = None  # the defense's help on a loose drive (sim/help.py)
    trapping: Trapping | None = None  # the defense's trap on the ball (sim/trap.py)
    stand: tuple[str, int] | None = None  # (holder, tick he has stood on it from): sim/stall.py
    loading: Loading | None = None  # the low man on the roll (sim/load.py)
    boxing: tuple[BoxingOut, ...] = ()  # box-outs on a shot or a loose ball (sim/boxout.py)
    shot_clock_ends: int | None = None  # tick the shot clock runs out; None: off (sim/shot_clock.py)
    shot_clock_next: float | None = None  # seconds the offense's clock starts at on its next
    # catch, held over a whistle (sim/shot_clock.py `held_over`); None: the usual reset
    game: GameClock | None = None  # periods and a final buzzer; None: play runs on (sim/periods.py)
    frontcourt: int | None = None  # the possession whose ball reached its frontcourt (sim/bounds.py)
    assist: AssistChance | None = None  # the last catch, for crediting an assist (sim/assists.py)
    crew: Crew | None = None  # the referees (sim/referees.py); None: every infraction is called

    def player(self, player_id: str) -> Player:
        for p in self.players:
            if p.id == player_id:
                return p
        raise KeyError(player_id)

    def team(self, team: Team) -> tuple[Player, ...]:
        return tuple(p for p in self.players if p.team is team)


def ball_position(state: GameState) -> Point:
    """Where the ball is at the current tick: on its path if it has one, else straight-line
    flight between ticks."""
    ball = state.ball
    if isinstance(ball, BallHeld):
        return state.player(ball.holder).position
    if isinstance(ball, BallOut):
        return state.player(ball.inbounder).position
    if isinstance(ball, BallAtLine):
        return state.player(ball.shooter).position
    if isinstance(ball, BallLoose) and ball.path is not None:
        return ball.path.point(ball.path.since(state.tick, ball.launch_tick))
    frac = (state.tick - ball.launch_tick) / (ball.arrival_tick - ball.launch_tick)
    frac = min(max(frac, 0.0), 1.0)
    return Point(ball.start.x + (ball.end.x - ball.start.x) * frac,
                 ball.start.y + (ball.end.y - ball.start.y) * frac)
