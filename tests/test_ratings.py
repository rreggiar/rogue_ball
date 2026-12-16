import random
from dataclasses import fields, replace

import pygame
import pytest

from rogue_ball.input import DEFAULT_KEYMAP, ToggleRatings
from rogue_ball.ratings import (
    GROUPS,
    Grade,
    body_level,
    feet_inches,
    grade,
    layout,
    legend,
    ratings_table,
    score,
)
from rogue_ball.render.draw import Hud, draw_frame
from rogue_ball.render.iso import IsoProjection
from rogue_ball.render.ratings import PANEL
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import (
    ARCHETYPES,
    five_out_vs_man,
    with_sampled_bodies,
    with_sampled_profiles,
)
from rogue_ball.sim.state import Team

WINDOW = (1280, 720)  # app.WINDOW
LINE_HEIGHT = 20  # draw.LINE_HEIGHT


def _sampled_state(seed: int = 3):
    rng = random.Random(seed)
    return with_sampled_bodies(with_sampled_profiles(five_out_vs_man(), rng), rng)


def test_every_profile_field_and_the_body_is_shown_once():
    shown = [c.field for _, cols in GROUPS for c in cols]
    assert sorted(shown) == sorted([f.name for f in fields(Profile)]
                                   + ["height", "wingspan", "speed"])


def test_ratings_read_on_a_0_to_99_scale_with_50_average():
    assert score(0.5) == 50
    assert score(0.0) == 0
    assert score(1.0) == 99
    assert score(0.734) == 73


def test_grades_split_at_the_league_thresholds():
    assert [grade(r) for r in (0.95, 0.8, 0.7, 0.5, 0.41, 0.4, 0.2, 0.05)] == [
        Grade.ELITE, Grade.ELITE, Grade.ABOVE, Grade.AVERAGE, Grade.AVERAGE,
        Grade.BELOW, Grade.POOR, Grade.POOR]


def test_heights_print_as_feet_and_inches():
    assert feet_inches(79.0) == "6'7\""
    assert feet_inches(83.6) == "7'0\""


def test_body_is_graded_against_the_league_not_the_slot():
    centre = ARCHETYPES[3]
    assert body_level("height", centre.body.height_in) == pytest.approx(0.5, abs=0.02)
    assert body_level("height", ARCHETYPES[5].body.height_in) > 0.6  # a centre is tall
    assert body_level("speed", ARCHETYPES[1].max_speed) > 0.6  # a guard is quick
    assert body_level("height", 60.0) == 0.0  # clipped


def test_table_lists_both_teams_users_first_with_a_cell_per_column():
    state = _sampled_state()
    table = ratings_table(state, Team.AWAY)
    assert [(heading, team) for heading, team, _ in table.teams] == [
        ("AWAY (YOU)", Team.AWAY), ("HOME", Team.HOME)]
    for _, team, rows in table.teams:
        assert [r.label for r in rows] == ["1 PG", "2 SG", "3 SF", "4 PF", "5 C"]
        assert all(len(r.cells) == len(table.columns) for r in rows)
    assert sum(n for _, n in table.groups) == len(table.columns)


def test_cells_carry_the_players_own_ratings():
    state = five_out_vs_man()
    star = replace(state.player("home-1"), profile=Profile(three=0.91, handle=0.12))
    state = replace(state, players=(star,) + state.players[1:])
    rows = ratings_table(state, Team.HOME).teams[0][2]
    cells = dict(zip(ratings_table(state, Team.HOME).columns, rows[0].cells, strict=True))
    assert (cells["3PT"].text, cells["3PT"].grade) == ("91", Grade.ELITE)
    assert (cells["HDL"].text, cells["HDL"].grade) == ("12", Grade.POOR)
    assert (cells["MID"].text, cells["MID"].grade) == ("50", Grade.AVERAGE)


def test_layout_fits_the_window_without_overlapping_columns():
    box = layout(ratings_table(_sampled_state(), Team.HOME), WINDOW, LINE_HEIGHT)
    assert 0 <= box.left and box.left + box.width <= WINDOW[0]
    assert 0 <= box.top and box.top + box.height <= WINDOW[1]
    xs = list(box.column_x)
    assert xs == sorted(xs) and len(set(xs)) == len(xs)
    assert all(a[1] < b[0] for a, b in zip(box.group_x, box.group_x[1:]))  # a gap between groups


def test_legend_names_the_toggle_key():
    assert legend("tab").endswith("TAB hide")
    assert "hide" not in legend(None)


def test_tab_toggles_the_overview_by_default():
    assert DEFAULT_KEYMAP["tab"] == ToggleRatings()


@pytest.fixture(scope="module")
def font():
    pygame.font.init()
    yield pygame.font.Font(None, 22)
    pygame.font.quit()


def test_the_overview_is_drawn_over_the_court_only_when_asked(font):
    state = _sampled_state()
    proj = IsoProjection.fit(*WINDOW)
    table = ratings_table(state, Team.HOME)
    box = layout(table, WINDOW, LINE_HEIGHT)
    corner = (box.left + 2, box.top + 2)
    without, with_table = pygame.Surface(WINDOW), pygame.Surface(WINDOW)
    draw_frame(without, proj, font, state, state, alpha=0.0, paused=True)
    draw_frame(with_table, proj, font, state, state, alpha=0.0, paused=True,
               hud=Hud(ratings=table, ratings_legend=legend("tab")))
    assert without.get_at(corner)[:3] != with_table.get_at(corner)[:3]
    panel = with_table.get_at(corner)[:3]
    assert all(abs(a - b) <= 12 for a, b in zip(panel, PANEL[:3], strict=True))
