import pygame
import pytest

from rogue_ball.render.clock_hud import (
    DIGIT,
    DIGIT_GAP,
    DIGIT_SEGMENTS,
    DIGIT_TOP,
    GAP,
    GHOST,
    LATE,
    LIT,
    SEGMENT,
    cells,
    clock_cluster,
    clock_text,
    draw_game_clock,
    draw_shot_clock,
    late,
    pulse,
    segment_polygons,
    urgency,
)
from rogue_ball.sim.state import GameClock, Team


def test_whole_seconds_round_up_and_tenths_show_under_five():
    assert clock_text(None) == "--"
    assert clock_text(24.0) == "24"
    assert clock_text(12.05) == "13"
    assert clock_text(5.0) == "5"
    assert clock_text(4.99) == "4.9"
    assert clock_text(0.04) == "0.0"


def test_urgency_builds_only_under_five_seconds():
    assert urgency(None) == 0.0
    assert urgency(10.0) == 0.0
    assert urgency(2.5) == pytest.approx(0.5)
    assert urgency(0.0) == 1.0


def test_the_box_pulses_as_each_second_passes_while_urgent():
    assert pulse(8.0) == 0.0
    assert pulse(None) == 0.0
    assert pulse(3.999) == pytest.approx(1.0, abs=0.01)  # just past 4
    assert pulse(3.5) == 0.0  # half way to 3: settled


@pytest.fixture(scope="module")
def fonts():
    pygame.font.init()
    yield
    pygame.font.quit()


def _panel(surface):
    shot = clock_cluster(surface.get_width())[1]
    return surface.get_at((shot.left + 4, shot.top + 4))[:3]


def test_the_box_flashes_white_right_after_a_reset_and_then_settles(fonts):
    surface = pygame.Surface((400, 120))
    draw_shot_clock(surface, 24.0, 0.0)
    flashing = _panel(surface)
    draw_shot_clock(surface, 20.0, 5.0)
    settled = _panel(surface)
    assert sum(flashing) > sum(settled) + 300


def test_the_digits_fill_two_cells_with_the_point_after_the_whole_seconds():
    assert cells("24") == [("2", False), ("4", False)]
    assert cells("5") == [(" ", False), ("5", False)]
    assert cells("4.9") == [("4", True), ("9", False)]
    assert cells("--") == [("-", False), ("-", False)]


def test_an_eight_lights_every_segment_a_one_two_and_a_dash_the_middle():
    assert set(DIGIT_SEGMENTS["8"]) == set("abcdefg")
    assert DIGIT_SEGMENTS["1"] == "bc" and DIGIT_SEGMENTS["-"] == "g"
    assert all(set(on) <= set("abcdefg") for on in DIGIT_SEGMENTS.values())


def test_the_segments_sit_in_their_digit_box_in_their_places():
    left, top, w, h = 100.0, 20.0, 34.0, 48.0
    bars = segment_polygons(left, top, w, h, 7.0)
    assert set(bars) == set("abcdefg")
    for bar in bars.values():
        assert all(left <= x <= left + w + h * 0.1 and top <= y <= top + h for x, y in bar)

    def mid(name):
        xs, ys = zip(*bars[name], strict=True)
        return sum(xs) / len(xs), sum(ys) / len(ys)

    assert mid("a")[1] < mid("g")[1] < mid("d")[1]
    assert mid("f")[0] < mid("b")[0] and mid("e")[0] < mid("c")[0]
    assert mid("f")[1] < mid("e")[1]


def test_the_game_clock_sits_just_left_of_the_shot_clock_the_pair_centred():
    game, shot = clock_cluster(1280)
    assert shot.left - game.right == GAP and game.top == shot.top
    assert abs((game.left + shot.right) / 2 - 640) <= 1


def test_the_game_clock_is_late_once_it_shows_fifteen_seconds_or_less():
    running = GameClock(4, 0, Team.HOME)
    assert late(running, 15.09)  # shows 15.0
    assert late(running, 3.0)
    assert not late(running, 15.1)
    assert not late(running, 75.0)
    assert not late(GameClock(4, 0, Team.HOME, final=True), 0.0)


def _segment_mid(shot, digit, name):
    left = shot.centerx - (2 * DIGIT[0] + DIGIT_GAP) / 2 + digit * (DIGIT[0] + DIGIT_GAP)
    bar = segment_polygons(left, shot.top + DIGIT_TOP, *DIGIT, SEGMENT)[name]
    xs, ys = zip(*bar, strict=True)
    return round(sum(xs) / len(xs)), round(sum(ys) / len(ys))


def test_lit_segments_glow_red_orange_over_dark_red_ghosts(fonts):
    surface = pygame.Surface((400, 120))
    draw_shot_clock(surface, 17.0, 5.0)  # "17", settled
    shot = clock_cluster(400)[1]
    assert surface.get_at(_segment_mid(shot, 0, "b"))[:3] == LIT
    assert surface.get_at(_segment_mid(shot, 0, "a"))[:3] == GHOST  # unlit on a "1"
    assert surface.get_at(_segment_mid(shot, 1, "a"))[:3] == LIT
    assert surface.get_at(_segment_mid(shot, 1, "g"))[:3] == GHOST


def _reds(surface, rect):
    return [(x, y) for x in range(rect.left, rect.right) for y in range(rect.top, rect.bottom)
            if surface.get_at((x, y))[:3] == LATE]


def test_the_game_clock_turns_red_and_grows_when_late(fonts):
    calm, hurry = pygame.Surface((400, 120)), pygame.Surface((400, 120))
    draw_game_clock(calm, GameClock(4, 0, Team.HOME), 40.0)
    draw_game_clock(hurry, GameClock(4, 0, Team.HOME), 14.0)
    game = clock_cluster(400)[0]
    assert not _reds(calm, game)
    red = _reds(hurry, game)
    calm_ink = [(x, y) for x in range(game.left, game.right)
                for y in range(game.top + 22, game.bottom)
                if sum(calm.get_at((x, y))[:3]) > 600]
    assert max(y for _, y in red) - min(y for _, y in red) > \
        max(y for _, y in calm_ink) - min(y for _, y in calm_ink)
