import random
from dataclasses import replace

import pygame
import pytest

from rogue_ball import court
from rogue_ball.render.clock_hud import clock_cluster
from rogue_ball.render.draw import (
    AND_ONE_INK,
    BALL,
    LINE,
    RIM,
    SHADOW,
    TEAM_COLOURS,
    _skin,
    draw_frame,
)
from rogue_ball.render.effects import Effects
from rogue_ball.render.elevation import RIM_HEIGHT, ball_height
from rogue_ball.render.figure import HEAD_CENTRE, HIP, SHOULDER
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.inbound import dead_ball
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import resolve_shot
from rogue_ball.sim.state import BallShot, ball_position
from rogue_ball.sim.step import TICK_HZ


@pytest.fixture(scope="module")
def font():
    pygame.font.init()
    yield pygame.font.Font(None, 18)
    pygame.font.quit()


def test_players_wear_team_colour_with_the_head_at_body_height(font):
    surface = pygame.Surface((1280, 720))
    proj = IsoProjection.fit(1280, 720)
    state = five_out_vs_man()
    draw_frame(surface, proj, font, state, state, alpha=0.0, paused=False)
    for pid in ["home-2", "home-4"]:  # offense off the ball stands tall
        p = state.player(pid)
        height = p.body.height_in / 12.0
        sx, sy = proj.to_screen(p.position, (HIP + SHOULDER) / 2 * height)
        jersey = _colours_near(surface, sx, sy)
        assert TEAM_COLOURS[p.team] in jersey
        assert LINE in jersey  # his number on it
        sx, sy = proj.to_screen(p.position, HEAD_CENTRE * height)
        assert surface.get_at((round(sx), round(sy)))[:3] == _skin(pid)


def test_a_defender_guarding_the_ball_sits_down_in_a_stance(font):
    surface = pygame.Surface((1280, 720))
    proj = IsoProjection.fit(1280, 720)
    state = five_out_vs_man()
    draw_frame(surface, proj, font, state, state, alpha=0.0, paused=False)
    p = state.player("away-1")
    standing = proj.to_screen(p.position, HEAD_CENTRE * p.body.height_in / 12.0)
    x0, y0 = round(standing[0]), round(standing[1])
    head = min(y for x in range(x0 - 12, x0 + 13) for y in range(y0 - 15, y0 + 40)
               if surface.get_at((x, y))[:3] == _skin(p.id))  # his topmost skin: the head
    assert head > y0 + 2  # drawn lower than standing height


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
    from rogue_ball.options import calls_options, on_ball_options, play_options
    from rogue_ball.render.draw import LINE_HEIGHT, Hud, options_top

    state = five_out_vs_man(USER_TEAM)
    options = (on_ball_options(state, DEFAULT_KEYMAP, USER_TEAM)
               + play_options(state, DEFAULT_KEYMAP, USER_TEAM)
               + calls_options(state, DEFAULT_KEYMAP, USER_TEAM))
    hud = Hud(options=options, queued=["pass to 2", "alignment: horns"], hint="SPACE pause")
    height = WINDOW[1]
    top = options_top(height, hud)
    last_line_bottom = top + (len(options) + 1 + len(hud.queued)) * LINE_HEIGHT
    hint_top = height - 10 - app_font.size(hud.hint)[1]  # drawn bottom-left, 10 px up
    assert top > 0
    assert last_line_bottom <= hint_top


def _colours_near(surface, x, y, reach=6):
    return {surface.get_at((round(x) + dx, round(y) + dy))[:3]
            for dx in range(-reach, reach + 1) for dy in range(-reach, reach + 1)}


def test_a_make_lights_the_rim_and_a_miss_knocks_it_aside(font):
    from rogue_ball.render.draw import GLOW, _draw_hoop

    proj = IsoProjection.centred_on(court.LEFT_RIM, 12.0, 1280, 720)
    front = court.Point(court.LEFT_RIM.x + 0.75, court.LEFT_RIM.y)
    lit = pygame.Surface((1280, 720))
    _draw_hoop(lit, proj, court.LEFT_RIM, glow=1.0)
    assert GLOW in _colours_near(lit, *proj.to_screen(front, RIM_HEIGHT))
    rest, shaken = pygame.Surface((1280, 720)), pygame.Surface((1280, 720))
    _draw_hoop(rest, proj, court.LEFT_RIM)
    _draw_hoop(shaken, proj, court.LEFT_RIM, shake=0.35)
    side = court.Point(court.LEFT_RIM.x, court.LEFT_RIM.y + 0.75)
    sx, sy = proj.to_screen(side, RIM_HEIGHT)
    assert RIM in _colours_near(rest, sx, sy, 1)
    assert RIM not in _colours_near(shaken, sx, sy, 1)


