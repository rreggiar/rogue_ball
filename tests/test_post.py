import math
import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.commands import Drive, Pass, PostMove, PostUp, SetDeny, Shoot
from rogue_ball.sim.events import (
    CommandRejected,
    DropStepped,
    PickedUp,
    PostedUp,
    Sealed,
)
from rogue_ball.sim.post import (
    POST_HOLD,
    POST_RANGE,
    back_down_pace,
    drop_beat,
    post_spot,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import shot_odds
from rogue_ball.sim.state import BallHeld, Body, Team
from rogue_ball.sim.step import step
from rogue_ball.sim.three_seconds import in_lane

RIM = Point(5.25, 25.0)  # home attacks the rim at x = 5.25


def _place(state, **spots):
    return replace(state, players=tuple(replace(p, position=spots[p.id.replace("-", "_")],
                                                target=spots[p.id.replace("-", "_")])
                                        if p.id.replace("-", "_") in spots else p
                                        for p in state.players))


def _set(state, pid, **changes):
    return replace(state, players=tuple(replace(p, **changes) if p.id == pid else p
                                        for p in state.players))


def rated(state, pid, **ratings):
    p = state.player(pid)
    return _set(state, pid, profile=replace(p.profile, **ratings))


def post_up_state():
    """home-5 holds the ball on the right block, 9 ft out, away-5 on his back (goal side)."""
    state = five_out_vs_man()
    state = _place(state, home_5=Point(11.0, 32.0), away_5=Point(9.0, 30.5))
    return replace(state, ball=BallHeld("home-5"))


def run(state, ticks, seed=0, commands=None):
    rng = random.Random(seed)
    events = []
    for t in range(ticks):
        result = step(state, (commands or {}).get(t, []), rng)
        state, events = result.state, events + list(result.events)
    return state, events


def test_a_holder_near_the_rim_posts_up_and_turns_his_back_to_the_basket():
    state, events = run(post_up_state(), 20, commands={0: [PostUp("home-5")]})
    assert any(isinstance(e, PostedUp) and e.ball for e in events)
    p = state.player("home-5")
    assert p.posting
    away = RIM.angle_to(p.position)
    assert abs(math.remainder(p.heading - away, 2 * math.pi)) < 0.3


def test_no_post_up_out_on_the_perimeter():
    state = five_out_vs_man()  # home-1 holds it at the top, well beyond post range
    assert state.player("home-1").position.distance_to(state.basket) > POST_RANGE
    _, events = run(state, 1, commands={0: [PostUp("home-1")]})
    assert any(isinstance(e, CommandRejected) for e in events)


def test_off_the_ball_he_runs_to_the_ball_side_block_and_stays_out_of_the_lane():
    state = five_out_vs_man()
    ball_y = state.player("home-1").position.y
    state = _place(state, home_1=Point(25.0, 40.0))  # the ball on the right wing
    # spec change (deeper arc spots, 2026-12-28): from 25.5 ft his run is a foot longer and he
    # left the lane on tick 60, one past the old 60-tick window (main: tick 59)
    state, events = run(state, 70, commands={0: [PostUp("home-5")]})
    p = state.player("home-5")
    assert p.posting and any(isinstance(e, PostedUp) and not e.ball for e in events)
    assert p.position.distance_to(post_spot(state, p)) < 1.5
    assert p.position.y > ball_y  # the ball's side
    assert not in_lane(state, p.position)
    assert p.in_lane_since is None


def test_off_the_ball_he_gives_up_the_block_when_the_entry_does_not_come():
    state = _place(five_out_vs_man(), home_1=Point(25.0, 40.0))
    state, _ = run(state, 1, commands={0: [PostUp("home-5")]})
    until = state.player("home-5").post_until
    assert until > state.tick + POST_HOLD * 20 - 1  # the run there, then POST_HOLD on the block
    state, _ = run(state, until - state.tick - 1)
    assert state.player("home-5").posting
    state, _ = run(state, 2)
    assert not state.player("home-5").posting


def test_size_strength_and_skill_set_the_contests():
    """Spec change (2026-12-31, feature/post-bodies: the back-down is the braced bodies'
    pace, not gain dice, and the seal is geometric, sim/post.py): a lighter, weaker or
    less skilled defender gives ground faster; a stronger or more skilled post man takes it
    faster. Spec change (2026-12-31, feature/post-bodies: square, commit on a read): the
    drop step's price is the defender's read, so it rides on his on-ball D, awareness and
    discipline, not on the post man's skill, whose spin is the run round him."""
    state = post_up_state()
    big, guard = state.player("home-5"), state.player("away-5")
    even = replace(guard, body=big.body, profile=replace(guard.profile, on_ball_d=0.5,
                                                         strength=big.profile.strength))
    big = replace(big, profile=replace(big.profile, post=0.5))
    assert back_down_pace(big, even) > 0.0
    small = replace(even, body=Body(height_in=75.0, weight_lb=190.0, wingspan_in=78.0))
    assert back_down_pace(big, small) > back_down_pace(big, even)
    weak = replace(even, profile=replace(even.profile, strength=0.1))
    assert back_down_pace(big, weak) > back_down_pace(big, even)
    skilled = replace(big, profile=replace(big.profile, post=0.9))
    assert back_down_pace(skilled, even) > back_down_pace(big, even)
    stopper = replace(even, profile=replace(even.profile, on_ball_d=0.9))
    assert back_down_pace(big, stopper) < back_down_pace(big, even)
    assert drop_beat(state, big, stopper) < drop_beat(state, big, even)
    unaware = replace(even, profile=replace(even.profile, awareness=0.1))
    assert drop_beat(state, big, unaware) > drop_beat(state, big, even)
    gambler = replace(even, profile=replace(even.profile, discipline=0.1))
    assert drop_beat(state, big, gambler) > drop_beat(state, big, even)


def test_a_post_shot_is_squared_by_the_move_and_rides_on_the_post_rating():
    state = post_up_state()
    state = _set(state, "home-5", heading=RIM.angle_to(state.player("home-5").position))
    back_to_it = shot_odds(state, "home-5").probability
    posting = _set(state, "home-5", posting=True)
    hook = shot_odds(posting, "home-5").probability
    assert hook > back_to_it
    assert shot_odds(rated(posting, "home-5", post=0.9), "home-5").probability > hook
    assert shot_odds(rated(posting, "home-5", post=0.1), "home-5").probability < hook
    # a turnaround (beyond the hook) leans on mid-range too; a hook does not
    assert shot_odds(rated(posting, "home-5", mid=0.9), "home-5").probability == pytest.approx(hook)
    far = _place(posting, home_5=Point(17.0, 33.0), away_5=Point(15.0, 32.0))
    assert shot_odds(rated(far, "home-5", mid=0.9), "home-5").probability \
        > shot_odds(far, "home-5").probability


def test_a_good_big_post_defender_contests_the_post_shot_harder():
    state = _set(post_up_state(), "home-5", posting=True)
    hook = shot_odds(state, "home-5").probability
    stopper = rated(state, "away-5", on_ball_d=0.9)
    assert shot_odds(stopper, "home-5").probability < hook
    assert shot_odds(rated(state, "away-5", on_ball_d=0.1), "home-5").probability > hook
    small = _set(state, "away-5", body=Body(height_in=75.0, weight_lb=190.0, wingspan_in=78.0))
    tall = _set(state, "away-5", body=Body(height_in=86.0, weight_lb=260.0, wingspan_in=90.0))
    assert shot_odds(small, "home-5").probability > hook > shot_odds(tall, "home-5").probability


def back_down(seed, defender_weight, ticks=40):
    state = post_up_state()
    state = _set(state, "away-5", body=replace(state.player("away-5").body,
                                               weight_lb=defender_weight))
    state, events = run(state, ticks, seed, commands={0: [PostUp("home-5")], 1: [Drive("home-5")]})
    return state, events


def test_backing_down_a_lighter_man_gains_more_ground_and_never_picks_up_the_dribble():
    heavy = light = 0.0
    for seed in range(12):
        s, events = back_down(seed, 300.0)
        heavy += s.player("home-5").position.distance_to(RIM) if isinstance(s.ball, BallHeld) else 0
        assert not any(isinstance(e, PickedUp) for e in events)
        s, events = back_down(seed, 170.0)
        light += s.player("home-5").position.distance_to(RIM) if isinstance(s.ball, BallHeld) else 0
        assert not any(isinstance(e, PickedUp) for e in events)
    assert light < heavy


def test_a_drop_step_spins_past_his_man_or_stands_him_up():
    """Spec change (2026-12-31, feature/post-bodies: the drop step is a run round the
    man's hip, not a roll, so it takes the spin's time, and a spin that does not get past
    leaves him a contained driver, not picked up on the block). Spec change (2026-12-31,
    feature/post-bodies: square, commit on a read): it wins on the defender's read, late
    or to the wrong side, so a poor reader is beaten far more often than a sharp one."""
    def wins(on_ball_d, awareness):
        start = _set(post_up_state(), "away-5", profile=replace(
            post_up_state().player("away-5").profile, on_ball_d=on_ball_d, awareness=awareness))
        won = 0
        for seed in range(30):
            state, events = run(start, 50, seed,
                                commands={0: [PostUp("home-5")], 20: [PostMove("home-5", "drop step")]})
            drop = next(e for e in events if isinstance(e, DropStepped))
            assert not state.player("home-5").posting
            won += drop.won
        return won

    even, poor, sharp = wins(0.5, 0.5), wins(0.1, 0.1), wins(0.9, 0.9)
    assert 0 < even < 30
    assert sharp < even < poor


def test_a_post_move_needs_a_posting_holder():
    _, events = run(post_up_state(), 1, commands={0: [PostMove("home-5", "drop step")]})
    assert any(isinstance(e, CommandRejected) for e in events)


def test_face_up_ends_the_post_up():
    state, _ = run(post_up_state(), 3, commands={0: [PostUp("home-5")],
                                                 2: [PostMove("home-5", "face up")]})
    assert not state.player("home-5").posting


def test_kicking_it_out_ends_the_post_up():
    state, _ = run(post_up_state(), 3, commands={0: [PostUp("home-5")], 2: [Pass("home-5", "home-2")]})
    assert not state.player("home-5").posting


def test_a_shot_from_the_post_ends_it():
    state, _ = run(post_up_state(), 40, commands={0: [PostUp("home-5")], 2: [Shoot("home-5")]})
    assert not any(p.posting for p in state.players)


def seals(deny):
    """Seals over 16 seeds of 240 ticks.

    (2026-12-31, feature/contact-fouls: was 4 seeds, where it came to 1 against 1 once a
    foul roll on home-1's bumps shifted the stream. Over 256 seeds the rates are unchanged,
    231/47 with the rolls on the game's rng against 240/62 with them on their own.)"""
    state = five_out_vs_man()
    state = _place(state, home_1=Point(25.0, 40.0))
    if deny:
        state = step(state, [SetDeny(Team.AWAY, 5)], random.Random(0)).state
    total = 0
    for seed in range(16):
        _, events = run(state, 240, seed, commands={0: [PostUp("home-5")]})
        total += sum(isinstance(e, Sealed) for e in events)
    return total


def test_a_post_man_seals_the_man_behind_him_but_not_one_fronting_him():
    assert seals(deny=False) > 0
    assert seals(deny=True) < seals(deny=False)


def test_the_user_posts_up_and_makes_post_moves_from_the_keyboard():
    from rogue_ball.input import DEFAULT_KEYMAP, action_to_command
    from rogue_ball.options import on_ball_options

    state = post_up_state()
    assert action_to_command(state, DEFAULT_KEYMAP["f"], Team.HOME) == PostUp("home-5")
    labels = [o.label for o in on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)]
    assert "post up" in labels
    state, _ = run(state, 2, commands={0: [PostUp("home-5")]})
    assert action_to_command(state, DEFAULT_KEYMAP["g"], Team.HOME) == PostMove("home-5", "drop step")
    assert action_to_command(state, DEFAULT_KEYMAP["v"], Team.HOME) == PostMove("home-5", "face up")
    labels = [o.label for o in on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)]
    assert any(label.startswith("drop step") for label in labels)
    assert any(label.startswith("back down") for label in labels)


