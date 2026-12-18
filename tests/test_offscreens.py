import random
from dataclasses import replace

import pytest

from rogue_ball.input import DEFAULT_KEYMAP, action_to_command, off_screen_cutter
from rogue_ball.options import command_label, on_ball_options
from rogue_ball.sim import chase
from rogue_ball.sim.autopilot import off_screen_reads
from rogue_ball.sim.commands import CallPlay, ComeOff
from rogue_ball.sim.offscreens import READS, read_spot, rim_polar
from rogue_ball.sim.plays import PlayError, load_playbook, parse_play
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man, spot_from_rim
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import step

BOOK = load_playbook()
OFF_BALL = ("pin down", "floppy", "stagger")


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
    state, rng = five_out_vs_man(), random.Random(0)
    seen = set()
    commands = [CallPlay(Team.HOME, BOOK[name])]
    for _ in range(140):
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


def test_coming_off_needs_an_off_ball_screen():
    state, rng = five_out_vs_man(), random.Random(0)
    result = step(state, [ComeOff("home-2", "curl")], rng)
    assert "CommandRejected" in {e.kind for e in result.events}
    result = step(state, [ComeOff("home-2", "sideways")], rng)
    assert "CommandRejected" in {e.kind for e in result.events}


def _picks(profile, n=2000):
    rng = random.Random(1)
    d = replace(five_out_vs_man().player("away-2"), profile=profile)
    return [chase.pick(d, rng) for _ in range(n)]


def test_gambling_under_is_indiscipline_and_top_locking_is_awareness():
    base = _picks(Profile())
    wild = _picks(Profile(discipline=0.2))
    sharp = _picks(Profile(awareness=0.8))
    assert wild.count("under") > 1.5 * base.count("under")
    assert sharp.count("lock") > 1.5 * base.count("lock")
    assert base.count("trail") > base.count("under") + base.count("lock")


def test_the_user_reads_his_screen_with_a_key():
    state, rng = five_out_vs_man(), random.Random(0)
    curl = DEFAULT_KEYMAP["c"]
    assert action_to_command(state, curl, Team.HOME) is None  # no screen set for anyone
    commands = [CallPlay(Team.HOME, BOOK["pin down"])]
    while off_screen_cutter(state, Team.HOME) is None:
        state, commands = step(state, commands, rng).state, []
    assert action_to_command(state, curl, Team.HOME) == ComeOff("home-2", "curl")
    assert "2 off the screen: curl/straight/fade" in [
        o.label for o in on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)]
    fade = action_to_command(state, DEFAULT_KEYMAP["z"], Team.HOME)
    assert command_label(fade) == "2 off the screen: fade"
    result = step(state, [fade], rng)
    assert any(e.kind == "CameOff" and e.read == "fade" for e in result.events)
