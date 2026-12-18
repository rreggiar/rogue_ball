import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import CallPlay, Drive
from rogue_ball.sim.contact import BLIND_KEEP, separate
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


def test_contact_removes_velocity_into_the_opponent_only():
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_1=Point(41.5, 25.0))
    state = _facing(state, "away-1", Point(40.0, 25.0))
    state = replace(state, players=tuple(
        replace(p, velocity=Point(10.0, 4.0)) if p.id == "home-1" else p for p in state.players))
    v = separate(state).player("home-1").velocity
    assert v.x == pytest.approx(0.0) and v.y == pytest.approx(4.0)


def _blind_bump():
    """home-1 (offense) runs at 10 ft/s into away-1, who faces away from him."""
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_1=Point(41.5, 25.0))
    state = _facing(state, "away-1", Point(60.0, 25.0))
    return replace(state, players=tuple(
        replace(p, velocity=Point(10.0, 4.0)) if p.id == "home-1" else p for p in state.players))


def test_a_man_bumps_past_a_defender_who_cannot_see_him_losing_some_speed():
    v = separate(_blind_bump()).player("home-1").velocity
    assert v.x == pytest.approx(10.0 * BLIND_KEEP) and v.y == pytest.approx(4.0)


def test_a_defender_who_cannot_see_his_man_gives_all_the_ground():
    before = _blind_bump()
    after = separate(before)
    assert after.player("home-1").position == before.player("home-1").position
    man, d = after.player("home-1"), after.player("away-1")
    assert man.position.distance_to(d.position) == pytest.approx(man.body.radius + d.body.radius)


def test_a_screened_defender_walls_a_man_he_cannot_see():
    state = replace(_blind_bump(), players=tuple(
        replace(p, held_until=10_000) if p.id == "away-1" else p for p in _blind_bump().players))
    assert separate(state).player("home-1").velocity.x == pytest.approx(0.0)


def test_teammates_do_not_collide():
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), home_5=Point(40.5, 25.0))
    after = separate(state)
    assert after.player("home-1").position == Point(40.0, 25.0)


def test_no_opponents_overlap_through_a_play():
    state, rng = five_out_vs_man(), random.Random(0)
    commands = [CallPlay(Team.HOME, load_playbook()["spain pick and roll"])]
    for _ in range(140):
        state, commands = step(state, commands, rng).state, []
        for o in state.team(Team.HOME):
            for d in state.team(Team.AWAY):
                assert o.position.distance_to(d.position) >= \
                    o.body.radius + d.body.radius - 1e-6, (state.tick, o.id, d.id)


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


def test_a_handler_goes_by_the_defender_he_just_beat():
    """He and the frozen defender he beat do not collide: no wall, no shove. Any other frozen
    defender is still a wall."""
    state = _place(five_out_vs_man(), home_1=Point(40.0, 25.0), away_1=Point(41.0, 25.0))
    state = replace(state, ball=BallHeld("home-1"), players=tuple(
        replace(p, held_until=10_000) if p.id == "away-1"
        else replace(p, velocity=Point(10.0, 0.0), dueled_by="away-1") if p.id == "home-1"
        else p for p in state.players))
    after = separate(state)
    assert after.player("home-1").position == Point(40.0, 25.0)
    assert after.player("away-1").position == Point(41.0, 25.0)
    assert after.player("home-1").velocity == Point(10.0, 0.0)
    walled = separate(replace(state, players=tuple(
        replace(p, dueled_by=None) if p.id == "home-1" else p for p in state.players)))
    assert walled.player("home-1").velocity.x == pytest.approx(0.0)
