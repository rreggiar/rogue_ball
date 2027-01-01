"""Structured game events emitted by the simulation."""

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import TextIO


@dataclass(frozen=True)
class Event:
    tick: int

    @property
    def kind(self) -> str:
        return type(self).__name__


@dataclass(frozen=True)
class PassStarted(Event):
    passer: str
    receiver: str
    distance: float
    arrival_tick: int
    pass_type: str = "chest"  # how it was thrown (sim/pass_types.py PassType)


@dataclass(frozen=True)
class Inbounded(Event):
    inbounder: str
    receiver: str


@dataclass(frozen=True)
class FiveSeconds(Event):
    """The inbounder held the ball out of bounds for five seconds: a turnover."""

    inbounder: str


@dataclass(frozen=True)
class PickedUp(Event):
    """`defender` stayed in front of `holder` until he picked up his dribble."""

    holder: str
    defender: str


@dataclass(frozen=True)
class ShotClockViolation(Event):
    """`team` did not get a shot up in time: a turnover; `holder` had the ball."""

    team: str
    holder: str


@dataclass(frozen=True)
class ThreeSeconds(Event):
    """`player` stayed in the lane three seconds while `team` had the ball: a turnover."""

    team: str
    player: str
    ref: str | None = None  # the calling referee (sim/referees.py); None: no crew
    x: float | None = None  # feet: where he saw it
    y: float | None = None


@dataclass(frozen=True)
class OutOfBounds(Event):
    """`player` of `team` had the ball with a foot on or over a line: a turnover."""

    team: str
    player: str


@dataclass(frozen=True)
class Backcourt(Event):
    """`player` of `team` had the ball in the backcourt after his team had brought it
    into the frontcourt: a turnover."""

    team: str
    player: str


@dataclass(frozen=True)
class DefensiveThreeSeconds(Event):
    """`player` of `team` stayed in the lane three seconds on defense without guarding
    anyone: a technical foul, one free throw for the other team, which keeps the ball."""

    team: str
    player: str
    ref: str | None = None  # the calling referee (sim/referees.py); None: no crew
    x: float | None = None  # feet: where he saw it
    y: float | None = None


@dataclass(frozen=True)
class PeriodEnded(Event):
    period: int
    home: int  # score at the buzzer
    away: int


@dataclass(frozen=True)
class GameOver(Event):
    home: int
    away: int


@dataclass(frozen=True)
class CallMissed(Event):
    """No referee saw `player`'s infraction (`call`: a sim/referees.py kind); play goes on.
    `ref` had the best look at it, at (`x`, `y`)."""

    call: str
    player: str
    ref: str
    x: float
    y: float


@dataclass(frozen=True)
class ShootingFoul(Event):
    shooter: str
    defender: str
    ref: str | None = None  # the calling referee (sim/referees.py); None: no crew
    x: float | None = None  # feet: where he saw it
    y: float | None = None
    call: str | None = None  # a contact judged off the shot (sim/contact_fouls.py `judge`):
    #   its sim/referees.py kind; None: a foul of the shot's odds (sim/shooting.py)


@dataclass(frozen=True)
class Charge(Event):
    """An offensive foul: `holder` ran into `defender`, who was set (sim/contact_fouls.py).
    The ball goes over."""

    holder: str
    defender: str
    ref: str | None = None  # the calling referee (sim/referees.py); None: no crew
    x: float | None = None  # feet: where he saw it
    y: float | None = None


@dataclass(frozen=True)
class FreeThrow(Event):
    shooter: str
    made: bool
    home: int  # score after the free throw
    away: int


@dataclass(frozen=True)
class DriveStarted(Event):
    player: str
    target_x: float
    target_y: float


@dataclass(frozen=True)
class PullBackStarted(Event):
    player: str
    target_x: float
    target_y: float


@dataclass(frozen=True)
class Steered(Event):
    player: str
    target_x: float
    target_y: float


@dataclass(frozen=True)
class CutStarted(Event):
    player: str
    through: bool = False


@dataclass(frozen=True)
class Relocated(Event):
    player: str
    dive: bool = False


@dataclass(frozen=True)
class LaneJumped(Event):
    defender: str


@dataclass(frozen=True)
class PassStolen(Event):
    defender: str
    passer: str


@dataclass(frozen=True)
class StealMissed(Event):
    defender: str


@dataclass(frozen=True)
class PassDeflected(Event):
    """`defender` got a hand to `passer`'s pass but could not hold it: it is loose
    (sim/lanes.py, sim/carom.py `tipped`). Whoever gets it decides what it was: a steal
    (BallStripped) or not."""

    defender: str
    passer: str


@dataclass(frozen=True)
class KnockedLoose(Event):
    """`defender` knocked the ball from `holder`'s hands: it is loose (sim/carom.py
    `stripped`). Whoever gets it decides what it was: a steal (BallStripped) or not."""

    defender: str
    holder: str


