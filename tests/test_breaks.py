import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.sim.breaks import corner_lane, numbers, outlet_spot, wants_outlet
from rogue_ball.sim.carrying import Carry
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.pickup import PICKUP_DEPTH
from rogue_ball.sim.possession import change_possession, in_frontcourt, spot_for
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BreakDefense, Pace, Pickup, Team, ball_position
from rogue_ball.sim.step import step
from rogue_ball.sim.transition import AT_SPOT, DENY_GAP, PRESS_GAP, is_back


def run(state, ticks, commands=()):
    rng = random.Random(0)
    for i in range(ticks):
        state = step(state, list(commands) if i == 0 else [], rng).state
    return state


def carried(state, rng, carry):
    """One step with the offense's handler brought up as the computer does (sim/carrying.py):
    the sim no longer runs a handler anywhere himself (spec, 2026-12-23)."""
    steer = carry.command(state, [])
    return step(state, [] if steer is None else [steer], rng).state


def defensive_board(rebounder: str):
    """Away takes the ball at home's end, as on a defensive rebound."""
    return change_possession(five_out_vs_man(Team.HOME), Team.AWAY, rebounder)


def test_the_outlet_spot_is_at_the_free_throw_line_extended_on_the_balls_side():
    state = defensive_board("away-3")
    near, far = outlet_spot(state, 10.0), outlet_spot(state, 40.0)
    assert near.x == far.x == court.FREE_THROW_LINE_FROM_BASELINE  # away comes from the left end
    assert near.y < 5.0 and far.y > court.WIDTH - 5.0


def test_after_a_defensive_board_the_1_releases_to_the_outlet_on_the_rebound_side():
    state = defensive_board("away-3")
    holder = state.player("away-3")
    assert not in_frontcourt(state, holder) and wants_outlet(state)
    state = run(state, 1)
    one = state.player("away-1")
    assert one.target == outlet_spot(state, state.player("away-3").position.y)


def test_the_1_who_catches_the_outlet_goes_where_his_handler_takes_him():
    """Spec change, 2026-12-23: he used to run himself to his spot; now he stops on the
    catch and his handler (the keys, or the computer's carry) brings it up."""
    state = run(defensive_board("away-3"), 40)
    state = run(state, 40, [Pass("away-3", "away-1")])
    assert isinstance(state.ball, BallHeld) and state.ball.holder == "away-1"
    one = state.player("away-1")
    assert one.target == one.position


def test_no_outlet_run_when_the_1_rebounds_he_brings_it_up():
    state = run(defensive_board("away-1"), 1)
    assert not wants_outlet(state)
    one = state.player("away-1")
    assert one.target == one.position  # his handler brings it up (spec, 2026-12-23)


def test_the_panel_offers_the_outlet_to_the_1():
    from rogue_ball.input import DEFAULT_KEYMAP
    from rogue_ball.options import on_ball_options

    state = run(defensive_board("away-3"), 1)
    labels = [o.label for o in on_ball_options(state, DEFAULT_KEYMAP, Team.AWAY)]
    assert any(label.startswith("outlet to 1: defender ") for label in labels)
    assert any(label.startswith("pass to 2: defender ") for label in labels)


def test_the_autopilot_throws_the_outlet_once_the_1_is_there():
    from rogue_ball.sim.autopilot import run_offense
    from rogue_ball.sim.events import PassStarted

    state, rng = defensive_board("away-3"), random.Random(1)
    passes = []
    for _ in range(80):
        result = step(state, run_offense(state, rng, Team.AWAY), rng)
        state = result.state
        passes += [e for e in result.events if isinstance(e, PassStarted)]
        if passes:
            break
    assert passes and passes[0].passer == "away-3" and passes[0].receiver == "away-1"


def pushing_board(rebounder: str):
    state = five_out_vs_man(Team.HOME)
    state = replace(state, pace=state.pace.set(Team.AWAY, Pace.PUSH))
    return change_possession(state, Team.AWAY, rebounder)


def test_pace_starts_at_pull_and_is_set_by_command():
    from rogue_ball.sim.commands import SetPace
    from rogue_ball.sim.events import PaceSet

    state = five_out_vs_man(Team.HOME)
    assert state.pace[Team.HOME] is state.pace[Team.AWAY] is Pace.PULL
    result = step(state, [SetPace(Team.AWAY, Pace.PUSH)], random.Random(0))
    assert result.state.pace[Team.AWAY] is Pace.PUSH
    assert any(isinstance(e, PaceSet) and e.pace == "push" for e in result.events)


