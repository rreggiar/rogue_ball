import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import Drive, PullBack, Steer
from rogue_ball.sim.driving import DRIVE_STOP, INSIDE_LINES, PULL_BACK, faced_up, steer_target
from rogue_ball.sim.events import ThreeSeconds
from rogue_ball.sim.possession import in_frontcourt
from rogue_ball.sim.setup import ARCHETYPES, five_out_vs_man
from rogue_ball.sim.shooting import OPEN_AT, shot_odds
from rogue_ball.sim.state import BallHeld, Help, Team
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.sim.three_seconds import in_lane


def drive(seconds: float = 3.0, driver: str = "home-1", on_ball_d: float | None = None,
          help_: Help = Help.NORMAL):
    state = five_out_vs_man()
    state = replace(state, calls=state.calls.set_help(Team.AWAY, help_))
    if on_ball_d is not None:  # his man's
        state = replace(state, players=tuple(
            replace(p, profile=replace(p.profile, on_ball_d=on_ball_d)) if p.id == "away-1" else p
            for p in state.players))
    rng = random.Random(0)
    result = step(state, [Drive(driver)], rng)
    events = list(result.events)
    state = result.state
    for _ in range(int(seconds * TICK_HZ)):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
    return state, events


def test_driver_who_beats_his_man_reaches_the_rim_zone():
    """Spec change (iso refine, 2026-12-18): out of a face-up he now beats the weak man on
    his first step, 20 feet out, and normal help has time to meet him; kept home, it does
    not, and he gets there. Spec change (2026-12-31, feature/beat-hip-past): the first step
    here is straight at a square man, which holds him; the weak man's slow read loses the
    race 2 s in, 17 ft out, so he gets there at 3.2 s, not 2.75."""
    state, events = drive(seconds=3.5, on_ball_d=0.0, help_=Help.STAY_HOME)  # a weak man
    assert events[0].kind == "DriveStarted"
    driver = state.player("home-1")
    assert driver.position.distance_to(state.basket) <= DRIVE_STOP + 0.2
    assert shot_odds(state, "home-1").zone == "rim"


def test_a_driver_contained_all_the_way_runs_out_of_lane_time_short_of_the_rim():
    """Spec change (2026-12-17, three seconds): against an average defender who contains
    him all the way (he gives ground at the contain pace, sim/onball.py) the driver used to
    get there, only later; now his three seconds in the lane run out first: he has to
    move it."""
    state, events = drive(seconds=8.0)
    (called,) = [e for e in events if isinstance(e, ThreeSeconds)]
    assert called.player == "home-1" and state.offense is Team.AWAY


def test_on_ball_defender_follows_the_drive():
    state, _ = drive()
    odds = shot_odds(state, "home-1")
    assert odds.contest < OPEN_AT


def _drive_at(slot: int, seed: int, help_: Help = Help.STAY_HOME) -> float | None:
    """Contest on home-1's drive, when he reaches the rim zone, with his on-ball defender
    built like slot `slot`; None if he never gets there (stripped)."""
    kind = ARCHETYPES[slot]
    state = five_out_vs_man()
    state = replace(state, calls=state.calls.set_help(Team.AWAY, help_))
    state = replace(state, players=tuple(
        replace(p, body=kind.body, max_speed=kind.max_speed, acceleration=kind.acceleration,
                turn_rate=kind.turn_rate) if p.id == "away-1" else p for p in state.players))
    rng = random.Random(seed)
    state = step(state, [Drive("home-1")], rng).state
    for _ in range(int(4.0 * TICK_HZ)):
        state = step(state, [], rng).state
        driver = state.player("home-1")
        if not isinstance(state.ball, BallHeld) or state.ball.holder != driver.id:
            return None
        if driver.position.distance_to(state.basket) <= DRIVE_STOP + 0.2:
            return shot_odds(state, "home-1").contest
    return None


def test_a_quick_guard_beats_a_slow_big_off_the_dribble():
    """The race, not a rule: the guard gets his hip past a slow big and arrives open far
    more often than against a guard his size (help kept home, so the duel alone).
    Spec change (2026-12-31, feature/beat-hip-past): the beat is the hip race, not a roll,
    and a straight drive at a square man his size is held, so that drive never arrives to
    average its contest (0 of 20 open vs 14 of 20 on the big); counts open arrivals."""
    assert _open_arrivals(5) >= _open_arrivals(1) + 10


