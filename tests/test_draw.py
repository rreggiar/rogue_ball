import pygame
import pytest

from rogue_ball import court
from rogue_ball.render.draw import RIM, SHADOW, TEAM_COLOURS, draw_frame
from rogue_ball.render.elevation import RIM_HEIGHT
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.setup import five_out_vs_man


@pytest.fixture(scope="module")
def font():
    pygame.font.init()
    yield pygame.font.Font(None, 18)
    pygame.font.quit()


def test_players_drawn_in_team_colour(font):
    surface = pygame.Surface((1280, 720))
    proj = IsoProjection.fit(1280, 720)
    state = five_out_vs_man()
    draw_frame(surface, proj, font, state, state, alpha=0.0, paused=False)
    for pid in ["home-2", "home-4", "away-3"]:
        p = state.player(pid)
        sx, sy = proj.to_screen(p.position)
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
