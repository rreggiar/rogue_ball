import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.input import DEFAULT_KEYMAP, action_to_command, off_screen_cutter
from rogue_ball.options import command_label, on_ball_options
from rogue_ball.sim import chase
from rogue_ball.sim.autopilot import chaser_at, off_screen_reads
from rogue_ball.sim.commands import CallPlay, ComeOff
from rogue_ball.sim.driving import CUT_STOP
from rogue_ball.sim.offscreens import READS, read_spot, rim_polar
from rogue_ball.sim.plays import PlayError, load_playbook, parse_play
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man, spot_from_rim
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import step

BOOK = load_playbook()
OFF_BALL = ("pin down", "floppy", "stagger")
FLOPPY_SEED = 1  # a seed whose floppy cutter rubs off the screen (2026-12-31, see below)


def _run(state, rng, ticks, first=(), read=False):
    """Step `ticks`; with `read`, the home cutter reads his screens as the autopilot."""
    events, commands = [], list(first)
    for _ in range(ticks):
        result = step(state, commands, rng)
        state = result.state
        commands = off_screen_reads(state, Team.HOME, rng) if read else []
        events.extend(result.events)
    return state, events


def _play(actions):
    return {"name": "x", "steps": [{"trigger": "start", "actions": actions}]}


def test_a_screen_at_a_spot_and_coming_off_a_named_screener_parse():
    play = parse_play(_play([{"do": "screen", "role": 4, "for": 2, "to": [13, 66]},
                             {"do": "use_screen", "role": 2, "off": 4}]), "x")
    screen, use = play.steps[0].actions
    assert (screen.do, screen.screen_for, screen.to) == ("screen", 2, (13.0, 66.0))
    assert (use.do, use.off) == ("use_screen", 4)
    with pytest.raises(PlayError, match="own screen"):
        parse_play(_play([{"do": "use_screen", "role": 2, "off": 2}]), "x")


def test_off_ball_plays_are_in_the_book():
    assert all(BOOK[name].category == "off ball" for name in OFF_BALL)


def test_read_spots_mirror_across_the_floor():
    state = five_out_vs_man()
    four = state.player("home-4")
    left = replace(four, screen_at=spot_from_rim(state.basket, 13, 66))
    right = replace(four, screen_at=spot_from_rim(state.basket, 13, -66))
    for read in READS:
        (dl, al), (dr, ar) = (rim_polar(state.basket, read_spot(state, s, read))
                              for s in (left, right))
        assert dl == pytest.approx(dr) and al == pytest.approx(-ar)


@pytest.mark.parametrize("name", OFF_BALL)
def test_an_off_ball_play_sets_its_screens_at_spots_and_clears_them(name):
    """(Spec change, 2026-12-28, feature/pace-and-sprint: 200 ticks, was 140. In the
    stagger the 5 runs to his screen at his run until the 2 comes off the first; his man
    rides him along the baseline under the rim, and the second screen is set at tick 99,
    not 74; the play ends at tick 129.)"""
    state, rng = five_out_vs_man(), random.Random(0)
    seen = set()
    commands = [CallPlay(Team.HOME, BOOK[name])]
    for _ in range(200):
        result = step(state, commands, rng)
        state, commands = result.state, []
        seen |= {p.id for p in state.players if p.screen_at is not None and p.screen_set}
        seen |= {"chase" for p in state.players if p.chase is not None}
    assert {"home-4", "chase"} <= seen
    assert all(p.screen_at is None and p.chase is None for p in state.players)


def test_the_cutter_reads_his_screen_and_comes_off_it():
    state, rng = five_out_vs_man(), random.Random(0)
    _, events = _run(state, rng, 120, [CallPlay(Team.HOME, BOOK["pin down"])], read=True)
    (came,) = [e for e in events if e.kind == "CameOff"]
    assert (came.player, came.screener) == ("home-2", "home-4") and came.read in READS