def test_the_post_entry_play_sends_the_5_to_the_block():
    from rogue_ball.sim.commands import CallPlay
    from rogue_ball.sim.plays import load_playbook

    state = five_out_vs_man()
    play = load_playbook()["post entry"]
    state, _ = run(state, 1, commands={0: [CallPlay(Team.HOME, play)]})
    five = state.player("home-5")
    assert five.posting and five.target.distance_to(state.basket) < POST_RANGE


def test_the_user_posts_a_teammate_up_from_the_plays_menu():
    from rogue_ball.command_menu import POST_UP_KEY, OpenMenu, plays_menu, press
    from rogue_ball.input import DEFAULT_PLAYBOOK, action_to_command

    state = five_out_vs_man()
    root = plays_menu(state, Team.HOME, DEFAULT_PLAYBOOK)
    menu = OpenMenu("plays")
    for key in ("b", POST_UP_KEY):
        menu = press(menu, root, key).menu
    action = press(menu, root, "4").action
    assert action_to_command(state, action, Team.HOME) == PostUp("home-4")


def _mismatch(state, pid, defender, post):
    """`pid` a heavy, skilled post man; `defender` a light, poor post defender."""
    state = rated(state, pid, post=post)
    state = _set(state, pid, body=Body(84.0, 270.0, 88.0))
    state = rated(state, defender, on_ball_d=0.2)
    return _set(state, defender, body=Body(76.0, 190.0, 79.0))


def test_the_autopilot_plays_a_mismatch_in_the_post_and_kicks_out_of_a_bad_one():
    from rogue_ball.sim.autopilot import holder_options, post_options

    good = _mismatch(post_up_state(), "home-5", "away-5", post=0.9)
    good, _ = run(good, 1, commands={0: [PostUp("home-5")]})
    values = holder_options(good, good.player("home-5"), random.Random(0))
    best = max(values, key=values.get)
    assert best in post_options(good, good.player("home-5"))  # a post move or the post shot
    bad = rated(post_up_state(), "home-5", post=0.1)
    bad, _ = run(bad, 1, commands={0: [PostUp("home-5")]})
    values = holder_options(bad, bad.player("home-5"), random.Random(0))
    assert isinstance(max(values, key=values.get), Pass)


def test_the_autopilot_posts_up_a_man_with_a_mismatch_off_the_ball():
    from rogue_ball.sim.autopilot import DECISION_EVERY, post_read

    state = replace(five_out_vs_man(), tick=DECISION_EVERY * 10)
    assert post_read(state, Team.HOME) == []  # even matchups: the possession goes on
    state = _mismatch(state, "home-4", "away-4", post=0.9)
    assert post_read(state, Team.HOME) == [PostUp("home-4")]
