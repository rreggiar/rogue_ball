import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import CallPlay, Drive
from rogue_ball.sim.contact import BLIND_MASS, STRENGTH_K, separate
from rogue_ball.sim.driving import INSIDE_LINES
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import ARCHETYPES, five_out_vs_man
from rogue_ball.sim.state import BallHeld, Team
from rogue_ball.sim.step import step


def _place(state, **where):
    """Put players (by id with - as _) at points, standing still."""
    moved = {pid.replace("_", "-"): pos for pid, pos in where.items()}
    return replace(state, players=tuple(
        replace(p, position=moved[p.id], target=moved[p.id], velocity=Point(0.0, 0.0))
        if p.id in moved else p for p in state.players))


def _facing(state, pid, at):
    """Turn player `pid` to face the point `at` (a defender who sees his man)."""
    return replace(state, players=tuple(
        replace(p, heading=p.position.angle_to(at)) if p.id == pid else p for p in state.players))


def test_overlapping_opponents_are_pushed_apart_the_lighter_more():
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_5=Point(41.0, 25.0))
    state = _facing(state, "away-5", Point(40.0, 25.0))
    light, heavy = state.player("home-1"), state.player("away-5")
    after = separate(state)
    a, b = after.player("home-1").position, after.player("away-5").position
    assert a.distance_to(b) == pytest.approx(light.body.radius + heavy.body.radius)
    light_moved = a.distance_to(light.position)
    heavy_moved = b.distance_to(heavy.position)
    assert light_moved / heavy_moved == pytest.approx(heavy.body.weight_lb / light.body.weight_lb)


def test_a_man_with_his_back_to_a_line_is_not_pushed_over_it():
    state = _place(five_out_vs_man(), home_1=Point(40.0, 1.0), away_5=Point(40.0, 2.0))
    state = _facing(state, "away-5", Point(40.0, 1.0))
    after = separate(state)
    assert after.player("home-1").position == Point(40.0, 1.0)  # he gives none
    assert not court.out_of_bounds(after.player("home-1").position)
    a, b = after.player("home-1"), after.player("away-5")
    assert a.position.distance_to(b.position) == pytest.approx(a.body.radius + b.body.radius)


def test_sliding_off_a_man_does_not_run_him_over_a_line():
    # running down the sideline 1.5 ft in, into a defender ahead and to the inside: the
    # slide off him would send him at the sideline faster than he can stop
    state = _place(five_out_vs_man(), home_1=Point(40.0, court.WIDTH - 1.5),
                   away_5=Point(41.2, court.WIDTH - 2.4))
    state = _facing(state, "away-5", Point(40.0, court.WIDTH - 1.5))
    state = replace(state, players=tuple(
        replace(p, velocity=Point(14.0, 0.0)) if p.id == "home-1" else p for p in state.players))
    one = separate(state).player("home-1")
    can_stop = (2 * one.acceleration * (1.5 - INSIDE_LINES)) ** 0.5
    assert one.velocity.y <= can_stop + 1e-9


def _momentum(players):
    return Point(sum(p.body.weight_lb * p.velocity.x for p in players),
                 sum(p.body.weight_lb * p.velocity.y for p in players))


def test_a_head_on_contact_conserves_momentum_and_leaves_them_moving_together():
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_5=Point(41.5, 25.0))
    state = _facing(state, "away-5", Point(40.0, 25.0))
    state = replace(state, players=tuple(
        replace(p, velocity=Point(10.0, 4.0)) if p.id == "home-1"
        else replace(p, velocity=Point(-6.0, 0.0)) if p.id == "away-5" else p
        for p in state.players))
    before = (state.player("home-1"), state.player("away-5"))
    after = separate(state)
    a, b = after.player("home-1"), after.player("away-5")
    assert _momentum((a, b)).x == pytest.approx(_momentum(before).x)
    assert _momentum((a, b)).y == pytest.approx(_momentum(before).y)
    assert a.velocity.x == pytest.approx(b.velocity.x)  # inelastic along the line
    assert a.velocity.y == pytest.approx(4.0) and b.velocity.y == pytest.approx(0.0)  # slide kept


def test_a_heavy_runner_pushes_a_light_still_man_and_slows_neither_stopping():
    state = five_out_vs_man()
    heavy, light = state.player("home-5"), state.player("away-1")
    assert heavy.body.weight_lb > light.body.weight_lb
    state = _place(state, home_5=Point(40.0, 25.0), away_1=Point(41.8, 25.0))
    state = _facing(state, "away-1", Point(40.0, 25.0))
    state = replace(state, players=tuple(
        replace(p, velocity=Point(12.0, 0.0)) if p.id == "home-5" else p for p in state.players))
    after = separate(state)
    runner, pushed = after.player("home-5"), after.player("away-1")
    share = heavy.body.weight_lb / (heavy.body.weight_lb + light.body.weight_lb)
    assert runner.velocity.x == pytest.approx(12.0 * share) and runner.velocity.x > 6.0
    assert pushed.velocity.x == pytest.approx(runner.velocity.x)  # carried along
    assert pushed.position.x - 41.8 > 40.0 - runner.position.x  # the lighter gives more