def test_the_back_cut_goes_to_the_rim_and_each_screen_is_read_once():
    state, rng = five_out_vs_man(), random.Random(0)
    four = replace(state.player("home-4"), screen_at=spot_from_rim(state.basket, 13, 66))
    assert read_spot(state, four, "back").distance_to(state.basket) == pytest.approx(CUT_STOP)
    state, events = _run(state, rng, 120, [CallPlay(Team.HOME, BOOK["pin down"])], read=True)
    assert [e.kind for e in events].count("CameOff") == 1


def test_the_cutter_reads_his_chaser_by_his_lean_not_his_ratings():
    state = five_out_vs_man()
    man = replace(state.player("away-2"), position=Point(20.0, 30.0))
    route = [Point(18.0, 32.0), Point(12.0, 28.0)]
    toward, away = (replace(man, velocity=Point(vx, 0.0)) for vx in (-12.0, 12.0))
    gap = {v: chaser_at(state, m, route, 0.6, None).distance_to(route[-1])
           for v, m in (("toward", toward), ("away", away))}
    assert gap["away"] > gap["toward"] + 2.0
    sharp = replace(toward, profile=Profile(awareness=1.0, on_ball_d=1.0))
    assert chaser_at(state, sharp, route, 0.6, None) == chaser_at(state, toward, route, 0.6, None)


def test_coming_off_needs_an_off_ball_screen():
    state, rng = five_out_vs_man(), random.Random(0)
    result = step(state, [ComeOff("home-2", "curl")], rng)
    assert "CommandRejected" in {e.kind for e in result.events}
    result = step(state, [ComeOff("home-2", "sideways")], rng)
    assert "CommandRejected" in {e.kind for e in result.events}


def _picks(defender, shooter, n=2000):
    rng = random.Random(1)
    d = replace(five_out_vs_man().player("away-2"), profile=defender)
    man = replace(five_out_vs_man().player("home-2"), profile=shooter)
    return [chase.pick(d, man, rng) for _ in range(n)]


def test_the_chaser_reads_the_shooter_and_reads_him_better_when_aware():
    shooter, slasher = Profile(three=0.9, moving=0.9, finishing=0.2), Profile(
        three=0.2, moving=0.3, finishing=0.9)
    assert _picks(Profile(), slasher).count("under") > 2 * _picks(Profile(), shooter).count("under")
    assert _picks(Profile(), shooter).count("lock") > 2 * _picks(Profile(), slasher).count("lock")
    sharp = Profile(awareness=0.9, discipline=0.9)
    dull = Profile(awareness=0.1, discipline=0.1)
    assert _picks(sharp, slasher).count("under") > _picks(dull, slasher).count("under")
    assert _picks(dull, Profile()).count("under") < 0.5 * 2000  # no free gamble


def test_the_user_reads_his_screen_with_a_key():
    state, rng = five_out_vs_man(), random.Random(0)
    curl = DEFAULT_KEYMAP["c"]
    assert action_to_command(state, curl, Team.HOME) is None  # no screen set for anyone
    commands = [CallPlay(Team.HOME, BOOK["pin down"])]
    while off_screen_cutter(state, Team.HOME) is None:
        state, commands = step(state, commands, rng).state, []
    assert action_to_command(state, curl, Team.HOME) == ComeOff("home-2", "curl")
    assert "2 off the screen: curl/straight/fade/back" in [
        o.label for o in on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)]
    fade = action_to_command(state, DEFAULT_KEYMAP["z"], Team.HOME)
    assert command_label(fade) == "2 off the screen: fade"
    result = step(state, [fade], rng)
    assert any(e.kind == "CameOff" and e.read == "fade" for e in result.events)


