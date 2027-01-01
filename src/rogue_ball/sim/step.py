"""The simulation step: state + commands -> next state + events."""

import logging
import random
from collections.abc import Sequence
from dataclasses import dataclass

from rogue_ball.fastcopy import replace
from rogue_ball.sim.assists import track_assists
from rogue_ball.sim.bounds import call_the_lines
from rogue_ball.sim.boxout import box_out
from rogue_ball.sim.breaks import apply_pace_call, fill_lanes, outlet_targets, run_up
from rogue_ball.sim.chase import chase_screens
from rogue_ball.sim.closeout import read_closeouts
from rogue_ball.sim.commands import (
    CallPlay,
    CallTimeout,
    ComeOff,
    Command,
    Cut,
    Drive,
    FlipScreen,
    HandOff,
    Pass,
    PostMove,
    PostUp,
    PullBack,
    Relocate,
    SetAlignment,
    SetBreakDefense,
    SetCoverage,
    SetDefense,
    SetDeny,
    SetDouble,
    SetFoul,
    SetGlass,
    SetHandlers,
    SetHelp,
    SetInbounder,
    SetMatchup,
    SetPace,
    SetPickup,
    SetPressure,
    Shoot,
    ShotFake,
    Steer,
)
from rogue_ball.sim.common_fouls import (
    apply_foul_call,
    chase_to_foul,
    commit_foul,
    count_team_fouls,
)
from rogue_ball.sim.contact import separate
from rogue_ball.sim.contact_fouls import body_fouls
from rogue_ball.sim.defense import (
    apply_coverage_call,
    apply_defense_call,
    apply_deny_call,
    apply_pressure_call,
    switch_on_screens,
    update_defense_targets,
)
from rogue_ball.sim.dribble import start_dribble
from rogue_ball.sim.driving import launch_cut, launch_drive, launch_pull_back, launch_steer
from rogue_ball.sim.events import CommandRejected, Event
from rogue_ball.sim.facing import update_facing
from rogue_ball.sim.fake import shot_fake
from rogue_ball.sim.fouls import line_up, resolve_free_throws
from rogue_ball.sim.gather import gather_shot, ready_up, release
from rogue_ball.sim.glass import apply_glass_call, send_to_glass
from rogue_ball.sim.handlers import apply_handlers_call
from rogue_ball.sim.handoff import approach, exchange, keep_it, release_givers, request_handoff
from rogue_ball.sim.help import apply_help_call, help_the_ball, zone_backfill
from rogue_ball.sim.hips import update_hips
from rogue_ball.sim.inbound import apply_inbound_call, inbound_targets, resolve_inbound, throw_in
from rogue_ball.sim.lanes import chase_lane, jump_lane, resolve_steal, throw
from rogue_ball.sim.load import load_the_roll
from rogue_ball.sim.lowman import low_man_help, rotate_low_man, sink_low_man
from rogue_ball.sim.matchups import apply_matchup_call
from rogue_ball.sim.movement import update_movement
from rogue_ball.sim.nail import nail_help
from rogue_ball.sim.offscreens import launch_come_off
from rogue_ball.sim.onball import duel
from rogue_ball.sim.passing import meet_the_ball, resolve_flight
from rogue_ball.sim.periods import run_game_clock
from rogue_ball.sim.pickup import apply_pickup_call
from rogue_ball.sim.playrunner import advance_play, apply_play_call
from rogue_ball.sim.possession import apply_alignment_call
from rogue_ball.sim.post import (
    apply_post_move,
    apply_post_up,
    back_down,
    post_duel,
    read_spin,
    seal,
    spun,
    update_posts,
)
from rogue_ball.sim.rebounding import crash_boards, resolve_rebound
from rogue_ball.sim.referees import move_crew
from rogue_ball.sim.relocate import launch_relocate
from rogue_ball.sim.screens import catch_on_screens, flip_screen, set_screens
from rogue_ball.sim.shooting import resolve_shot
from rogue_ball.sim.shot_clock import run_shot_clock
from rogue_ball.sim.spacing import keep_spacing
from rogue_ball.sim.stall import count_stall
from rogue_ball.sim.stance import set_lead
from rogue_ball.sim.state import BallOut, GameState
from rogue_ball.sim.swaps import swap_back
from rogue_ball.sim.three_seconds import (
    clear_the_lane,
    clear_the_paint,
    run_defensive_three_seconds,
    run_three_seconds,
)
from rogue_ball.sim.timeouts import apply_timeout_call
from rogue_ball.sim.transition import apply_break_call, get_back, press_break
from rogue_ball.sim.trap import apply_double_call, trap_the_ball
from rogue_ball.sim.vision import update_memory

TICK_HZ = 20
DT = 1.0 / TICK_HZ

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StepResult:
    state: GameState
    events: tuple[Event, ...]


