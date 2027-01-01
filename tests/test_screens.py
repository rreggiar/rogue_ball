import math
import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.screens import (
    BLINDSIDE_HOLD,
    SCREEN_HOLD,
    catch_on_screens,
    catches,
    end_screen,
    hold_ticks,
    over_spot,
    round_spots,
    screen_spot,
    set_screens,
    waits_for_roll,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.step import step


def _with(state, pid, **changes):
    return replace(state, players=tuple(replace(p, **changes) if p.id == pid else p
                                        for p in state.players))


def _run_until(state, rng, kind, ticks=200):
    for _ in range(ticks):
        result = step(state, [], rng)
        state = result.state
        hits = [e for e in result.events if e.kind == kind]
        if hits:
            return state, hits
    raise AssertionError(f"no {kind} in {ticks} ticks")


def _ball_screen(state):
    """home-5 screens for the handler home-1, on his right."""
    return _with(state, "home-5", screen_for="home-1", screen_side="right")


def _use_screen(state):
    """The handler runs off the screener's hip toward the rim."""
    handler, screener = state.player("home-1"), state.player("home-5")
    through = Point(2 * screener.position.x - handler.position.x,
                    2 * screener.position.y - handler.position.y)
    return _with(state, "home-1", target=through)


def test_screener_sets_beside_the_handlers_defender():
    state, rng = _ball_screen(five_out_vs_man()), random.Random(0)
    state, (event,) = _run_until(state, rng, "ScreenSet")
    screener, defender = state.player("home-5"), state.player("away-1")
    assert event.screener == "home-5" and event.screened_for == "home-1"
    assert screener.screen_set and screener.position.distance_to(defender.position) < 4.0


def test_a_ball_screen_is_set_on_a_guard_sagging_six_feet_off():
    """User, 2026-12-29: a screen 4 feet out stood in front of a guard 6 feet off the ball,
    in the air, and he never met it. It is set beside him."""
    state = _ball_screen(five_out_vs_man())
    handler, guard = state.player("home-1"), state.player("away-1")
    rim = state.basket
    gap = handler.position.distance_to(rim)
    sag = Point(handler.position.x + (rim.x - handler.position.x) / gap * 6.0,
                handler.position.y + (rim.y - handler.position.y) / gap * 6.0)
    state = _with(state, "away-1", position=sag, target=sag)
    spot = screen_spot(state, state.player("home-5"))
    assert spot.distance_to(sag) < 3.5
    assert spot.distance_to(handler.position) > 5.0


def test_screen_catches_the_handlers_defender_not_the_screeners():
    """(Spec change, 2026-12-30, screens as bodies: a caught defender is no longer frozen
    for a fixed hold; the screener's body stands on his line and he goes round it.)"""
    state, rng = _ball_screen(five_out_vs_man()), random.Random(0)
    state, _ = _run_until(state, rng, "ScreenSet")
    state = _use_screen(state)
    state, (event,) = _run_until(state, rng, "Screened", ticks=60)
    assert event.defender == "away-1" and event.screener == "home-5"
    for _ in range(60):
        result = step(state, [], rng)
        state = result.state
        assert not any(e.kind == "Screened" and e.defender == "away-1" for e in result.events)
        assert not any(e.kind == "Screened" and e.defender == "away-5" for e in result.events)


def _screener_at(state, at, slot=1, **ratings):
    """home-`slot` standing at `at`, with these ratings."""
    s = state.player(f"home-{slot}")
    return replace(s, position=at, profile=replace(s.profile, **ratings))


def test_blindside_screen_holds_longer():
    state = five_out_vs_man()
    defender = state.player("away-1")
    ahead = Point(defender.position.x + 2 * math.cos(defender.heading),
                  defender.position.y + 2 * math.sin(defender.heading))
    behind = Point(2 * defender.position.x - ahead.x, 2 * defender.position.y - ahead.y)
    assert hold_ticks(defender, _screener_at(state, ahead)) == SCREEN_HOLD
    assert hold_ticks(defender, _screener_at(state, behind)) == BLINDSIDE_HOLD > SCREEN_HOLD


def test_a_heavy_skilled_screener_holds_longer_and_an_aware_defender_slips_it():
    state = five_out_vs_man()
    defender = state.player("away-1")
    ahead = Point(defender.position.x + 2 * math.cos(defender.heading),
                  defender.position.y + 2 * math.sin(defender.heading))
    assert hold_ticks(defender, _screener_at(state, ahead, slot=5)) > SCREEN_HOLD
    assert hold_ticks(defender, _screener_at(state, ahead, screening=1.0)) > SCREEN_HOLD
    aware = replace(defender, profile=replace(defender.profile, awareness=1.0))
    assert hold_ticks(aware, _screener_at(state, ahead)) < SCREEN_HOLD


def test_end_screen_frees_the_screener():
    state, rng = _ball_screen(five_out_vs_man()), random.Random(0)
    state, _ = _run_until(state, rng, "ScreenSet")
    state = end_screen(state, "home-5")
    assert state.player("home-5").screen_for is None
    assert not state.player("home-5").screen_set


def test_two_screens_side_by_side_catch_a_defender_once_each():
    """Seed 56 cvc: two set screens half a foot apart traded a defender back and forth every
    tick (one remembered screener at a time) and pinned him for seven seconds. (Spec change,
    2026-12-18: a ball screen is talked through, so the first hold is the event's own,
    not a blindside one recomputed here. Spec change, 2026-12-30, screens as bodies: no
    fixed hold, so only that each catches him once.)"""
    state = five_out_vs_man()
    d = state.player("away-1")
    beyond = Point(d.position.x - 6.0, d.position.y)  # where he is trying to go
    state = _with(state, "away-1", target=beyond)
    for slot, dy in ((2, -0.25), (5, 0.25)):
        state = _with(state, f"home-{slot}", position=Point(d.position.x - 2.0, d.position.y + dy),
                      screen_for="home-1", screen_set=True)
    caught = []
    for tick in range(state.tick, state.tick + 60):
        state, events = catch_on_screens(replace(state, tick=tick))
        caught += [e.screener for e in events if e.defender == "away-1"]
    assert sorted(caught) == ["home-2", "home-5"]


def _guard_running(state, at, to):
    """away-1, home-1's guard, at `at` heading for `to`."""
    return _with(state, "away-1", position=at, target=to)


def _set_by(state, craft):
    """home-5 sets a ball screen on home-1's right with this screening and awareness."""
    state = _with(state, "home-5", screen_for="home-1", screen_side="right")
    spot = screen_spot(state, state.player("home-5"))
    s = state.player("home-5")
    state = _with(state, "home-5", position=spot, target=spot,
                  profile=replace(s.profile, screening=craft, awareness=craft))
    state, (event,) = set_screens(state)
    assert event.kind == "ScreenSet"
    return state


def test_a_defender_running_along_the_screens_face_slips_by():
    """The screen is a wall squared to the man it screens, not a circle: a path through it
    is held, one along its face, though within CONTACT, is not (user, 2026-12-25)."""
    state = _set_by(five_out_vs_man(), 0.5)  # set square: its face across the guard's way
    s, g = state.player("home-5").position, state.player("away-1").position
    ux, uy = (s.x - g.x) / 3.0, (s.y - g.y) / 3.0  # from the guard to the screener
    through = _guard_running(state, Point(s.x - 2.0 * ux, s.y - 2.0 * uy),
                             Point(s.x + 4.0 * ux, s.y + 4.0 * uy))
    assert [e.defender for e in catch_on_screens(through)[1]] == ["away-1"]
    start = Point(s.x - 1.2 * ux + 2.0 * uy, s.y - 1.2 * uy - 2.0 * ux)
    along = _guard_running(state, start, Point(start.x - 6.0 * uy, start.y + 6.0 * ux))
    assert catch_on_screens(along)[1] == []


def test_the_catch_priced_on_a_run_is_the_one_the_sim_makes():
    """User, 2027-01-01 ("price the catch"): the autopilot priced every screen as catching
    the man. `catches` walks his run to where he first meets the screener's CONTACT and
    asks the sim's wall (`walled`): a blind run through it is caught; one who sees it goes
    round (`over_spot`), and one running wide of it is not; one already caught stays
    caught while the screener blocks him."""
    state = _set_by(five_out_vs_man(), 0.5)
    screener = state.player("home-5")
    s, g = screener.position, state.player("away-1").position
    ux, uy = (s.x - g.x) / 3.0, (s.y - g.y) / 3.0  # from the guard to the screener
    away = math.atan2(-uy, -ux)
    state = _with(state, "away-5", heading=away)  # the screener's man does not call it
    back = Point(s.x - 6.0 * ux, s.y - 6.0 * uy)
    through = [Point(s.x + 4.0 * ux, s.y + 4.0 * uy)]
    blind = _with(_guard_running(state, back, s), "away-1", heading=away)
    assert catches(blind, blind.player("away-1"), screener, through)
    seeing = _with(_guard_running(state, back, s), "away-1", heading=away + math.pi)
    assert not catches(seeing, seeing.player("away-1"), screener, through)
    wide = [Point(s.x + 4.0 * ux + 5.0 * uy, s.y + 4.0 * uy - 5.0 * ux)]
    assert not catches(blind, blind.player("away-1"), screener, wide)
    held = replace(blind.player("away-1"), position=Point(s.x - 1.5 * ux, s.y - 1.5 * uy),
                   screened_by=(screener.id,))
    assert catches(blind, held, screener, through)


def test_a_poor_screener_leaves_a_seam_over_the_top():
    """An average screener squares up to the man he screens; one with no screening or
    awareness turns his face along the way over the top, and the guard slides through."""
    for craft, held in ((0.5, ["away-1"]), (0.0, [])):
        state = _set_by(five_out_vs_man(), craft)
        s, h = state.player("home-5").position, state.player("home-1").position
        over = Point(s.x + (h.x - s.x) / 6.0, s.y - (s.y - h.y) / 3.0)  # his top side, in contact
        state = _guard_running(state, over, Point(h.x, s.y + 2.0))
        assert [e.defender for e in catch_on_screens(state)[1]] == held, craft


def test_a_back_screen_for_a_roller_waits_outside_the_lane_until_the_roll_comes():
    """Spain's back screen is timed to the roll (fix/deeper-arc-spots, 2026-12-29): the
    screener holds outside the lane while the roller is far off, steps in as he comes, and
    one already in the lane, or screening for a man not rolling, goes straight on."""
    state = _with(five_out_vs_man(), "home-2", position=Point(12.0, 12.0),
                  screen_for="home-5", screen_side="behind")
    far = _with(state, "home-5", position=Point(35.0, 10.0), rolling=True)
    spot = screen_spot(far, far.player("home-2"))
    assert waits_for_roll(far, far.player("home-2"), spot)
    held, _ = set_screens(far)
    assert held.player("home-2").target == Point(12.0, 12.0)
    near = _with(far, "home-5", position=Point(spot.x + 4.0, spot.y))
    nearer = near.player("home-2")
    assert not waits_for_roll(near, nearer, screen_spot(near, nearer))
    walking = _with(far, "home-5", rolling=False)
    assert not waits_for_roll(walking, walking.player("home-2"), spot)
    inside = _with(far, "home-2", position=Point(12.0, 20.0))
    stepped_in = inside.player("home-2")
    assert not waits_for_roll(inside, stepped_in, screen_spot(inside, stepped_in))


def test_the_way_round_a_screen_is_the_shorter_one_no_body_stands_in():
    """Stage 5 (route choice): over or under is the defender's technique (sim/chase.py);
    which side of the screener's body he steps round is the geometry: the shorter way to
    where he is going, unless a body standing there shuts it (Spain's second screener)."""
    state = five_out_vs_man()
    d = _with(state, "away-1", position=Point(30.0, 25.0), velocity=Point(0.0, 0.0)).player("away-1")
    screener = replace(state.player("home-5"), position=Point(26.0, 25.0), velocity=Point(0.0, 0.0))
    to = Point(20.0, 28.0)  # beyond the screen, on its high (+y) side
    near, far = sorted(round_spots(screener, d), key=lambda w: w.y, reverse=True)
    state = _with(state, "home-5", position=screener.position, velocity=Point(0.0, 0.0))
    assert over_spot(state, screener, d, to) == near
    parked = _with(state, "home-4", position=near, velocity=Point(0.0, 0.0))
    assert over_spot(parked, screener, d, to) == far
    passing = _with(state, "home-4", position=near, velocity=Point(0.0, 15.0))
    assert over_spot(passing, screener, d, to) == near  # a man on the move will be gone