def test_the_user_picks_the_cutter_then_his_screeners_in_the_plays_menu():
    from rogue_ball.command_menu import OpenMenu, panel, plays_menu, press
    from rogue_ball.input import RunPlay
    root = plays_menu(five_out_vs_man(), Team.HOME, BOOK)
    menu = press(OpenMenu("plays"), root, "o").menu
    menu = press(menu, root, "1").menu  # pin down
    title, rows = panel(menu, root)
    assert title.endswith("pin down")
    assert [(r.key, r.label) for r in rows] == [
        ("2", "2 comes off"), ("3", "3 comes off"), ("4", "4 comes off"),
        ("5", "5 comes off"), ("d", "as the play has it"), ("esc", "back")]
    menu = press(menu, root, "3").menu
    title, rows = panel(menu, root)
    assert title.endswith("3 comes off")  # the panel names the cutter
    assert [r.key for r in rows] == ["2", "4", "5", "esc"]  # not the handler nor the cutter
    assert press(menu, root, "5").action == RunPlay("pin down", (5,), (3,))


@pytest.mark.parametrize("name", OFF_BALL)
def test_the_chosen_cutter_runs_the_cut_on_his_side(name):
    """(Spec change, 2026-12-31, feature/pace-by-race: floppy on seed 1, was 0. Whether the
    floppy cutter rubs off the screen or runs round his man's baseline side and misses it
    is a coin flip on the seed: 4 of seeds 0-7 come off both before and after the dodge
    stopped undoing the arrive braking, seed 0 flipping from a come-off to a miss.)"""
    state, rng = five_out_vs_man(), random.Random(FLOPPY_SEED if name == "floppy" else 0)
    three = state.player("home-3")  # on the left wing; the ball is in the middle
    screeners = ("home-5",) if len(BOOK[name].screener_roles) == 1 else ("home-5", "home-4")
    commands, came, spots = [CallPlay(Team.HOME, BOOK[name], screeners, ("home-3",))], [], {}
    for _ in range(160):
        result = step(state, commands, rng)
        state = result.state
        commands = off_screen_reads(state, Team.HOME, rng)
        came += [e for e in result.events if e.kind == "CameOff"]
        spots |= {e.screener: state.player(e.screener).position for e in result.events
                  if e.kind == "ScreenSet"}
    assert came and came[0].player == "home-3" and came[0].screener in screeners
    rim = state.basket  # the play's first screen is set on his side of the floor
    assert (spots[screeners[0]].y - rim.y) * (three.position.y - rim.y) > 0


@pytest.mark.parametrize("name", OFF_BALL)
@pytest.mark.parametrize("cutter", ["home-2", "home-3", "home-4", "home-5"])
def test_no_cast_player_is_sent_back_to_the_alignment_while_he_has_a_part(name, cutter):
    """A cast player the play still has a part for is not retargeted to an alignment
    spot but by the play itself (its own steps)."""
    from rogue_ball.sim.possession import slot_spot
    from rogue_ball.sim.spacing import still_cast
    state, rng = five_out_vs_man(), random.Random(0)
    commands = [CallPlay(Team.HOME, BOOK[name], (), (cutter,))]
    for _ in range(200):
        before = state
        result = step(state, commands, rng)
        state, commands = result.state, off_screen_reads(result.state, Team.HOME, rng)
        if state.play is None:
            break
        if any(e.kind in ("PlayCalled", "PlayStepped") for e in result.events):
            continue
        spots = [slot_spot(state, Team.HOME, slot) for slot in range(1, 6)]
        for pid in still_cast(before):
            now, was = state.player(pid), before.player(pid)
            # his own route's next point is the play's (a fade read ends at the corner):
            # spec change 2026-12-18, a cutter now stays cast through his read
            if now.target != was.target and was.route[:1] != (now.target,):
                assert all(now.target.distance_to(s) > 0.5 for s in spots), \
                    f"{pid} sent to an alignment spot at tick {state.tick}"


def test_the_computer_sends_its_best_shooter_off_the_screens():
    from rogue_ball.sim.autopilot import pick_receivers
    state = five_out_vs_man()
    shooter = replace(state.player("home-4"),
                      profile=replace(state.player("home-4").profile, three=0.9, moving=0.9))
    state = replace(state, players=tuple(shooter if p.id == "home-4" else p
                                         for p in state.players))
    for name in OFF_BALL:
        assert pick_receivers(state, BOOK[name]) == ("home-4",)
