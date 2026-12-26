from dataclasses import replace

from rogue_ball.box_score import COLUMNS, BoxScore, Line, box_table
from rogue_ball.sim.events import (
    Assisted,
    Backcourt,
    BallStripped,
    FiveSeconds,
    FreeThrow,
    OutOfBounds,
    PassCaught,
    PassStolen,
    Rebound,
    ShotBlocked,
    ShotClockViolation,
    ShotMade,
    ShotMissed,
    ShotTaken,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Score


def _shot(tick, shooter, zone, made):
    return ShotTaken(tick, shooter, zone, 20.0, 4.0, 0.0, 0.4, made, tick + 10)


GAME = [
    PassCaught(1, "home-1", "home-3"),  # not counted
    _shot(2, "home-3", "corner3", True),
    ShotMade(12, "home-3", 3, 3, 0),
    Assisted(12, "home-1", "home-3"),  # to the passer
    _shot(20, "away-1", "rim", False),
    ShotMissed(30, "away-1"),
    Rebound(31, "home-5", False),
    _shot(40, "home-5", "rim", True),
    ShotMade(50, "home-5", 2, 5, 0),
    _shot(60, "away-2", "mid", False),
    ShotBlocked(60, "away-2", "home-4"),  # a blocked shot is still an attempt
    Rebound(61, "away-2", True),
    _shot(70, "away-2", "three", False),
    ShotMissed(80, "away-2"),
    Rebound(81, "home-5", False),
    PassStolen(90, "away-3", "home-1"),
    BallStripped(100, "home-2", "away-3"),
    ShotClockViolation(120, "away", "away-1"),
    FiveSeconds(140, "home-4"),
]


def test_a_game_is_tallied_per_player():
    box = BoxScore().record_all(GAME)
    assert box.line("home-3") == Line(pts=3, fgm=1, fga=1, tpm=1, tpa=1)
    assert box.line("home-5") == Line(pts=2, fgm=1, fga=1, reb=2)
    assert box.line("away-1") == Line(fga=1, to=1)
    assert box.line("away-2") == Line(fga=2, tpa=1, reb=1)
    assert box.line("away-3") == Line(stl=1, to=1)
    assert box.line("home-1") == Line(ast=1, to=1)
    assert box.line("home-2") == Line(stl=1)
    assert box.line("home-4") == Line(to=1)  # the block isn't a column


def test_out_of_bounds_and_backcourt_are_the_holder_s_turnovers():
    box = BoxScore().record_all([OutOfBounds(1, "home", "home-2"), Backcourt(2, "home", "home-2")])
    assert box.line("home-2") == Line(to=2)


def test_a_made_free_throw_is_a_point_for_its_shooter():
    box = BoxScore().record_all([FreeThrow(1, "home-2", True, 1, 0), FreeThrow(2, "home-2", False, 1, 0)])
    assert box.line("home-2") == Line(pts=1, ftm=1, fta=2)


def test_a_fouled_miss_is_no_attempt_but_a_fouled_make_is():
    miss = ShotTaken(1, "home-2", "rim", 2.0, 1.0, 0.0, 0.5, False, 10, fouled=True)
    make = ShotTaken(20, "home-2", "rim", 2.0, 1.0, 0.0, 0.5, True, 30, fouled=True)
    box = BoxScore().record_all([miss, make])
    assert (box.line("home-2").fga, box.line("home-2").fgm) == (1, 0)


def test_recording_leaves_the_old_box_unchanged():
    empty = BoxScore()
    empty.record(Rebound(1, "home-5", False))
    assert empty.line("home-5") == Line()


def test_a_line_reads_in_column_order():
    line = Line(pts=7, fgm=3, fga=8, tpm=1, tpa=4, ftm=2, fta=3, reb=5, ast=4, stl=2, to=3)
    assert line.cells() == ("7", "3-8", "1-4", "2-3", "5", "4", "2", "3")
    assert len(line.cells()) == len(COLUMNS)


def test_the_table_has_both_teams_with_their_scores_and_every_player():
    state = replace(five_out_vs_man(), score=Score(5, 0))
    home, away = box_table(BoxScore().record_all(GAME), state)
    assert (home.heading, away.heading) == ("HOME 5", "AWAY 0")
    assert [r.label for r in home.rows] == ["1", "2", "3", "4", "5"]
    assert home.rows[0].cells == ("0", "0-0", "0-0", "0-0", "0", "1", "0", "1")
    assert home.rows[2].cells == ("3", "1-1", "1-1", "0-0", "0", "0", "0", "0")
    assert away.rows[4].cells == ("0", "0-0", "0-0", "0-0", "0", "0", "0", "0")