def _open_arrivals(slot: int, seeds: int = 20, help_: Help = Help.STAY_HOME) -> int:
    return sum(1 for k in range(seeds)
               if (c := _drive_at(slot, k, help_)) is not None and c >= OPEN_AT)


def test_help_covers_the_slow_bigs_beaten_drive():
    """Under normal help the low men sink on the drive and meet it: far fewer of the slow
    big's beaten drives get to the rim open than with help kept home (5 vs 16, seeds 0-19;
    8 vs 16 before 2026-12-17, when a frozen beaten defender still walled the driver).
    Spec (2026-12-16): counts open arrivals, not the mean effective distance, which the
    unset stretch rescales beyond OPEN_AT where it no longer matters."""
    assert _open_arrivals(5, help_=Help.NORMAL) <= _open_arrivals(5) - 5


def test_only_the_ball_handler_can_drive():
    _, (event,) = drive(seconds=0, driver="home-2")
    assert event.kind == "CommandRejected"
    assert "does not hold" in event.reason


def _pull_back(state, player="home-1", seconds=0.0):
    rng = random.Random(0)
    result = step(state, [PullBack(player)], rng)
    state = result.state
    for _ in range(int(seconds * TICK_HZ)):
        state = step(state, [], rng).state
    return state, result.events


def test_pulling_back_heads_straight_away_from_the_rim():
    start = five_out_vs_man()
    state, (event,) = _pull_back(start)
    assert event.kind == "PullBackStarted"
    before, target = start.player("home-1").position, state.player("home-1").target
    rim = start.basket
    assert target.distance_to(rim) == pytest.approx(before.distance_to(rim) + PULL_BACK)
    assert rim.angle_to(target) == pytest.approx(rim.angle_to(before))


def test_pulling_back_opens_a_gap_while_the_defender_reacts():
    state, rng = five_out_vs_man(), random.Random(0)
    gap = lambda s: s.player("home-1").position.distance_to(s.player("away-1").position)
    start = gap(state)
    state = step(state, [PullBack("home-1")], rng).state
    widest = 0.0
    for _ in range(TICK_HZ):
        state = step(state, [], rng).state
        widest = max(widest, gap(state))
    assert widest > start + 0.5


def test_a_stalled_driver_pulls_back_out_of_the_lane_in_time():
    state, _ = drive(seconds=4.0)  # contained, into the lane
    assert in_lane(state, state.player("home-1").position)
    state, _ = _pull_back(state, seconds=1.5)
    assert state.offense is Team.HOME  # no call
    assert not in_lane(state, state.player("home-1").position)


def test_pulling_back_stays_in_the_frontcourt_and_in_bounds():
    start = five_out_vs_man()
    rim = start.basket
    near_line = Point(rim.x + 0.5 * (court.HALF_LENGTH - rim.x) * 2 - 2.0, court.WIDTH - 1.0)
    start = replace(start, players=tuple(replace(p, position=near_line, target=near_line)
                                         if p.id == "home-1" else p for p in start.players))
    state, _ = _pull_back(start)
    target = state.player("home-1").target
    assert in_frontcourt(replace(state, players=tuple(
        replace(p, position=target) if p.id == "home-1" else p for p in state.players)),
        state.player("home-1"))
    assert 0.0 <= target.y <= court.WIDTH


def test_only_the_ball_handler_can_pull_back():
    _, (event,) = _pull_back(five_out_vs_man(), player="home-2")
    assert event.kind == "CommandRejected"


def steer(dx: float, dy: float, seconds: float = 1.0, state=None):
    state = state or five_out_vs_man()
    rng = random.Random(0)
    events = []
    for _ in range(int(seconds * TICK_HZ)):
        result = step(state, [Steer("home-1", dx, dy)], rng)
        state = result.state
        events.extend(result.events)
    return state, events