def step(state: GameState, commands: Sequence[Command], rng: random.Random) -> StepResult:
    """Advance one tick. Pure apart from consuming `rng`.

    Order: tick advances, commands apply at the new tick (a timeout stops play,
    sim/timeouts.py; a pass may be read by a defender; a shot fake may sell the man closing out), a gathered shot goes up, steals, on-ball duels (contain, strip, beaten, pickup; a trap duel when trapped), passes and shots resolve, a waiting hand-off is made (a catch is shot-ready or not), free throws are shot (sim/fouls.py), a loose ball is rebounded, a dead ball is picked up or thrown in, the called play takes its next step, hand-off runners steer at the ball and free-lance givers leave their screens, free offensive players re-align to the open spots, men long in the lane step out of it,
    defenders refresh what they see, screens set, defenders switch them (if that is
    the call), screens catch the rest, defenders pick
    targets (in transition they get back first, or press the break; in man the low men sit in the paint and, if nobody can reach the rim in time, the weak side's nearest man sinks to it; a trap sends a second defender at the ball and a tag behind it; a loose drive draws help and a rotation; men long in the lane clear the paint; an inbounder fetches a dead ball and steps out; the 1 releases for the outlet; on a push the runners fill their lanes; a lane jumper chases, a pass's receiver goes to meet it, the shooting team crashes or gets back, crashers go
    for a loose ball and the defense boxes them out; a man called to foul runs at the holder; at free throws everyone lines the lane), a holder headed somewhere starts his dribble (sim/dribble.py), the ball's guard sets his lead foot (sim/stance.py), players move, opponents in contact are pushed apart, the holder's contacts are judged (a charge, a block: sim/contact_fouls.py), the referees run to their spots (sim/referees.py),
    a holder on or over a line, or back in the backcourt, turns it over (sim/bounds.py), a called
    foul is committed once in reach (sim/common_fouls.py), players turn, the shot clock runs (sim/shot_clock.py), the three-second counts
    run (sim/three_seconds.py), the offense's and then the defense's, the tick's fouls are charged to the team, and the period's clock
    runs, stopped by any whistle this tick (sim/periods.py). Last, the tick's
    events are read for assists (sim/assists.py: bookkeeping, no decisions).
    """
    if state.game is not None and state.game.final:
        return StepResult(state, ())  # the game is over
    before = state
    state = replace(state, tick=state.tick + 1)
    events: list[Event] = []
    for cmd in commands:
        state = keep_it(state, cmd)
        if isinstance(cmd, Pass) and isinstance(state.ball, BallOut):
            state, thrown = throw_in(state, cmd, TICK_HZ)
            events.extend(thrown)
            continue
        if isinstance(cmd, Pass):
            state, event = throw(state, cmd, TICK_HZ, rng)
            state, jumped = jump_lane(state, TICK_HZ)
            events.extend([event, *jumped])
            continue
        if isinstance(cmd, Shoot):
            state, shot = gather_shot(state, cmd, rng, TICK_HZ)
            events.extend(shot)
            continue
        if isinstance(cmd, ShotFake):
            state, faked = shot_fake(state, cmd, rng)
            events.extend(faked)
            continue
        if isinstance(cmd, PostMove):
            state, moved = apply_post_move(state, cmd)
            events.extend(moved)
            continue
        if isinstance(cmd, Drive):
            state, event = launch_drive(state, cmd)
        elif isinstance(cmd, PullBack):
            state, event = launch_pull_back(state, cmd)
        elif isinstance(cmd, Steer):
            state, event = launch_steer(state, cmd)
        elif isinstance(cmd, Cut):
            state, event = launch_cut(state, cmd)
        elif isinstance(cmd, ComeOff):
            state, event = launch_come_off(state, cmd)
        elif isinstance(cmd, Relocate):
            state, event = launch_relocate(state, cmd)
        elif isinstance(cmd, SetDefense):
            state, event = apply_defense_call(state, cmd)
        elif isinstance(cmd, SetPressure):
            state, event = apply_pressure_call(state, cmd)
        elif isinstance(cmd, SetCoverage):
            state, event = apply_coverage_call(state, cmd)
        elif isinstance(cmd, SetGlass):
            state, event = apply_glass_call(state, cmd)
        elif isinstance(cmd, SetDouble):
            state, event = apply_double_call(state, cmd)
        elif isinstance(cmd, SetDeny):
            state, event = apply_deny_call(state, cmd)
        elif isinstance(cmd, SetFoul):
            state, event = apply_foul_call(state, cmd)
        elif isinstance(cmd, SetHelp):
            state, event = apply_help_call(state, cmd)
        elif isinstance(cmd, SetBreakDefense):
            state, event = apply_break_call(state, cmd)
        elif isinstance(cmd, SetPace):
            state, event = apply_pace_call(state, cmd)
        elif isinstance(cmd, SetAlignment):
            state, event = apply_alignment_call(state, cmd)
        elif isinstance(cmd, SetInbounder):
            state, event = apply_inbound_call(state, cmd)
        elif isinstance(cmd, SetHandlers):
            state, event = apply_handlers_call(state, cmd)
        elif isinstance(cmd, SetMatchup):
            state, event = apply_matchup_call(state, cmd)
        elif isinstance(cmd, SetPickup):
            state, event = apply_pickup_call(state, cmd)
        elif isinstance(cmd, CallTimeout):
            state, event = apply_timeout_call(state, cmd, TICK_HZ)
        elif isinstance(cmd, CallPlay):
            state, event = apply_play_call(state, cmd)
        elif isinstance(cmd, HandOff):
            state, event = request_handoff(state, cmd)
        elif isinstance(cmd, FlipScreen):
            state, event = flip_screen(state, cmd)
        elif isinstance(cmd, PostUp):
            state, event = apply_post_up(state, cmd)
        else:
            event = CommandRejected(state.tick, repr(cmd), "unsupported command")
        if event is not None:
            events.append(event)
    state, released = release(state, rng, TICK_HZ)
    events.extend(released)
    state = update_posts(state)
    state, steal_events = resolve_steal(state, rng, TICK_HZ)
    events.extend(steal_events)
    state, duel_events = duel(state, rng)
    events.extend(duel_events)
    state, post_events = post_duel(state, rng)
    events.extend(post_events)
    state, post_events = read_spin(state, rng)
    events.extend(post_events)
    for post_phase in (spun, seal):
        state, post_events = post_phase(state)
        events.extend(post_events)
    state, flight_events = resolve_flight(state, TICK_HZ)
    events.extend(flight_events)
    state, handoff_events = exchange(state, rng)
    events.extend(handoff_events)
    state = ready_up(state)
    state, shot_events = resolve_shot(state, rng, TICK_HZ)
    events.extend(shot_events)
    state, free_throw_events = resolve_free_throws(state, rng, TICK_HZ)
    events.extend(free_throw_events)
    state, board_events = resolve_rebound(state, rng)
    events.extend(board_events)
    state, inbound_events = resolve_inbound(state, TICK_HZ)
    events.extend(inbound_events)
    state, play_events = advance_play(state, TICK_HZ)
    events.extend(play_events)
    state = approach(state)
    state = release_givers(state)
    state = keep_spacing(state, rng, TICK_HZ)
    state = clear_the_lane(state, TICK_HZ)
    state = update_memory(state)
    for phase in (set_screens, switch_on_screens, catch_on_screens):
        state, phase_events = phase(state)
        events.extend(phase_events)
    state, swap_events = swap_back(state, rng, TICK_HZ)
    events.extend(swap_events)
    state, closeout_events = read_closeouts(state, rng)
    events.extend(closeout_events)
    state = update_defense_targets(state)
    state = zone_backfill(state, TICK_HZ)
    state = chase_screens(state, rng)
    state = get_back(state)
    state = press_break(state)
    state, load_events = load_the_roll(state)
    events.extend(load_events)
    state = nail_help(state)
    state = low_man_help(state)
    state = sink_low_man(state)
    state, trap_events = trap_the_ball(state, TICK_HZ)
    events.extend(trap_events)
    state, help_events = help_the_ball(state, TICK_HZ)
    events.extend(help_events)
    state = rotate_low_man(state)
    state = clear_the_paint(state, TICK_HZ)
    state = inbound_targets(state)
    state = outlet_targets(state)
    state = run_up(state)
    state = fill_lanes(state)
    state = chase_lane(state)
    state = meet_the_ball(state, TICK_HZ)
    state = send_to_glass(state)
    state = crash_boards(state)
    state, box_events = box_out(state)
    events.extend(box_events)
    state = chase_to_foul(state)
    state = line_up(state)
    state = start_dribble(state)
    state = set_lead(state)
    state = update_hips(state, DT)
    moved = back_down(update_movement(state, DT), DT)
    state = separate(moved)
    state, body_events = body_fouls(moved, state, rng, TICK_HZ)
    events.extend(body_events)
    state = move_crew(state, TICK_HZ)
    state, line_events = call_the_lines(state, TICK_HZ)
    events.extend(line_events)
    state, foul_events = commit_foul(state, TICK_HZ)
    events.extend(foul_events)
    state = update_facing(state, DT)
    state = count_stall(state)
    state, clock_events = run_shot_clock(before, state, TICK_HZ)
    events.extend(clock_events)
    state, lane_events = run_three_seconds(state, rng, TICK_HZ)
    events.extend(lane_events)
    state, paint_events = run_defensive_three_seconds(state, rng, TICK_HZ)
    events.extend(paint_events)
    state = count_team_fouls(state, events, TICK_HZ)
    state, period_events = run_game_clock(state, events, TICK_HZ)
    events.extend(period_events)
    state, events = track_assists(state, events, TICK_HZ)
    for e in events:
        log.debug("%s", e)
    return StepResult(state, tuple(events))
