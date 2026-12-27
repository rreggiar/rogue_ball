"""The court's surroundings, the score bug and the text cache (render/arena.py,
render/scoreboard.py, render/text.py)."""

import pygame
import pytest

from rogue_ball import court
from rogue_ball.render import arena, markings
from rogue_ball.render.clock_hud import clock_cluster
from rogue_ball.render.scoreboard import ROW_H, Bug, bug_rect, draw_bug
from rogue_ball.render.text import typeface
from rogue_ball.sim.state import Score, Team

COLOURS = {Team.HOME: (200, 60, 60), Team.AWAY: (55, 95, 190)}
INBOUND_ROOM = 3.0  # feet past a sideline an inbounder may stand


@pytest.fixture(scope="module")
def font():
    pygame.font.init()
    yield pygame.font.Font(None, 22)
    pygame.font.quit()


def _boxes():
    return [arena.table()] + [seat for _, seat in arena.chairs()]


def test_courtside_furniture_sits_on_the_far_apron_clear_of_an_inbounder():
    for box in _boxes():
        assert box.y0 >= court.WIDTH + INBOUND_ROOM
        assert box.y1 <= court.WIDTH + markings.APRON_SIDE
        assert 0.0 <= box.x0 < box.x1 <= court.LENGTH


def test_the_scorers_table_is_at_half_court_between_the_benches():
    table = arena.table()
    assert (table.x0 + table.x1) / 2 == court.HALF_LENGTH
    benches = {bench: [seat for b, seat in arena.chairs() if b == bench] for bench in (0, 1)}
    assert max(s.x1 for s in benches[0]) < table.x0
    assert min(s.x0 for s in benches[1]) > table.x1
    assert len(benches[0]) == len(benches[1]) >= 8


def test_the_stands_rise_row_by_row_behind_the_apron():
    baseline, sideline = arena.stands()
    for stand in (baseline, sideline):
        assert [row.front_z for row in stand[1:]] == [row.z for row in stand[:-1]]
        assert all(row.z > row.front_z for row in stand)
    assert all(p.x <= -markings.APRON_END for row in baseline for p in row.tread)
    assert all(p.y >= court.WIDTH + markings.APRON_SIDE for row in sideline for p in row.tread)


def test_the_crowd_is_the_same_every_run_and_leaves_some_seats_empty():
    first, again = arena.stands(), arena.stands()
    assert first == again
    fans = sum(len(row.fans) for stand in first for row in stand)
    seats = sum(int(row.tread[0].distance_to(row.tread[1]) // arena.SEAT_FT)
                for stand in first for row in stand)
    assert 0.6 * seats < fans < seats


def test_text_is_rendered_once_and_reused_until_the_font_changes(font):
    face = typeface(font)
    assert face.render("5", (255, 255, 255)) is face.render("5", (255, 255, 255))
    assert face.render("5", (255, 255, 255)) is not face.render("5", (0, 0, 0))
    assert face.sized(30) is face.sized(30)
    assert typeface(font) is face
    assert typeface(pygame.font.Font(None, 22)) is not face


def test_the_score_bug_stays_clear_of_the_clocks():
    for clock in clock_cluster(1280):
        assert not bug_rect().colliderect(clock)


def test_the_score_bug_shows_both_colours_and_points_at_the_team_with_the_ball(font):
    surface = pygame.Surface((1280, 720))
    # spec change (user, 2026-12-27): the game clock left the bug for the clock cluster
    bug = Bug(Score(3, 0), Team.AWAY, 2)
    rect = draw_bug(surface, typeface(font), bug, COLOURS)
    chip_x = rect.left + 2
    assert surface.get_at((chip_x, rect.top + ROW_H // 2))[:3] == COLOURS[Team.HOME]
    assert surface.get_at((chip_x, rect.top + ROW_H + ROW_H // 2))[:3] == COLOURS[Team.AWAY]
    arrow = [(x, y) for x in range(rect.left + 60, rect.right) for y in range(rect.top, rect.bottom)
             if surface.get_at((x, y))[:3] == COLOURS[Team.AWAY]]
    assert arrow and min(y for _, y in arrow) >= rect.top + ROW_H  # in the away row