@dataclass(frozen=True)
class KnockedOut(Event):
    """A ball `player` knocked loose went out of bounds off him: `team`, the other side,
    keeps it (no turnover; sim/rebounding.py)."""

    team: str
    player: str


@dataclass(frozen=True)
class BallStripped(Event):
    """`defender` stripped `holder`: his team has the ball (a steal and a turnover)."""

    defender: str
    holder: str


@dataclass(frozen=True)
class HandedOff(Event):
    """`giver` handed the ball to `receiver` (sim/handoff.py)."""

    giver: str
    receiver: str


@dataclass(frozen=True)
class HandoffBobbled(Event):
    """The hand-off was fumbled; `defender` crowded it (None: nobody did)."""

    giver: str
    receiver: str
    defender: str | None


@dataclass(frozen=True)
class Crossed(Event):
    """`holder` made a move on `defender` in an on-ball duel (sim/onball.py)."""

    holder: str
    defender: str


@dataclass(frozen=True)
class ShotFaked(Event):
    player: str


@dataclass(frozen=True)
class FakeBit(Event):
    defender: str
    shooter: str


@dataclass(frozen=True)
class BeatenOnBall(Event):
    holder: str
    defender: str


@dataclass(frozen=True)
class CoverageSet(Event):
    team: str
    coverage: str


@dataclass(frozen=True)
class Switched(Event):
    defender: str  # now guards the screener
    other: str  # now guards the player screened for


@dataclass(frozen=True)
class MatchedUp(Event):
    defender: str
    man: str  # his new man, on the match-up call (sim/swaps.py)


@dataclass(frozen=True)
class SwappedBack(Event):
    defender: str
    other: str  # the two traded men


@dataclass(frozen=True)
class HelpSet(Event):
    team: str
    help: str


@dataclass(frozen=True)
class DoubleSet(Event):
    team: str
    slot: int | None


@dataclass(frozen=True)
class DenySet(Event):
    team: str
    slot: int | None


@dataclass(frozen=True)
class MatchupSet(Event):
    team: str
    calls: tuple[int | None, ...]  # for defender slot i, his called man's slot (or None)


@dataclass(frozen=True)
class FoulSet(Event):
    team: str
    on: bool
    slot: int | None  # the opponent's man to foul; None: whoever has the ball


@dataclass(frozen=True)
class CommonFoul(Event):
    """A personal foul off the shot (sim/common_fouls.py): `shots` free throws in the
    bonus, else none (the offense throws it in)."""

    fouled: str
    defender: str
    shots: int
    x: float | None = None  # feet: where it was
    y: float | None = None
    call: str | None = None  # a contact foul's sim/referees.py kind (a block, a reach-in);
    #   None: called on purpose (sim/common_fouls.py `commit_foul`)


@dataclass(frozen=True)
class TimeoutCalled(Event):
    team: str
    advance: bool  # the throw-in moves up to the 28-ft hash (NBA rule 5-VI.7)
    left: int  # the team's timeouts left after this one


@dataclass(frozen=True)
class PickupSet(Event):
    team: str
    slot: int  # the opponent's
    pickup: str


@dataclass(frozen=True)
class Helped(Event):
    defender: str  # left his man to stop the drive
    holder: str


@dataclass(frozen=True)
class Trapped(Event):
    defender: str  # left his man to trap the ball with the handler's defender
    holder: str


@dataclass(frozen=True)
class Rotated(Event):
    defender: str  # left his man to pick up the helper's
    man: str


@dataclass(frozen=True)
class Backfilled(Event):
    defender: str  # sank off his man to split him and the man the rotator left
    man: str  # the rotator's man


@dataclass(frozen=True)
class Loaded(Event):
    defender: str  # the low man, left his man for the roll lane
    screener: str


@dataclass(frozen=True)
class Tagged(Event):
    defender: str  # the low man, left his man to tag a man loose to the rim
    runner: str


@dataclass(frozen=True)
class Scrambled(Event):
    defender: str  # the helper and the rotator keep each other's men
    other: str


@dataclass(frozen=True)
class PlayCalled(Event):
    team: str
    play: str


@dataclass(frozen=True)
class PlayStepped(Event):
    play: str
    step: int  # 1-based


@dataclass(frozen=True)
class PlayBroken(Event):
    play: str
    step: int  # 1-based: the step that never triggered


@dataclass(frozen=True)
class PlayEnded(Event):
    play: str


@dataclass(frozen=True)
class ScreenSet(Event):
    screener: str
    screened_for: str


@dataclass(frozen=True)
class ScreenFlipped(Event):
    screener: str
    screened_for: str
    side: str  # the side he sets it on now


