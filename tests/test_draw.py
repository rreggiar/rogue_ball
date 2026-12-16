from dataclasses import replace

import pygame
import pytest

from rogue_ball import court
from rogue_ball.render.draw import BALL, RIM, SHADOW, TEAM_COLOURS, draw_frame
from rogue_ball.render.elevation import RIM_HEIGHT, ball_height
from rogue_ball.render.figure import HEAD_CENTRE
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.inbound import dead_ball
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import ball_position


@pytest.fixture(scope="module")
def font():
    pygame.font.init()
    yield pygame.font.Font(None, 18)
    pygame.font.quit()


def test_players_drawn_in_team_colour_with_the_head_at_body_height(font):
    surface = pygame.Surface((1280, 720))
    proj = IsoProjection.fit(1280, 720)
    state = five_out_vs_man()
    draw_frame(surface, proj, font, state, state, alpha=0.0, paused=False)
    for pid in ["home-2", "home-4", "away-3"]:
        p = state.player(pid)
        sx, sy = proj.to_screen(p.position, HEAD_CENTRE * p.body.height_in / 12.0)
        assert surface.get_at((round(sx), round(sy)))[:3] == TEAM_COLOURS[p.team]


def test_the_rim_is_drawn_raised_above_its_floor_spot(font):
    surface = pygame.Surface((1280, 720))
    proj = IsoProjection.fit(1280, 720)
    state = five_out_vs_man()
    draw_frame(surface, proj, font, state, state, alpha=0.0, paused=False)
    front = court.Point(court.LEFT_RIM.x + 0.75, court.LEFT_RIM.y)  # the rim's near edge
    sx, sy = proj.to_screen(front, RIM_HEIGHT)
    raised = {surface.get_at((round(sx) + dx, round(sy) + dy))[:3]
              for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    assert RIM in raised
    fx, fy = proj.to_screen(court.LEFT_RIM)
    assert surface.get_at((round(fx), round(fy)))[:3] == SHADOW  # only a shadow on the floor


@pytest.mark.parametrize("rim", [court.LEFT_RIM, court.RIGHT_RIM])
def test_a_make_is_drawn_in_front_of_the_hoop_at_either_end(font, rim):
    surface = pygame.Surface((1280, 720))
    state = dead_ball(replace(five_out_vs_man(), basket=rim), 20)
    state = replace(state, tick=state.tick + 2)
    proj = IsoProjection.centred_on(rim, 12.0, 1280, 720)
    draw_frame(surface, proj, font, state, state, alpha=0.0, paused=False)
    sx, sy = proj.to_screen(ball_position(state), ball_height(state))
    assert surface.get_at((round(sx), round(sy)))[:3] == BALL


def test_a_long_options_panel_ends_above_the_hint_and_stays_on_screen(font):
    app_font = pygame.font.Font(None, 22)  # the app's HUD font
    from rogue_ball.app import USER_TEAM, WINDOW
    from rogue_ball.input import DEFAULT_KEYMAP
    from rogue_ball.options import alignment_options, glass_options, on_ball_options, play_options
    from rogue_ball.render.draw import LINE_HEIGHT, Hud, options_top

    state = five_out_vs_man(USER_TEAM)
    options = (on_ball_options(state, DEFAULT_KEYMAP, USER_TEAM)
               + play_options(state, DEFAULT_KEYMAP, USER_TEAM)
               + glass_options(state, DEFAULT_KEYMAP, USER_TEAM)
               + alignment_options(state, DEFAULT_KEYMAP, USER_TEAM))
    hud = Hud(options=options, queued=["pass to 2", "alignment: horns"], hint="SPACE pause")
    height = WINDOW[1]
    top = options_top(height, hud)
    last_line_bottom = top + (len(options) + 1 + len(hud.queued)) * LINE_HEIGHT
    hint_top = height - 10 - app_font.size(hud.hint)[1]  # drawn bottom-left, 10 px up
    assert top > 0
    assert last_line_bottom <= hint_top