def test_the_box_score_sits_in_the_bottom_right_clear_of_the_feed(font):
    from rogue_ball.app import FEED_LINES, WINDOW
    from rogue_ball.box_score import BoxScore, box_table
    from rogue_ball.render.box_score import MARGIN, draw_box_score
    from rogue_ball.render.draw import FEED_TOP, LINE_HEIGHT, Hud
    from rogue_ball.sim.events import Rebound

    state = five_out_vs_man()
    teams = box_table(BoxScore().record(Rebound(1, "home-5", False)), state)
    rect = draw_box_score(pygame.Surface(WINDOW), teams)
    assert rect.bottomright == (WINDOW[0] - MARGIN[0], WINDOW[1] - MARGIN[1])
    assert rect.top > FEED_TOP + FEED_LINES * LINE_HEIGHT
    assert rect.width < WINDOW[0] / 4
    proj = IsoProjection.fit(*WINDOW)
    plain, boxed = pygame.Surface(WINDOW), pygame.Surface(WINDOW)
    draw_frame(plain, proj, font, state, state, alpha=0.0, paused=False)
    draw_frame(boxed, proj, font, state, state, alpha=0.0, paused=False, hud=Hud(box_score=teams))
    inside = (rect.left + 3, rect.top + 3)  # the panel's padding: background only
    assert boxed.get_at(inside) != plain.get_at(inside)


def _at_the_line(rim):
    """home-1 at the line of `rim`, facing it, with the ball at the line."""
    from rogue_ball.sim.fouls import line
    from rogue_ball.sim.state import BallAtLine

    state = replace(five_out_vs_man(), basket=rim, tick=100)
    spot = line(rim)
    players = tuple(replace(p, position=spot, target=spot, heading=spot.angle_to(rim))
                    if p.id == "home-1" else p for p in state.players)
    return replace(state, players=players, ball=BallAtLine("home-1", 2, 100))


@pytest.mark.parametrize("rim", [court.LEFT_RIM, court.RIGHT_RIM])
def test_a_free_throw_goes_up_over_his_head_toward_the_rim_then_drops_through(font, rim):
    from rogue_ball.render.effects import Effects
    from rogue_ball.render.elevation import free_throw_release
    from rogue_ball.render.figure import OVERHEAD
    from rogue_ball.sim.state import BallAtLine, BallFreeThrow, Score

    surface = pygame.Surface((1280, 720))
    proj = IsoProjection.fit(1280, 720)
    at_line = _at_the_line(rim)
    shooter = at_line.player("home-1")
    ft = BallFreeThrow("home-1", shooter.position, rim, 101, 119, 2)
    up = replace(at_line, ball=ft, tick=107)
    fx = Effects()
    fx.observe(up, up, 0.0)
    fx.now = free_throw_release(ft) - 0.1  # the set shot at its top
    draw_frame(surface, proj, font, up, up, 0.0, False, effects=fx)
    h = shooter.body.height_in / 12.0
    toward_rim = court.Point(shooter.position.x + (rim.x - shooter.position.x) * 0.04, rim.y)
    assert BALL in _colours_near(surface, *proj.to_screen(toward_rim, OVERHEAD * h + 0.6))

    arriving = replace(up, tick=118)
    made = replace(at_line, tick=119, score=Score(1, 0), ball=BallAtLine("home-1", 1, 159))
    fx.observe(arriving, made, 0.0)
    fx.observe(arriving, made, 0.9)
    fx.now = 121.0  # two ticks after it got there
    draw_frame(surface, proj, font, arriving, made, 0.9, False, effects=fx)
    assert BALL in _colours_near(surface, *proj.to_screen(rim, RIM_HEIGHT - 0.3))
    chest = proj.to_screen(shooter.position, 0.7 * h)
    assert BALL not in _colours_near(surface, *chest, 4)  # not back in his hands yet


def test_the_feed_hangs_from_the_top_right_corner_at_any_window_width():
    from rogue_ball.render.draw import FEED_MARGIN, PANEL_PAD, feed_left

    for width in (1280, 1512, 1728):
        assert feed_left(width, 300) + 300 + PANEL_PAD == width - FEED_MARGIN


def _gold_under_the_clocks(surface):
    _, shot = clock_cluster(surface.get_width())
    return [(x, y) for x in range(400, 880, 2) for y in range(shot.bottom, shot.bottom + 120, 2)
            if surface.get_at((x, y))[:3] == AND_ONE_INK]


def test_an_and_one_stamps_its_callout_under_the_clocks_and_a_clean_make_does_not(font):
    proj = IsoProjection.fit(1280, 720)
    s = five_out_vs_man()
    drawn = {}
    for fouled_by in ("away-1", None):
        arriving = replace(s, ball=BallShot("home-1", s.player("home-1").position, s.basket,
                                            s.tick, s.tick, True, 2, fouled_by))
        after, events = resolve_shot(arriving, random.Random(0), TICK_HZ)
        fx = Effects()
        fx.observe(arriving, arriving, 0.0)
        fx.hear(events, after)
        later = replace(after, tick=after.tick + 10)  # the stamp has landed
        fx.observe(after, later, 0.0)
        surface = pygame.Surface((1280, 720))
        draw_frame(surface, proj, font, after, later, alpha=0.0, paused=False, effects=fx)
        drawn[fouled_by] = _gold_under_the_clocks(surface)
    assert drawn["away-1"] and not drawn[None]
