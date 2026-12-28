import itertools
import math

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render import markings


def _length(line):
    return sum(a.distance_to(b) for a, b in itertools.pairwise(line))


def test_dashes_alternate_dash_and_gap_along_a_line():
    line = [Point(0, 0), Point(10, 0)]
    cut = markings.dashes(line, dash=1.0)
    assert len(cut) == 5
    assert [round(d[0].x, 6) for d in cut] == [0.0, 2.0, 4.0, 6.0, 8.0]
    assert all(_length(d) == pytest.approx(1.0) for d in cut)


def test_dashes_follow_a_curve():
    half = markings.arc(Point(0, 0), 6.0, 0.0, math.pi)
    cut = markings.dashes(half, dash=1.0)
    assert sum(_length(d) for d in cut) == pytest.approx(_length(half) / 2, abs=1.0)


@pytest.mark.parametrize("rim", [court.LEFT_RIM, court.RIGHT_RIM])
def test_the_three_point_line_runs_from_the_baseline_and_meets_the_arc(rim):
    three = max(markings.court_end_lines(rim), key=_length)
    baseline = rim.x - court.RIM_FROM_BASELINE * markings.toward(rim)
    assert three[0].x == pytest.approx(baseline) == pytest.approx(three[-1].x)
    assert {round(abs(p.y - rim.y), 6) for p in (three[0], three[-1])} == {court.CORNER_THREE_DISTANCE}
    assert all(p.distance_to(rim) == pytest.approx(court.THREE_POINT_RADIUS) for p in three[2:-2])


@pytest.mark.parametrize("rim", [court.LEFT_RIM, court.RIGHT_RIM])
def test_every_marking_at_an_end_is_on_the_court_and_in_its_half(rim):
    for line in markings.court_end_lines(rim):
        for p in line:
            assert -1e-9 <= p.y <= court.WIDTH + 1e-9
            assert (p.x <= court.HALF_LENGTH) == (rim.x < court.HALF_LENGTH)


def test_the_restricted_area_closes_on_the_backboard_face():
    rim = court.LEFT_RIM
    board_x = court.BACKBOARD_FROM_BASELINE
    ra = [line for line in markings.court_end_lines(rim)
          if any(p.distance_to(rim) == pytest.approx(court.RESTRICTED_AREA_RADIUS) for p in line[1:-1])
          and len(line) > 10]
    assert len(ra) == 1
    assert ra[0][0].x == pytest.approx(board_x) == pytest.approx(ra[0][-1].x)


def test_planks_tile_the_court_across_its_width():
    planks = markings.planks()
    assert planks[0][0] == 0.0 and planks[-1][1] == court.WIDTH
    assert all(a[1] == b[0] for a, b in itertools.pairwise(planks))


def test_the_apron_surrounds_the_court():
    xs = [p.x for p in markings.apron()]
    ys = [p.y for p in markings.apron()]
    assert min(xs) < 0 < court.LENGTH < max(xs)
    assert min(ys) < 0 < court.WIDTH < max(ys)
