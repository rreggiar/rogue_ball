"""One-line play-by-play text for game events. Pure; no pygame.

Shot results are not given away at release: `ShotTaken` carries the rolled outcome,
but the line only shows the odds; `ShotMade` / `ShotMissed` report it on arrival.
"""

from rogue_ball.sim.common_fouls import foul_text
from rogue_ball.sim.events import (
    AlignmentSet,
    Assisted,
    Backcourt,
    Backfilled,
    BallStripped,
    BeatenOnBall,
    BreakDefenseSet,
    CallMissed,
    Charge,
    CommandRejected,
    CommonFoul,
    CoverageSet,
    CutStarted,
    DefenseSet,
    DefensiveThreeSeconds,
    DenySet,
    DoubleSet,
    DriveStarted,
    Event,
    FakeBit,
    FiveSeconds,
    FoulSet,
    FreeThrow,
    GameOver,
    GlassSet,
    HandlersSet,
    Helped,
    HelpSet,
    Inbounded,
    InbounderSet,
    KnockedLoose,
    KnockedOut,
    LaneJumped,
    Loaded,
    MatchupSet,
    OutOfBounds,
    PaceSet,
    PassDeflected,
    PassMissed,
    PassStarted,
    PassStolen,
    PeriodEnded,
    PickedUp,
    PickupSet,
    PlayCalled,
    PossessionStarted,
    PressureSet,
    PullBackStarted,
    Rebound,
    Relocated,
    Rotated,
    Scrambled,
    Screened,
    ScreenFlipped,
    ScreenSet,
    ShootingFoul,
    ShotBlocked,
    ShotClockViolation,
    ShotFaked,
    ShotMade,
    ShotMissed,
    ShotTaken,
    StealMissed,
    Switched,
    Tagged,
    TeamRebound,
    ThreeSeconds,
    TimeoutCalled,
    Trapped,
)
from rogue_ball.sim.matchups import matchups_text
from rogue_ball.sim.state import FoulCall
from rogue_ball.sim.step import TICK_HZ


def game_clock(tick: int) -> str:
    seconds = tick // TICK_HZ
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def who(player_id: str) -> str:
    team, number = player_id.split("-")
    return f"{team} {number}"