def test_on_a_push_the_wings_fill_the_corners_and_a_big_runs_to_the_rim():
    """Spec change (coordinator, 2026-12-21: corners empty last): the corner runners stay
    in the corners; the big flows on to his spot."""
    state = run(pushing_board("away-5"), 1)
    rim = state.basket
    two, three, four = (state.player(f"away-{n}") for n in (2, 3, 4))
    assert two.target.y != three.target.y  # opposite corners
    for wing in (two, three):
        assert abs(wing.target.x - rim.x) < 1.0  # level with the rim: the corner
        assert wing.route == ()
    assert four.target.distance_to(rim) < 5.0 and four.route == (spot_for(state, four),)


def test_the_5_runs_to_the_rim_when_the_4_has_the_ball():
    state = run(pushing_board("away-4"), 1)
    assert state.player("away-5").target.distance_to(state.basket) < 5.0


def _ticks_to_frontcourt(state, ids, limit=400):
    rng = random.Random(0)
    for tick in range(limit):
        if all(in_frontcourt(state, state.player(i)) for i in ids):
            return tick
        state = step(state, [], rng).state
    return limit


def test_a_push_gets_the_runners_over_half_court_sooner_than_a_pull():
    runners = ("away-2", "away-3", "away-4")
    pull = _ticks_to_frontcourt(defensive_board("away-5"), runners)
    push = _ticks_to_frontcourt(pushing_board("away-5"), runners)
    assert push < pull


def test_the_pace_key_toggles_between_push_and_pull():
    from rogue_ball.input import TogglePace, action_to_command
    from rogue_ball.sim.commands import SetPace

    state = five_out_vs_man(Team.HOME)
    assert action_to_command(state, TogglePace(), Team.HOME) == SetPace(Team.HOME, Pace.PUSH)
    state = replace(state, pace=state.pace.set(Team.HOME, Pace.PUSH))
    assert action_to_command(state, TogglePace(), Team.HOME) == SetPace(Team.HOME, Pace.PULL)


def test_the_panel_shows_the_pace_and_the_play_by_play_names_it():
    from rogue_ball.input import DEFAULT_KEYMAP
    from rogue_ball.options import calls_options
    from rogue_ball.playbyplay import describe
    from rogue_ball.sim.events import PaceSet

    state = five_out_vs_man(Team.HOME)
    assert "pace: pull" in [o.label for o in calls_options(state, DEFAULT_KEYMAP, Team.HOME)]
    assert describe(PaceSet(3, "home", "push")).endswith("home offense: push the ball up")


def placed(state, spots: dict[str, tuple[float, float]]):
    """`state` with the named players moved to (x, y) and standing still there."""
    from rogue_ball.court import Point

    def put(p):
        if p.id not in spots:
            return p
        point = Point(*spots[p.id])
        return replace(p, position=point, target=point)
    return replace(state, players=tuple(put(p) for p in state.players))


def far_back(team: str, slots, x: float):
    return {f"{team}-{n}": (x, 5.0 + 8 * n) for n in slots}


def test_a_two_on_one_reads_two_on_one():
    # away attacks the right rim (x 88.75); the ball is at x 60
    state = defensive_board("away-1")
    state = placed(state, {"away-1": (60, 25), "away-2": (62, 10), "home-1": (75, 25),
                           **far_back("away", (3, 4, 5), 30), **far_back("home", (2, 3, 4, 5), 40)})
    assert numbers(state) == (2, 1)


def test_a_three_on_two_counts_a_wing_just_behind_the_ball():
    state = defensive_board("away-1")
    state = placed(state, {"away-1": (60, 25), "away-2": (58, 8), "away-3": (66, 42),
                           "home-1": (72, 20), "home-2": (80, 30),
                           **far_back("away", (4, 5), 30), **far_back("home", (3, 4, 5), 45)})
    assert numbers(state) == (3, 2)


def test_no_numbers_read_in_the_half_court():
    assert numbers(five_out_vs_man(Team.HOME)) is None


def test_the_panel_shows_the_numbers_in_transition():
    from rogue_ball.input import DEFAULT_KEYMAP
    from rogue_ball.options import on_ball_options

    state = defensive_board("away-1")
    state = placed(state, {"away-1": (60, 25), "away-2": (62, 10), "home-1": (75, 25),
                           **far_back("away", (3, 4, 5), 30), **far_back("home", (2, 3, 4, 5), 40)})
    assert on_ball_options(state, DEFAULT_KEYMAP, Team.AWAY)[0].label == "numbers: 2 on 1"