def _blind_bump():
    """home-1 (offense) runs at 10 ft/s into away-1, who faces away from him."""
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_1=Point(41.5, 25.0))
    state = _facing(state, "away-1", Point(60.0, 25.0))
    return replace(state, players=tuple(
        replace(p, velocity=Point(10.0, 4.0)) if p.id == "home-1" else p for p in state.players))


def _blind_share(before):
    """The man's share of the momentum along the line: the blind defender meets him with
    BLIND_MASS of his weight."""
    m, d = before.player("home-1").body.weight_lb, before.player("away-1").body.weight_lb
    return m / (m + BLIND_MASS * d)


def test_a_man_bumps_past_a_defender_who_cannot_see_him_losing_some_speed():
    before = _blind_bump()
    v = separate(before).player("home-1").velocity
    assert v.x == pytest.approx(10.0 * _blind_share(before)) and v.y == pytest.approx(4.0)


def test_a_defender_who_cannot_see_his_man_gives_most_of_the_ground():
    before = _blind_bump()
    after = separate(before)
    man, d = after.player("home-1"), after.player("away-1")
    assert man.position.distance_to(d.position) == pytest.approx(man.body.radius + d.body.radius)
    gave = d.position.distance_to(before.player("away-1").position)
    overlap = man.body.radius + d.body.radius - 1.5
    assert gave == pytest.approx(overlap * _blind_share(before))


def test_a_defender_still_reacting_is_off_balance_and_gives_as_a_blind_one():
    """Spec change (2026-12-30, stage 4 on-ball as bodies): a held man was planted, a
    wall. Nobody is held on a screen any more (a set screener is a braced body), and a man
    held reacting to a beat or a fake has no base under him: he gives as a blind one."""
    before = replace(_blind_bump(), players=tuple(
        replace(p, held_until=10_000) if p.id == "away-1" else p for p in _blind_bump().players))
    after = separate(before)
    gave = after.player("away-1").position.distance_to(before.player("away-1").position)
    overlap = before.player("home-1").body.radius + before.player("away-1").body.radius - 1.5
    assert gave == pytest.approx(overlap * _blind_share(before))


def _into_set_screen(screening):
    """away-1 runs at 12 ft/s into home-5, set on a screen, with this screening."""
    state = _place(five_out_vs_man(), away_1=Point(40.0, 25.0), home_5=Point(41.8, 25.0))
    return replace(state, players=tuple(
        replace(p, velocity=Point(12.0, 0.0)) if p.id == "away-1"
        else replace(p, screen_set=True, screen_for="home-1",
                     profile=replace(p.profile, screening=screening)) if p.id == "home-5"
        else p for p in state.players))


def test_a_set_screener_meets_a_runner_braced_and_the_better_screener_gives_less():
    """A set screener is braced: a man who runs into him loses most of his speed, and a
    skilled screener (STANCE, by his screening) stops him more and gives less ground."""
    poor, good = separate(_into_set_screen(0.2)), separate(_into_set_screen(0.9))
    assert good.player("away-1").velocity.x < poor.player("away-1").velocity.x < 12.0 / 2
    assert good.player("home-5").position.x < poor.player("home-5").position.x


def test_teammates_collide():
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), home_5=Point(40.5, 25.0))
    after = separate(state)
    a, b = after.player("home-1"), after.player("home-5")
    assert a.position.distance_to(b.position) == pytest.approx(a.body.radius + b.body.radius)


def test_no_one_overlaps_through_a_play():
    """Opponents or teammates: Spain stacks three offensive bodies near the ball."""
    state, rng = five_out_vs_man(), random.Random(0)
    commands = [CallPlay(Team.HOME, load_playbook()["spain pick and roll"])]
    for _ in range(140):
        state, commands = step(state, commands, rng).state, []
        for i, a in enumerate(state.players):
            for b in state.players[i + 1:]:
                assert a.position.distance_to(b.position) >= \
                    a.body.radius + b.body.radius - 1e-6, (state.tick, a.id, b.id)


def test_driver_goes_around_a_planted_defender_not_through_him():
    rim = five_out_vs_man().basket
    state = _place(five_out_vs_man(), home_1=Point(rim.x + 20, rim.y),
                   away_1=Point(rim.x + 15, rim.y))
    state = replace(state, players=tuple(replace(p, held_until=10_000) if p.id == "away-1" else p
                                         for p in state.players))
    rng, commands, closest = random.Random(0), [Drive("home-1")], []
    for _ in range(60):
        state, commands = step(state, commands, rng).state, []
        driver, wall = state.player("home-1"), state.player("away-1")
        closest.append(driver.position.distance_to(wall.position))
    assert driver.position.distance_to(rim) < wall.position.distance_to(rim)  # got by him
    assert min(closest) >= driver.body.radius + wall.body.radius - 1e-6  # never through him
    assert ARCHETYPES[1].body.weight_lb == wall.body.weight_lb  # an even matchup