@dataclass(frozen=True)
class CameOff(Event):
    """A cutter's read off an off-ball screen (sim/offscreens.py)."""

    player: str
    screener: str
    read: str  # curl | straight | fade


@dataclass(frozen=True)
class Screened(Event):
    defender: str  # met a set screen of `screener`'s: what it costs him is the contact and the
    screener: str  # way round (sim/contact.py, sim/chase.py), not a fixed hold


@dataclass(frozen=True)
class PassCaught(Event):
    passer: str
    receiver: str


@dataclass(frozen=True)
class PassMissed(Event):
    """The pass came down `by` feet from `receiver`, beyond his reach: it is loose."""

    passer: str
    receiver: str
    by: float


@dataclass(frozen=True)
class LooseBallRecovered(Event):
    """`player` picked up a loose pass from `passer`; not `offensive`: a turnover. Also
    the offense getting back a ball knocked from `passer`'s hands (a strip it kept)."""

    player: str
    offensive: bool
    passer: str


@dataclass(frozen=True)
class ShotTaken(Event):
    shooter: str
    zone: str
    distance: float
    contest: float  # feet from the nearest defender's hand to the ball (shooting.contest_distance)
    facing_off: float  # degrees between shooter heading and the rim
    probability: float
    made: bool  # rolled at release; revealed by ShotMade / ShotMissed on arrival
    arrival_tick: int
    dunk: bool = False
    fouled: bool = False  # a shooting foul on it (ShootingFoul): a fouled miss is no attempt
    expected: float = 0.0  # expected points at release, free throws included (sim/fouls.py)


@dataclass(frozen=True)
class ShotBlocked(Event):
    shooter: str
    blocker: str


@dataclass(frozen=True)
class ShotMade(Event):
    shooter: str
    points: int
    home: int  # score after the basket
    away: int


@dataclass(frozen=True)
class Assisted(Event):
    """`passer` assisted the basket `scorer` just made (sim/assists.py)."""

    passer: str
    scorer: str


@dataclass(frozen=True)
class ShotMissed(Event):
    shooter: str


@dataclass(frozen=True)
class BoxedOut(Event):
    defender: str
    man: str
    held: bool  # False: the crasher beat the box-out


@dataclass(frozen=True)
class Rebound(Event):
    player: str
    offensive: bool


@dataclass(frozen=True)
class TeamRebound(Event):
    """A miss or a block touched the floor out of bounds at (`x`, `y`) before anyone got
    it: `team` has a team rebound and the ball out of bounds, the other team after a miss
    (off the shooting team), the shooting team after a block (off the blocker)."""

    team: str
    x: float
    y: float


@dataclass(frozen=True)
class PossessionStarted(Event):
    offense: str
    possession: int


@dataclass(frozen=True)
class DefenseSet(Event):
    team: str
    scheme: str


@dataclass(frozen=True)
class PressureSet(Event):
    team: str
    pressure: str


@dataclass(frozen=True)
class CoachRead(Event):
    """Why a computer coach changed calls: written by the coach, not the sim (`calls`,
    e.g. "coverage hedge"; `reason`, what he read)."""

    team: str
    calls: list[str]
    reason: str


@dataclass(frozen=True)
class GlassSet(Event):
    team: str
    glass: str


@dataclass(frozen=True)
class BreakDefenseSet(Event):
    team: str
    call: str


@dataclass(frozen=True)
class PaceSet(Event):
    team: str
    pace: str


@dataclass(frozen=True)
class AlignmentSet(Event):
    team: str
    name: str


@dataclass(frozen=True)
class InbounderSet(Event):
    team: str
    slot: int | None


@dataclass(frozen=True)
class HandlersSet(Event):
    team: str
    primary: int
    secondary: int


@dataclass(frozen=True)
class PostedUp(Event):
    """He posts up (sim/post.py): `ball`, with it in his hands; else sealing for an entry."""

    player: str
    ball: bool


@dataclass(frozen=True)
class Sealed(Event):
    """The post man has his defender pinned on his back: an entry can come in."""

    player: str
    defender: str


@dataclass(frozen=True)
class DropStepped(Event):
    """A drop step: `won`, he spun past `defender` to the rim; else he was stood up."""

    player: str
    defender: str
    won: bool


@dataclass(frozen=True)
class FacedUp(Event):
    player: str


@dataclass(frozen=True)
class CommandRejected(Event):
    command: str
    reason: str


def to_record(event: Event) -> dict:
    """Flat, JSON-serialisable form of an event: {"kind": ..., "tick": ..., fields...}."""
    return {"kind": event.kind, **asdict(event)}


class EventLog:
    """Appends events to a text stream as JSON Lines."""

    def __init__(self, stream: TextIO):
        self._stream = stream

    def write(self, events: Iterable[Event]) -> None:
        for e in events:
            self._stream.write(json.dumps(to_record(e)) + "\n")