def _run_play(state, name: str, screeners: tuple[str, ...], limit=200):
    """Call `name` now and step until it ends, the handler driving off its ball screen as
    the user would; (state, events) at the end."""
    from rogue_ball.bench import ScreenUser
    from rogue_ball.sim.commands import CallPlay
    from rogue_ball.sim.plays import load_playbook

    rng, seen, user = random.Random(0), [], ScreenUser()
    cmds = [CallPlay(state.offense, load_playbook()[name], screeners)]
    for _ in range(limit):
        result = step(state, cmds, rng)
        state, cmds = result.state, user(result.state, result.events)
        seen += [e.kind for e in result.events]
        if "PlayEnded" in seen:
            break
    return state, seen


def test_a_drag_screen_runs_from_the_backcourt():
    state = run(defensive_board("away-1"), 10)
    assert not in_frontcourt(state, state.player("away-1")) and state.transition
    state, seen = _run_play(state, "drag screen", ("away-5",))
    assert {"PlayCalled", "ScreenSet", "PlayEnded"} <= set(seen)


def _move_two(state):
    """Call a one-step play that sends the 2 to the low post; it ends the same tick."""
    from rogue_ball.sim.commands import CallPlay
    from rogue_ball.sim.plays import Play, PlayAction, Step, Trigger

    play = Play("post the 2", (Step(Trigger("start"), (PlayAction("move", 2, to=(9.0, 80.0)),)),))
    return step(state, [CallPlay(state.offense, play, ())], random.Random(0))


def test_a_play_ending_in_transition_sends_its_free_players_to_their_spots():
    result = _move_two(run(defensive_board("away-1"), 10))
    two = result.state.player("away-2")
    assert "PlayEnded" in [e.kind for e in result.events] and result.state.transition
    assert two.target == spot_for(result.state, two)


def test_a_play_ending_in_the_half_court_leaves_its_players_where_it_sent_them():
    result = _move_two(five_out_vs_man(Team.HOME))
    two = result.state.player("home-2")
    assert "PlayEnded" in [e.kind for e in result.events] and not result.state.transition
    assert two.target != spot_for(result.state, two)


def test_a_runner_who_catches_a_throw_ahead_stops_filling_his_lane():
    """Spec change, 2026-12-23: he used to head for his spot; now his handler moves him."""
    state = run(pushing_board("away-5"), 1)
    assert abs(state.player("away-2").target.x - state.basket.x) < 1.0  # his corner lane
    state = placed(state, {"away-1": (40, 25)})
    state = replace(state, ball=BallHeld("away-2"))  # he has caught the throw-ahead
    # spec change (deeper arc spots, 2026-12-28): from the 23.5 ft corner he was moving at the
    # catch, and his stride carries him past his pull-up a tick before he settles on it
    state = run(state, 2)
    two = state.player("away-2")
    assert two.route == () and two.target == two.position


def breaking(call: BreakDefense, rebounder: str = "away-5", pace: Pace = Pace.PUSH):
    """Away pushes off a defensive board; home defends the break with `call`."""
    state = five_out_vs_man(Team.HOME)
    state = replace(state, pace=state.pace.set(Team.AWAY, pace),
                    calls=state.calls.set_break_defense(Team.HOME, call))
    return change_possession(state, Team.AWAY, rebounder)


def test_break_defense_starts_normal_and_is_set_by_command():
    from rogue_ball.sim.commands import SetBreakDefense
    from rogue_ball.sim.events import BreakDefenseSet

    state = five_out_vs_man(Team.HOME)
    assert state.calls.break_defense(Team.HOME) is BreakDefense.NORMAL
    result = step(state, [SetBreakDefense(Team.HOME, BreakDefense.GET_BACK)], random.Random(0))
    assert result.state.calls.break_defense(Team.HOME) is BreakDefense.GET_BACK
    assert any(isinstance(e, BreakDefenseSet) and e.call == "get back" for e in result.events)


def _ticks_until_all_back(state, limit=400):
    """Spec change (sim/pickup.py): a defender waiting for his man at the arc, his pickup
    point, is back, though the ball may be nearer the rim than he is (a trailer's man)."""
    rng, carry = random.Random(0), Carry(Team.AWAY)
    arc = PICKUP_DEPTH[Pickup.ARC] + AT_SPOT
    for tick in range(limit):
        ball = ball_position(state)
        if all(is_back(d, ball, state.basket) or d.position.distance_to(state.basket) <= arc
               for d in state.team(Team.HOME)):
            return tick
        state = carried(state, rng, carry)
    return limit


