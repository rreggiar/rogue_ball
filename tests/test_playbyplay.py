import pytest

from rogue_ball.playbyplay import describe, game_clock
from rogue_ball.sim.events import (
    AlignmentSet,
    Assisted,
    Backcourt,
    CallMissed,
    CommandRejected,
    CoverageSet,
    CutStarted,
    DefenseSet,
    DefensiveThreeSeconds,
    DoubleSet,
    DriveStarted,
    FreeThrow,
    HandlersSet,
    InbounderSet,
    LaneJumped,
    OutOfBounds,
    PassCaught,
    PassMissed,
    PassStarted,
    PassStolen,
    PickedUp,
    PlayCalled,
    PossessionStarted,
    PressureSet,
    PullBackStarted,
    Rebound,
    Screened,
    ScreenSet,
    ShotClockViolation,
    ShotMade,
    ShotMissed,
    ShotTaken,
    StealMissed,
    Switched,
    TimeoutCalled,
    Trapped,
)


def test_game_clock():
    assert game_clock(0) == "00:00"
    assert game_clock(20 * 75) == "01:15"


@pytest.mark.parametrize("event, text", [
    (PassStarted(20, "home-1", "home-3", 24.0, 34), "00:01  home 1 passes to home 3"),
    (DriveStarted(20, "home-1", 8.2, 25.0), "00:01  home 1 drives"),
    (CutStarted(20, "home-4"), "00:01  home 4 cuts backdoor"),
    (CutStarted(20, "home-4", through=True), "00:01  home 4 cuts through"),
    (PressureSet(20, "away", "press shooters"), "00:01  away defense: press shooters"),
    (LaneJumped(20, "away-2"), "00:01  away 2 jumps the lane"),
    (PassStolen(20, "away-2", "home-1"), "00:01  away 2 steals it from home 1"),
    (StealMissed(20, "away-2"), "00:01  away 2 can't get a hand on it"),
    (PickedUp(20, "home-1", "away-5"), "00:01  away 5 makes home 1 pick up his dribble"),
    (Trapped(20, "away-5", "home-1"), "00:01  away 5 traps 1"),
    (DoubleSet(20, "away", 3), "00:01  away defense: double 3"),
    (DoubleSet(20, "away", None), "00:01  away defense: no double"),
    (ShotClockViolation(20, "home", "home-1"), "00:01  shot clock violation on home: turnover"),
    # spec change: the call also comes on a missed pass that rolls out, charged to the
    # passer, who may be nowhere near the line (user log leadPasses.jsonl, tick 7589)
    (OutOfBounds(20, "home", "home-1"), "00:01  out of bounds off home 1: turnover"),
    (PassMissed(20, "home-2", "home-4", 5.2), "00:01  home 2's pass gets by home 4: loose ball"),
    (Backcourt(20, "home", "home-1"), "00:01  backcourt on home 1: turnover"),
    (ShotMade(20, "away-2", 3, 3, 5), "00:01  away 2 scores 3: home 3, away 5"),
    (Assisted(20, "away-4", "away-2"), "00:01  assist: away 4"),
    (DefensiveThreeSeconds(20, "away", "away-5"),
     "00:01  defensive three seconds on away 5: technical foul"),
    (CallMissed(20, "defensive three seconds", "away-5", "ref-1", 5.0, 25.0),
     "00:01  no call: defensive three seconds on away 5"),
    (FreeThrow(20, "home-2", True, 4, 5), "00:01  home 2 makes the free throw: home 4, away 5"),
    (FreeThrow(20, "home-2", False, 3, 5), "00:01  home 2 misses the free throw"),
    (ShotMissed(20, "home-4"), "00:01  home 4 misses"),
    (Rebound(20, "away-5", False), "00:01  defensive rebound, away 5"),
    (PossessionStarted(20, "away", 2), "00:01  away ball"),
    (DefenseSet(20, "home", "2-3 zone"), "00:01  home defense: 2-3 zone"),
    (CoverageSet(20, "away", "hedge"), "00:01  away defense: hedge screens"),
    (InbounderSet(20, "away", 5), "00:01  away inbounder: 5"),
    (HandlersSet(20, "away", 3, 1), "00:01  away handlers: 3, then 1"),
    (InbounderSet(20, "away", None), "00:01  away inbounder: nearest the rim"),
    (AlignmentSet(20, "home", "horns"), "00:01  home offense: horns"),
    (PlayCalled(20, "home", "spain pick and roll"), "00:01  home runs spain pick and roll"),
    (ScreenSet(20, "home-5", "home-1"), "00:01  home 5 sets a screen for 1"),
    (Screened(20, "away-1", "home-5", 16), "00:01  away 1 is caught on the screen"),
    (Switched(20, "away-1", "away-5"), "00:01  away 1 and 5 switch"),
    (TimeoutCalled(20, "home", False, 6), "00:01  timeout home (6 left)"),
    (TimeoutCalled(20, "away", True, 1), "00:01  timeout away, to the 28 (1 left)"),
    (CommandRejected(20, "Shoot(...)", "shooter does not hold the ball"),
     "00:01  rejected: shooter does not hold the ball"),
])
def test_lines(event, text):
    assert describe(event) == text


def test_shot_line_shows_odds_but_not_the_result():
    line = describe(ShotTaken(20, "home-1", "three", 25.0, 3.0, 0.0, 0.31, True, 45))
    assert line == "00:01  home 1 shoots: three, 25 ft, 31%"


def test_a_dunk_is_called_a_dunk():
    line = describe(ShotTaken(20, "home-5", "rim", 2.0, 9.0, 0.0, 0.98, True, 30, dunk=True))
    assert line == "00:01  home 5 goes up for the dunk: 2 ft, 98%"


def test_catches_are_skipped():
    assert describe(PassCaught(20, "home-1", "home-3")) is None


def test_a_pull_back_is_called():
    assert describe(PullBackStarted(20, "home-1", 30.0, 25.0)) == "00:01  home 1 pulls back"


def test_a_line_is_stamped_with_the_game_clock_when_there_is_one():
    from rogue_ball.sim.events import FiveSeconds

    assert describe(FiveSeconds(20 * 75, "home-3"), "Q4 1:05").startswith("Q4 1:05  five")
    assert describe(FiveSeconds(20 * 75, "home-3")).startswith("01:15  five")


def test_common_fouls_and_the_foul_call_read():
    from rogue_ball.sim.events import CommonFoul, FoulSet
    assert describe(CommonFoul(20, "home-1", "away-2", 2), "1:00") \
        .endswith("to the line for 2")
    assert describe(CommonFoul(20, "home-1", "away-2", 0), "1:00").endswith("inbounds")
    assert describe(FoulSet(20, "away", True, None), "1:00").endswith("foul whoever has it")