def describe(event: Event, clock: str | None = None) -> str | None:
    """The play-by-play line for `event`, or None if it isn't worth a line. `clock`: the
    game clock as the arena shows it ('Q4 1:05'), stamped on the line; without one (no
    game, drills) the line is stamped with the time played."""
    match event:
        case PassStarted():
            text = f"{who(event.passer)} passes to {who(event.receiver)}"
        case Inbounded():
            text = f"{who(event.inbounder)} inbounds to {who(event.receiver)}"
        case FiveSeconds():
            text = f"five seconds on {who(event.inbounder)}: turnover"
        case ShotClockViolation():
            text = f"shot clock violation on {event.team}: turnover"
        case ThreeSeconds():
            text = f"three seconds on {who(event.player)}: turnover"
        case KnockedLoose():
            text = f"{who(event.defender)} knocks it loose from {who(event.holder)}"
        case KnockedOut():
            text = f"knocked out of bounds off {who(event.player)}: {event.team} ball"
        case OutOfBounds():
            text = f"out of bounds off {who(event.player)}: turnover"  # a foot out, or his pass rolled out
        case PassMissed():
            text = f"{who(event.passer)}'s pass gets by {who(event.receiver)}: loose ball"
        case Backcourt():
            text = f"backcourt on {who(event.player)}: turnover"
        case DefensiveThreeSeconds():
            text = f"defensive three seconds on {who(event.player)}: technical foul"
        case CallMissed():
            text = f"no call: {event.call} on {who(event.player)}"
        case CommonFoul(shots=0):
            text = f"foul on {who(event.defender)}, {who(event.fouled)}'s team inbounds"
        case CommonFoul():
            text = (f"foul on {who(event.defender)}, {who(event.fouled)} to the line for "
                    f"{event.shots}")
        case ShootingFoul():
            text = f"shooting foul on {who(event.defender)}, {who(event.shooter)} to the line"
        case Charge():
            text = f"charge on {who(event.holder)}, {who(event.defender)} takes it: turnover"
        case FreeThrow(made=True):
            text = (f"{who(event.shooter)} makes the free throw: "
                    f"home {event.home}, away {event.away}")
        case FreeThrow():
            text = f"{who(event.shooter)} misses the free throw"
        case PeriodEnded():
            text = f"end of period {event.period}: home {event.home}, away {event.away}"
        case GameOver():
            text = f"final: home {event.home}, away {event.away}"
        case DriveStarted():
            text = f"{who(event.player)} drives"
        case PullBackStarted():
            text = f"{who(event.player)} pulls back"
        case ShotFaked():
            text = f"{who(event.player)} shows the shot"
        case FakeBit():
            text = f"{who(event.defender)} bites on {who(event.shooter)}'s fake"
        case CutStarted():
            text = f"{who(event.player)} cuts {'through' if event.through else 'backdoor'}"
        case Relocated():
            text = f"{who(event.player)} {'dives' if event.dive else 'drifts'} behind the help"
        case LaneJumped():
            text = f"{who(event.defender)} jumps the lane"
        case PassStolen():
            text = f"{who(event.defender)} steals it from {who(event.passer)}"
        case BallStripped():
            text = f"{who(event.defender)} strips {who(event.holder)}"
        case BeatenOnBall():
            text = f"{who(event.holder)} beats {who(event.defender)} off the dribble"
        case PickedUp():
            text = f"{who(event.defender)} makes {who(event.holder)} pick up his dribble"
        case BallStripped():
            text = f"{who(event.defender)} strips {who(event.holder)}"
        case BeatenOnBall():
            text = f"{who(event.holder)} beats {who(event.defender)} off the dribble"
        case StealMissed():
            text = f"{who(event.defender)} can't get a hand on it"
        case PassDeflected():
            text = f"{who(event.defender)} tips {who(event.passer)}'s pass loose"
        case ShotTaken(dunk=True):
            text = (f"{who(event.shooter)} goes up for the dunk: {event.distance:.0f} ft, "
                    f"{event.probability:.0%}")
        case ShotTaken():
            text = (f"{who(event.shooter)} shoots: {event.zone}, {event.distance:.0f} ft, "
                    f"{event.probability:.0%}")
        case ShotMade():
            text = f"{who(event.shooter)} scores {event.points}: home {event.home}, away {event.away}"
        case Assisted():
            text = f"assist: {who(event.passer)}"
        case ShotMissed():
            text = f"{who(event.shooter)} misses"
        case ShotBlocked():
            text = f"{who(event.blocker)} blocks {who(event.shooter)}"
        case Rebound():
            text = f"{'offensive' if event.offensive else 'defensive'} rebound, {who(event.player)}"
        case TeamRebound():
            text = f"out of bounds: {event.team} team rebound"
        case PossessionStarted():
            text = f"{event.offense} ball"
        case DefenseSet():
            text = f"{event.team} defense: {event.scheme}"
        case PressureSet():
            text = f"{event.team} defense: {event.pressure}"
        case GlassSet():
            text = f"{event.team} offense: {event.glass}"
        case BreakDefenseSet():
            text = f"{event.team} defense: {event.call}"
        case PaceSet():
            text = f"{event.team} offense: {event.pace} the ball up"
        case AlignmentSet():
            text = f"{event.team} offense: {event.name}"
        case HandlersSet():
            text = f"{event.team} handlers: {event.primary}, then {event.secondary}"
        case InbounderSet():
            slot = "nearest the rim" if event.slot is None else str(event.slot)
            text = f"{event.team} inbounder: {slot}"
        case CoverageSet():
            text = f"{event.team} defense: {event.coverage} screens"
        case DoubleSet():
            text = f"{event.team} defense: " + ("no double" if event.slot is None
                                                 else f"double {event.slot}")
        case FoulSet():
            text = f"{event.team} defense: foul {foul_text(FoulCall(event.on, event.slot))}"
        case DenySet():
            text = f"{event.team} defense: " + ("no deny" if event.slot is None
                                                 else f"deny {event.slot}")
        case MatchupSet():
            text = f"{event.team} defense: matchups {matchups_text(event.calls)}"
        case PickupSet():
            text = f"{event.team} defense: pick up {event.slot} {event.pickup}"
        case TimeoutCalled():
            text = (f"timeout {event.team}" + (", to the 28" if event.advance else "")
                    + f" ({event.left} left)")
        case HelpSet():
            text = f"{event.team} defense: {event.help}"
        case Helped():
            text = f"{who(event.defender)} helps on {event.holder.split('-')[1]}"
        case Trapped():
            text = f"{who(event.defender)} traps {event.holder.split('-')[1]}"
        case Loaded():
            text = f"{who(event.defender)} loads to the roll"
        case Tagged():
            text = f"{who(event.defender)} tags {event.runner.split('-')[1]}"
        case Rotated():
            text = f"{who(event.defender)} rotates to {event.man.split('-')[1]}"
        case Backfilled():
            text = f"{who(event.defender)} backfills behind {event.man.split('-')[1]}"
        case Scrambled():
            text = f"{who(event.defender)} and {event.other.split('-')[1]} stay switched"
        case PlayCalled():
            text = f"{event.team} runs {event.play}"
        case ScreenSet():
            text = f"{who(event.screener)} sets a screen for {event.screened_for.split('-')[1]}"
        case ScreenFlipped():
            text = f"{who(event.screener)} flips the screen to {event.screened_for.split('-')[1]}'s {event.side}"
        case Screened():
            text = f"{who(event.defender)} is caught on the screen"
        case Switched():
            text = f"{who(event.defender)} and {event.other.split('-')[1]} switch"
        case CommandRejected():
            text = f"rejected: {event.reason}"
        case _:
            return None
    return f"{clock or game_clock(event.tick)}  {text}"