def test_getting_back_sprints_the_defenders_a_normal_call_lets_run():
    """Spec change (2026-12-28, amending 2026-12-16's "normal sprints to the spots too"): a
    defender already ahead of the ball runs to his spot under a normal call, and the get-back
    call sprints him. (The old test raced the whole defense back: on main both calls took 77
    ticks; with the ahead men priced at their run, `matchup_cost` deals this break otherwise
    under a normal call, its 3 picks up the push, and that call got back in 70, the get-back
    in 77: a race of matchups, not of the call's speed.)
    Spec change (2026-12-31, feature/pace-by-race): the get-back call offers the sprint, it
    does not force it. He takes it while his race with the ball is thin (15 ft ahead of a
    ball that would beat him there at a run: `racing`), and runs once he is comfortably ahead
    (35 ft ahead, his lead past his motor's cushion); a normal call never offers it. The old
    test measured the 15 ft man after 30 ticks, by which time, the ball standing, he had won
    his race and gone to a run."""
    from rogue_ball.sim.gait import run_speed
    from rogue_ball.sim.movement import racing, update_movement
    from rogue_ball.sim.transition import ahead_of_play

    def ahead_by(call, gap):
        state = run(breaking(call), 20)
        rim, ball = state.basket, ball_position(state)
        d = next(p for p in state.team(Team.HOME) if p.assignment)
        toward = 1.0 if rim.x > ball.x else -1.0
        start = court.Point(rim.x - toward * (abs(ball.x - rim.x) - gap), rim.y)
        state = replace(state, players=tuple(
            replace(p, position=start, target=rim, velocity=court.Point(0.0, 0.0),
                    assignment=None)  # nobody's man: only the ball puts him ahead
            if p.id == d.id else p for p in state.players))
        assert ahead_of_play(state, state.player(d.id))
        return state, d.id

    for call in (BreakDefense.NORMAL, BreakDefense.GET_BACK):
        thin, d = ahead_by(call, 15.0)
        assert racing(thin, thin.player(d)) is (call is BreakDefense.GET_BACK)
        far, d = ahead_by(call, 35.0)
        assert not racing(far, far.player(d))
        top = 0.0
        for _ in range(30):
            far = update_movement(far, 0.05)
            v = far.player(d).velocity
            top = max(top, (v.x ** 2 + v.y ** 2) ** 0.5)
        assert top == pytest.approx(run_speed(far.player(d)), abs=0.5)


def test_a_push_offers_the_sprint_to_the_ball_and_the_lane_races_that_need_it():
    """Spec (2026-12-31, feature/pace-by-race): a push makes the sprint available, not
    forced. The ball takes it; a wing filling his lane takes it only ahead of the defense
    with a thin lead to his lane (`racing`): behind it he has no race to win, and well
    clear of it he runs, arriving when needed."""
    from rogue_ball.sim.movement import racing

    state = run(breaking(BreakDefense.NORMAL), 5)
    assert racing(state, state.player(state.ball.holder))
    wing = state.player("away-2")
    lane = wing.target

    def at(share):
        spot = court.Point(wing.position.x + (lane.x - wing.position.x) * share,
                           wing.position.y + (lane.y - wing.position.y) * share)
        placed = replace(state, players=tuple(replace(p, position=spot) if p.id == wing.id else p
                                              for p in state.players))
        return racing(placed, placed.player(wing.id))

    assert not at(0.1)  # behind the defense
    assert at(0.5)  # ahead of it, the nearest defender a sprint from beating him there
    assert not at(0.7)  # a second clear: he runs


def test_under_any_call_a_defender_behind_the_ball_sprints_back():
    """Effort is not the call: whoever is behind the ball sprints back (his motor sets how
    hard). Get back is the whole defense sprinting, those already back too."""
    for call in (BreakDefense.NORMAL, BreakDefense.PRESS):
        state, rng, carry = breaking(call), random.Random(0), Carry(Team.AWAY)
        for _ in range(20):
            state = carried(state, rng, carry)
        ball = ball_position(state)
        behind = [d for d in state.team(Team.HOME) if not is_back(d, ball, state.basket)]
        assert behind
        for d in behind:
            assert d.velocity.distance_to(court.Point(0.0, 0.0)) > d.max_speed + 0.1  # past a jog