def test_a_steered_handler_runs_where_he_is_pointed_and_stops_when_let_go():
    start = five_out_vs_man().player("home-1").position
    state, events = steer(0.0, 1.0)
    moved = state.player("home-1").position
    assert moved.y - start.y > 5.0 and abs(moved.x - start.x) < 1.0
    assert sum(e.kind == "Steered" for e in events) == 1  # held, not re-sent as news
    # Spec change, 2026-12-23: a stop pulls him up on his run (Player.pull_up) rather than
    # aiming back at the spot he was on, so he brakes a tick longer: at rest by 1.05 s.
    state, _ = steer(0.0, 0.0, seconds=1.1, state=state)
    assert state.player("home-1").velocity.distance_to(Point(0.0, 0.0)) < 0.5


def test_steered_at_the_rim_he_is_driving():
    state = five_out_vs_man()
    handler, rim = state.player("home-1").position, state.basket
    state, _ = steer(rim.x - handler.x, rim.y - handler.y, seconds=0.1)
    assert state.player("home-1").target.distance_to(rim) <= DRIVE_STOP + 0.5


def test_steer_target_stops_inside_the_lines():
    target = steer_target(Point(40.0, 25.0), 0.0, -1.0, court.RIGHT_RIM)
    assert target == Point(40.0, INSIDE_LINES)


@pytest.mark.parametrize("rim", [court.LEFT_RIM, court.RIGHT_RIM])
def test_steered_along_the_baseline_under_the_rim_he_stops_in_front_of_the_board(rim):
    """Pointed at the baseline beside the rim, he stops a foot in front of the backboard's
    plane, not behind it where he could not shoot; out wide he still runs to the lines."""
    toward = -1.0 if rim is court.LEFT_RIM else 1.0
    start = Point(rim.x - toward * 1.0, rim.y + 3.0)
    under = steer_target(start, toward, 0.0, rim)
    assert court.from_baseline(under, rim) == pytest.approx(
        court.BACKBOARD_FROM_BASELINE + 2 * court.FOOT)
    wide = steer_target(Point(start.x, rim.y + 18.0), toward, 0.0, rim)
    assert court.from_baseline(wide, rim) == pytest.approx(INSIDE_LINES)


def test_only_the_handler_is_steered():
    result = step(five_out_vs_man(), [Steer("home-2", 1.0, 0.0)], random.Random(0))
    assert result.events[0].kind == "CommandRejected"


@pytest.mark.parametrize("y", [10.0, 18.0, 22.0, 28.0, 32.0, 40.0])
def test_a_drive_from_along_the_baseline_stops_in_front_of_the_board(y):
    from rogue_ball.sim.driving import drive_target

    for rim in (court.LEFT_RIM, court.RIGHT_RIM):
        start = Point(1.5 if rim is court.LEFT_RIM else court.LENGTH - 1.5, y)
        stop = drive_target(start, rim)
        assert court.from_baseline(stop, rim) >= court.BACKBOARD_FROM_BASELINE + court.FOOT - 1e-9
        assert stop.distance_to(rim) == pytest.approx(DRIVE_STOP)
        assert (stop.y - rim.y) * (start.y - rim.y) > 0  # still on his side of the rim


def test_a_drive_from_in_front_stops_on_his_line_to_the_rim():
    from rogue_ball.sim.driving import drive_target, short_of

    start = Point(court.LEFT_RIM.x + 15.0, 12.0)
    assert drive_target(start, court.LEFT_RIM) == short_of(start, court.LEFT_RIM, DRIVE_STOP)


def _sagged(state, feet: float):
    """away-1 backed off home-1 toward the rim by `feet` more."""
    holder, man = state.player("home-1"), state.player("away-1")
    a = holder.position.angle_to(state.basket)
    at = Point(holder.position.x + feet * math.cos(a), holder.position.y + feet * math.sin(a))
    return replace(state, players=tuple(replace(p, position=at, target=at) if p.id == man.id
                                        else p for p in state.players))


def test_a_drive_out_of_a_face_up_starts_with_a_move():
    """Spec (iso refine, 2026-12-18): sized up, his first step is a move on his man (onball
    `point`); a man sagged off out of reach gives him no one to wrong-foot."""
    state = five_out_vs_man()
    assert faced_up(state, state.player("home-1"))
    after = step(state, [Drive("home-1")], random.Random(0)).state
    assert after.player("home-1").moved_at is not None
    off = _sagged(state, 6.0)
    assert not faced_up(off, off.player("home-1"))
    assert step(off, [Drive("home-1")], random.Random(0)).state.player("home-1").moved_at is None