def test_a_player_squeezed_against_a_planted_one_ends_up_overlapping_nobody():
    """home-1 sits between a planted away-1 and away-2; pushing him off one must not leave
    him inside the other."""
    state = _place(five_out_vs_man(), away_1=Point(20.0, 25.0), home_1=Point(21.5, 25.0),
                   away_2=Point(23.0, 25.0))
    state = replace(state, players=tuple(replace(p, held_until=10_000) if p.id == "away-1"
                                         else p for p in state.players))
    state = separate(state)
    for o in state.team(Team.HOME):
        for d in state.team(Team.AWAY):
            assert o.position.distance_to(d.position) >= o.body.radius + d.body.radius - 1e-6


def test_a_handler_bumps_by_the_defender_he_just_beat():
    """Spec change (2026-12-30, stage 4 on-ball as bodies): they did not collide (a rule).
    Now the beaten defender, still reacting, has no base: the handler bumps him aside and
    keeps most of his speed, as off a blind man, and gives far less ground than he takes."""
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_1=Point(41.0, 25.0))
    state = replace(state, ball=BallHeld("home-1"), players=tuple(
        replace(p, held_until=10_000) if p.id == "away-1"
        else replace(p, velocity=Point(10.0, 0.0), dueled_by="away-1") if p.id == "home-1"
        else p for p in state.players))
    after = separate(state)
    h0, d0 = state.player("home-1"), state.player("away-1")
    share = h0.body.weight_lb / (h0.body.weight_lb + BLIND_MASS * d0.body.weight_lb)
    assert after.player("home-1").velocity.x == pytest.approx(10.0 * share)
    assert after.player("away-1").position.distance_to(d0.position) \
        > after.player("home-1").position.distance_to(h0.position)


def test_a_handler_comes_off_his_ball_screener_without_going_through_him():
    """Teammates collide, so the screener is a body to the handler too: driving off the high
    screen as the user would, he gets by him (beyond him, along the line from where he stood
    when it was set) and never overlaps him."""
    from rogue_ball.bench import ScreenUser

    state, rng = five_out_vs_man(), random.Random(0)
    commands = [CallPlay(Team.HOME, load_playbook()["high pick and roll"])]
    user, start, beyond, closest = ScreenUser(), None, [], []
    for _ in range(120):
        result = step(state, commands, rng)
        state, commands = result.state, user(result.state, result.events)
        handler, screener = state.player("home-1"), state.player("home-5")
        if start is None and any(e.kind == "ScreenSet" for e in result.events):
            start, set_at = handler.position, screener.position
        if start is not None:
            gap = start.distance_to(set_at)
            beyond.append(((handler.position.x - start.x) * (set_at.x - start.x)
                           + (handler.position.y - start.y) * (set_at.y - start.y)) / gap - gap)
        closest.append(handler.position.distance_to(screener.position)
                       - handler.body.radius - screener.body.radius)
    assert max(beyond) > 2.0
    assert min(closest) >= -1e-6


def _strong(state, pid, strength):
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, strength=strength), body=ARCHETYPES[2].body)
        if p.id == pid else p for p in state.players))


def test_the_stronger_of_two_like_bodies_gives_less_of_the_overlap():
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_1=Point(41.0, 25.0))
    state = _facing(state, "away-1", Point(40.0, 25.0))
    state = _strong(_strong(state, "home-1", 0.8), "away-1", 0.2)
    after = separate(state)
    strong = after.player("home-1").position.distance_to(state.player("home-1").position)
    weak = after.player("away-1").position.distance_to(state.player("away-1").position)
    assert strong < weak
    assert weak / strong == pytest.approx(math.exp(STRENGTH_K * 0.6))


@pytest.mark.parametrize("still", [0.2, 0.8])
def test_a_driver_into_a_stronger_man_keeps_less_of_his_run(still):
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_1=Point(41.0, 25.0))
    state = _facing(_strong(_strong(state, "home-1", 0.5), "away-1", still), "away-1",
                    Point(40.0, 25.0))
    state = replace(state, players=tuple(
        replace(p, velocity=Point(10.0, 0.0)) if p.id == "home-1" else p
        for p in state.players))
    after = separate(state)
    kept = after.player("home-1").velocity.x
    mass = {0.2: math.exp(-0.3 * STRENGTH_K), 0.8: math.exp(0.3 * STRENGTH_K)}[still]
    assert kept == pytest.approx(10.0 / (1.0 + mass))  # momentum shared by braced mass