def test_the_press_picks_up_the_ball_in_the_backcourt_goal_side():
    state = run(breaking(BreakDefense.PRESS), 1)
    holder = state.player("away-5")
    nearest = min(state.team(Team.HOME), key=lambda d: d.position.distance_to(holder.position))
    assert nearest.target.distance_to(holder.position) < PRESS_GAP + 0.5
    assert nearest.target.distance_to(state.basket) < holder.position.distance_to(state.basket)


def test_the_press_fronts_the_outlet_man():
    state = run(breaking(BreakDefense.PRESS), 1)
    one, holder = state.player("away-1"), state.player("away-5")
    deniers = [d for d in state.team(Team.HOME)
               if d.target.distance_to(one.position) < DENY_GAP + 0.5]
    assert deniers
    (denier,) = deniers
    assert denier.target.distance_to(holder.position) < one.position.distance_to(holder.position)


def test_the_press_lets_go_once_the_ball_crosses_half_court():
    state = breaking(BreakDefense.PRESS, rebounder="away-1")
    over = 10.0 if state.basket.x > court.HALF_LENGTH else -10.0
    state = placed(state, {"away-1": (court.HALF_LENGTH + over, 25.0)})
    assert in_frontcourt(state, state.player("away-1"))
    pressed = run(state, 1)
    normal = run(replace(state, calls=state.calls.set_break_defense(Team.HOME,
                                                                    BreakDefense.NORMAL)), 1)
    assert [d.target for d in pressed.team(Team.HOME)] == \
        [d.target for d in normal.team(Team.HOME)]


def test_the_break_keys_set_the_call_and_the_panel_and_play_by_play_show_it():
    from rogue_ball.input import DEFAULT_KEYMAP, CallBreakDefense, action_to_command
    from rogue_ball.options import calls_options, command_label
    from rogue_ball.playbyplay import describe
    from rogue_ball.sim.commands import SetBreakDefense

    state = five_out_vs_man(Team.AWAY)  # home on defense
    cmd = action_to_command(state, CallBreakDefense(BreakDefense.GET_BACK), Team.HOME)
    assert cmd == SetBreakDefense(Team.HOME, BreakDefense.GET_BACK)
    assert command_label(cmd) == "break: get back"
    result = step(state, [cmd], random.Random(0))
    labels = [o.label for o in calls_options(result.state, DEFAULT_KEYMAP, Team.HOME)]
    assert "transition: get back" in labels
    (event,) = [e for e in result.events if e.kind == "BreakDefenseSet"]
    assert describe(event).endswith("home defense: get back")


def test_motor_decides_how_hard_a_team_sprints_back():
    def with_motor(state, motor):
        return replace(state, players=tuple(
            replace(p, profile=replace(p.profile, motor=motor)) if p.team is Team.HOME else p
            for p in state.players))

    lazy = _ticks_until_all_back(with_motor(breaking(BreakDefense.GET_BACK), 0.0))
    average = _ticks_until_all_back(breaking(BreakDefense.GET_BACK))
    hustle = _ticks_until_all_back(with_motor(breaking(BreakDefense.GET_BACK), 1.0))
    assert hustle < average < lazy


def test_a_defender_back_of_the_ball_but_behind_his_man_sprints_too():
    """A wing running his lane ahead of the ball: his defender is back of the ball but
    losing the race to his man, so he sprints; one goal side of both and at his spot does not.
    Spec change (2026-12-28, amending 2026-12-16's "one still short of his spot sprints to
    it"): one ahead of the ball and short of his spot runs to it; one level with the ball
    and short of it still sprints."""
    from rogue_ball.sim.transition import running_back

    state = run(breaking(BreakDefense.NORMAL), 20)
    rim, ball = state.basket, ball_position(state)
    d = next(p for p in state.team(Team.HOME) if p.assignment)
    toward = 1.0 if rim.x > ball.x else -1.0
    out = abs(ball.x - rim.x)

    def placed(defender_out, man_out):
        at = {d.id: court.Point(rim.x - toward * defender_out, rim.y),
              d.assignment: court.Point(rim.x - toward * man_out, rim.y + 6.0)}
        return replace(state, players=tuple(
            replace(p, position=at[p.id], target=at[p.id] if p.id == d.id else p.target)
            if p.id in at else p for p in state.players))

    behind, ahead = placed(out - 5.0, out - 15.0), placed(out - 15.0, out - 5.0)
    assert running_back(behind, behind.player(d.id))  # back of the ball, behind his man
    assert not running_back(ahead, ahead.player(d.id))  # goal side of both, at his spot
    short = replace(ahead, players=tuple(
        replace(p, target=court.Point(p.position.x, p.position.y + 10.0)) if p.id == d.id else p
        for p in ahead.players))
    assert not running_back(short, short.player(d.id))  # ahead of both, short of his spot
    level = placed(out - 1.0, out + 5.0)
    level = replace(level, players=tuple(
        replace(p, target=court.Point(p.position.x, p.position.y + 10.0)) if p.id == d.id else p
        for p in level.players))
    assert running_back(level, level.player(d.id))  # level with the ball, short of his spot


def test_a_defender_beaten_by_his_man_chases_him_and_one_back_stays_home():
    """A wing running his lane past his defender: the defender is beaten (behind his man by
    more than a step), so he keeps him and chases him goal side, sprinting; while he is
    behind, one of those back stays home at the rim (the low man) for the cutter."""
    from rogue_ball.sim.transition import get_back, protect_spot, running_back

    state = run(breaking(BreakDefense.NORMAL), 20)
    rim, ball = state.basket, ball_position(state)
    toward = 1.0 if rim.x > ball.x else -1.0
    out = abs(ball.x - rim.x)
    holder = state.ball.holder
    others = [m.id for m in state.team(Team.AWAY) if m.id != holder]
    matched = {f"home-{i}": man for i, man in enumerate([holder, *others], start=1)}
    at = {f"home-{i}": court.Point(rim.x - toward * (out - 6.0), rim.y + 8.0 * i - 24.0)
          for i in range(1, 6)}  # all five back of the ball, each on a man
    at.update({man: court.Point(rim.x - toward * out, rim.y + 8.0 * i - 24.0)
               for i, man in enumerate(others, start=2)})  # their men level with the ball
    d = "home-3"
    at[d] = court.Point(rim.x - toward * (out - 8.0), rim.y)
    at[matched[d]] = court.Point(rim.x - toward * 8.0, rim.y + 4.0)  # his man, deep
    state = replace(state, players=tuple(
        replace(p, position=at.get(p.id, p.position), assignment=matched.get(p.id, p.assignment))
        for p in state.players))
    d = state.player(d)
    after = get_back(state)
    beaten = after.player(d.id)
    man = after.player(matched[d.id])
    assert beaten.assignment == man.id and running_back(after, beaten)
    assert beaten.target.distance_to(rim) < man.position.distance_to(rim)  # goal side of him
    home = [p for p in after.team(Team.HOME)
            if p.id != d.id and p.target == protect_spot(rim, ball_position(after))]
    assert len(home) == 1


def test_the_rebounder_who_throws_the_outlet_runs_up_the_floor():
    """User log assists02.jsonl, 2026-12-26: the user's rebounder threw the outlet where he
    caught the board and stood there 4-6 s, till a play sent him (the computer's rebounder
    dribbles first, so his target was already up the floor). After the pass he trails the
    play to his alignment spot."""
    state = run(defensive_board("away-5"), 40)
    five = state.player("away-5")
    assert five.target.distance_to(five.position) < 1.0 and not in_frontcourt(state, five)
    state = run(state, 20, [Pass("away-5", "away-1")])
    five = state.player("away-5")
    assert state.transition and five.target == spot_for(state, five)


def test_the_1_who_rebounds_and_gives_it_up_runs_up_too():
    """(Spec change, 2026-12-28, feature/pace-and-sprint: the pass goes at 50 ticks, was
    40. The 2 runs up at his run, not his pace, and at 40 ticks the 40 ft/s pass reaches
    him short of half court; a man holding it in the backcourt calls the 1 back to the
    outlet spot, `wants_outlet`. Thrown later, he catches it past half court.)"""
    state = run(defensive_board("away-1"), 50)
    state = run(state, 20, [Pass("away-1", "away-2")])
    one = state.player("away-1")
    assert state.transition and one.target == spot_for(state, one)


@pytest.mark.parametrize("rim", [court.LEFT_RIM, court.RIGHT_RIM])
@pytest.mark.parametrize("side_y", [10.0, 40.0])
def test_the_corner_lane_is_behind_the_corner_three_line(rim, side_y):
    assert court.is_three_point(corner_lane(rim, side_y), rim)
