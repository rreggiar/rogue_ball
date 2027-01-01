"""Placeholder AI: issues the same commands a human does.

Offense is layered: the coach's calls (handlers, play, alignment) bound what the holder
may do, and within them he picks by value (`holder_options`, `choose`). On a fixed cadence
each thing he could do is priced in expected points: his shot (`shot_value`: zone, his
rating for it, contest, facing), his drive (`drive_value`: the duels against the nearest
defender, `onball.duel_odds`), a pass (the receiver's look squared up where he will catch it, or the possession
going on), or holding (`rest_value`, falling as the shot clock runs). A handler may hold
and drive; anyone else plays off the catch: he shoots, drives only a closeout, or moves it
on, back to a handler at no cost. He picks by softmax, sharper the more aware he is, and
leaves out any lane a defender would read unless he misreads (`MISREAD_CHANCE`). Picked up
or trapped, he decides fast and must move it: the same read, shoot or pass, no holding or
driving.
Off the cadence, a backcourt holder in transition throws the outlet as soon as the
primary handler is within `OUTLET_READY` of the outlet spot and nobody would read the
pass; until then he holds for it, and throws ahead only for a look. With numbers in
the break (more attackers than defenders ahead of the ball, `breaks.numbers`) he decides
every NUMBERS_EVERY ticks instead and attacks (`attack`): he shoots only a look worth
more than keeping going (his drive, or the ball ahead to a runner), as his awareness
judges it; otherwise the ball goes ahead or he takes it at the rim.
`OffensiveCoach` calls a random play on a `play_rate` share of possessions, once the ball
has been brought up; the passing
and shooting above carry on while it runs. It opens with a glass call (crash or get back)
by `glass_weights`, leaned to crash by the team's rebounding and motor, and keeps it until
it fails (`failing`).
Defense: `DefensiveCoach` opens with a scheme, a pressure, a screen coverage, a break
defense and help, and keeps them until it has a reason to change one. The break call
leans to the press when its defender who would pick up the ball wins the on-ball duel
against the man who would handle it, and to get back when the other team pushes.
`StyleCoach` opens with the team's alignment and pace from its roster, and keeps them until
they fail: each alignment is weighted by what it is worth to the roster in points (the set's
measured spacing, and a little for how well the players fit its spots: shooters beyond the
arc, finishers and rebounders inside), the push by the team's motor and speed.
Every coach commits: a call changes only for a reason, never on a fresh draw.
Off the ball (`off_ball`), a man whose defender has lost sight of him back-cuts; one
coming off an off-ball screen reads his man (`off_screen_reads`).
A teammate running at the holder for a dribble hand-off (sim/handoff.py) is a moment; the
holder prices handing it to him (`handoff_value`) against keeping it, and once he has
called it he is committed until it is made or the runner has gone by.
`Computer` is everything one team decides: both coaches and the on-ball play. The headless
runner gives one to each team; the app gives one to the user's opponent only.
"""

import logging
import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field, fields
from enum import StrEnum
from itertools import pairwise

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim import endgame
from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.bounds import has_frontcourt, in_backcourt
from rogue_ball.sim.breaks import (
    numbers,
    outlet_man,
    outlet_spot,
    pushing,
    sprint_multiple,
    wants_outlet,
)
from rogue_ball.sim.carrying import Carry
from rogue_ball.sim.closeout import read_by
from rogue_ball.sim.commands import (
    CallPlay,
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
)
from rogue_ball.sim.contact import separate
from rogue_ball.sim.defense import (
    GUARD_DISTANCE,
    chop,
    defender_pressure,
    man_target,
    update_defense_targets,
)
from rogue_ball.sim.dribble import footwork, start_dribble
from rogue_ball.sim.driving import (
    CUT_STOP,
    DRIVE_STOP,
    PULL_BACK,
    drive_target,
    first_step,
    launch_drive,
    path_end,
    pull_back_target,
    short_of,
)
from rogue_ball.sim.events import BeatenOnBall, CoachRead, DriveStarted
from rogue_ball.sim.facing import turn_toward, update_facing
from rogue_ball.sim.fake import FAKE_TICKS, bite_odds, fakeable
from rogue_ball.sim.fouls import carom_odds, expected_points
from rogue_ball.sim.gait import RECOVER_FROM, effort, run_share, run_speed, sprint_speed
from rogue_ball.sim.gather import (
    expected_gather,
    gathering_left,
    in_stride,
    release_seconds,
    set_seconds,
    step_out_seconds,
    step_out_spot,
    stride_spot,
)
from rogue_ball.sim.handlers import primary, secondary
from rogue_ball.sim.handoff import TAKE, bobble_chance, corner
from rogue_ball.sim.hands import jump_reach
from rogue_ball.sim.help import beaten, driver, help_the_ball, reaction_ticks, zone_backfill
from rogue_ball.sim.hips import update_hips
from rogue_ball.sim.inbound import autopilot_throw
from rogue_ball.sim.lanes import around, lane_risk, read_lane, steal_chance
from rogue_ball.sim.lowman import low_man_help, rotate_low_man, sink_low_man
from rogue_ball.sim.movement import (
    PASS_THROUGH,
    bursting,
    gait_shares,
    in_duel,
    passed,
    rim_run,
    steer,
    update_movement,
)
from rogue_ball.sim.nail import nail_help
from rogue_ball.sim.offscreens import READS, past_hip, read_spot
from rogue_ball.sim.onball import (
    BASE_STRIP,
    DRIVE_BEAT,
    DUEL_TICKS,
    ON_THE_MOVE,
    ball_in_reach,
    drive_beat,
    duel_odds,
    hip_beat,
    retreating,
    stand_risk,
    trap_odds,
    trap_pair,
)
from rogue_ball.sim.pass_types import PassType
from rogue_ball.sim.passing import (
    at_the_rim,
    catch_reach,
    flight_ticks,
    launch_pass,
    lead_spot,
    pass_seconds,
    run_spot,
    thrown_as,
    thrown_sd,
    usual_pass,
)
from rogue_ball.sim.periods import game_seconds_left
from rogue_ball.sim.playrunner import RUB_OFF
from rogue_ball.sim.plays import Play, load_playbook
from rogue_ball.sim.possession import in_frontcourt, settled
from rogue_ball.sim.post import (
    back_down_give,
    back_down_pace,
    can_post,
    drop_beat,
    post_defender,
    post_spot,
)
from rogue_ball.sim.profile import AVERAGE, Profile, tilt
from rogue_ball.sim.relocate import relocation_spot
from rogue_ball.sim.screens import (
    ball_screen,
    catches,
    facing,
    guarding,
    hold_ticks,
    iced,
    set_ball_screen,
    warned,
)
from rogue_ball.sim.setup import spot_from_rim
from rogue_ball.sim.shooting import (
    BLOCK_K,
    DEEP_THREE_FROM,
    OPEN_THREE,
    open_two,
    shot_launched,
    shot_odds,
    skill_factor,
)
from rogue_ball.sim.shot_clock import SHOT_CLOCK_SECONDS, remaining
from rogue_ball.sim.stall import harried
from rogue_ball.sim.stance import set_lead
from rogue_ball.sim.state import (
    PULL_UP_INSIDE,
    BallHeld,
    BallInFlight,
    BallLoose,
    BallOut,
    BreakDefense,
    Coverage,
    GameState,
    Glass,
    Help,
    Helping,
    Pace,
    Pickup,
    Player,
    Pressure,
    Scheme,
    Team,
)
from rogue_ball.sim.step import DT, TICK_HZ
from rogue_ball.sim.three_seconds import clear_after, lane_seconds
from rogue_ball.sim.timeout_coach import TimeoutCoach
from rogue_ball.sim.transition import ball_man, driving_at_rim, get_back
from rogue_ball.sim.vision import plays_man, update_memory

log = logging.getLogger(__name__)

DECISION_EVERY = 30  # ticks
MISREAD_CHANCE = 0.15  # an average reader's chance, per decision, to see every lane as open
OUTLET_READY = 3.0  # feet from the outlet spot: the 1 is there to take it
SHOT_PAR = 0.9  # expected points: a look worth this is a good one on the break
PASS_K = 2.0  # pressed or on the break: how sharply a receiver's shot value draws the pass
REST_PAR = 1.19  # expected points of a live half-court possession with the clock not yet late (measured)
LATE_CLOCK = 14.0  # shot-clock seconds: from here the possession's worth runs down (measured)
CLOCK_PAR = 0.5  # ... to this with the clock out (measured: 0.53 holding inside 4 s)
MISS_VALUE = {  # expected points of a miss by the shooting team's glass call: the putback and
    Glass.CRASH: 0.17,  # what follows (measured: 64 games a call, both teams held on it;
    Glass.BALANCE: 0.17,  # offensive rebound rate 0.15, 0.15, 0.11)
    Glass.BACK: 0.11,
}
RESET_COST = 0.05  # a catch with no look has to go back to a handler (measured)
# A pass the passer reads as safe is still lost (stolen off its line, or past the receiver
# and recovered by the defense) this often per foot of its placement error (sd,
# passing.placement_sd). Measured 2026-12-28, 5,903 such passes in 48 computer games on
# main: mean sd 0.79 ft, 1.74% lost; by length 0.8% under 15 ft to 3.0% at 25-35 ft, and by
# passing 2.5% under .5 to 0.6% from .7. Since 2026-12-29 it prices the steal alone, the
# misses on their own (`miss_odds`, MISS_LOST): re-measured then (96 games on main 124a535,
# 13,351 passes, every lane thrown, misread or not), 0.024 stolen a foot of sd.
PASS_LOSS = 0.022
# A pass that comes down beyond the receiver is a loose ball: the defense comes up with it
# this often (measured 2026-12-29, same games: 84 of 186 misses), else the offense does.
MISS_LOST = 0.45
MISS_SPREAD = 2.0  # sd out: the spokes `miss_odds` reads the throw's error at (degree-5 rule)
SCREEN_EDGE = 0.1  # expected points holding for a ball screen adds (fit: flat 1.21 xP a trip at 0 to 0.25)
CLEAR_EDGE = SCREEN_EDGE  # placeholder: holding while the floor clears for his isolation
CUT_EDGE = SCREEN_EDGE  # placeholder: holding while his cutter comes off an off-ball screen
CLEARED = 3.0  # feet from his spot: a man in an isolation's clear-out has got there
DRIVE_DUELS = 2.0  # on-ball duels in one drive, for its odds (measured: a third of drives beat a man)
CLOSEOUT_GAP = 6.0  # feet: a non-handler drives only past a defender this far off him
READ_TEMP = 0.03  # softmax temperature in expected points, an average reader (0.1 cost 0.06 a trip)
READ_K = 1.0  # awareness sharpens the read: temperature / tilt(awareness, READ_K)
DECIDE_TIME = 0.3  # placeholder seconds: choosing what to do, on top of noticing (`Reader`)
DRIVE_FROM = 6.0  # feet from the rim: nearer than this there is no drive (or post move) left
# Keeping a loose drive going: realized xP of the trip ~ LOOSE_BASE + LOOSE_SLOPE x the
# estimated look at its end (`loose_drive_value`). Fit 2027-01-01 by least squares to the trip's
# xP from the hold on (scratchpad loosefit/): half-court holds while driving at the rim past his
# man, 128 computer games a round on fix/refit-duel ac94ae2. The old 0.984 / 0.133 priced 1.176
# against 1.351 realized (se .013). Refit in rounds (1.050 / .208, 1.141 / .183, 1.220 / .122,
# 1.138 / .173): the mean holds at its fixed point, the slope swings by its noise, so the last
# two rounds are pooled (9,270 holds): 1.395 priced against 1.386 (se .007); looks 0.2-2.2
# realize 1.27-1.54 by decile. The drive's end as `drive_value` prices it (the geometry, no
# constants) misses the mean (1.326) and the spread (1.02-1.63 against 1.27-1.54 by its
# decile): the trip re-decides on the way, and the look at the stop barely moves it.
LOOSE_BASE = 1.176
LOOSE_SLOPE = 0.149
NUMBERS_EVERY = 4  # ticks (0.2 s): with numbers in the break the holder decides this often
HURRY_SECONDS = 3.0  # shot clock: with this little left the handler gets up what he has
PATIENCE_K = 1.0  # with numbers, the bar for shooting over keeping going: x0.61 to x1.65 by awareness


def run_offense(state: GameState, rng: random.Random, team: Team,
                every: int = DECISION_EVERY, moment: bool = False,
                since: int | None = None) -> list[Command]:
    """The on-ball play for `team`. The holder decides on the cadence (`every` ticks; given
    `since`, the tick he has read his catch, counted from that read and never before it),
    or at once on a `moment` (`Reader`), when he may also hold to survey."""
    if state.offense is not team:
        return []
    if isinstance(state.ball, BallOut):
        throw = autopilot_throw(state, TICK_HZ)
        return [] if throw is None else [throw]
    if not isinstance(state.ball, BallHeld):
        return []
    if state.ball.shot_at is not None:
        return []  # he is gathering to shoot: committed
    if state.ball.handoff_to is not None:
        return []  # he has called a hand-off: committed
    if state.ball.faked_at is not None and state.tick < state.ball.faked_at + FAKE_TICKS:
        return []  # the ball is up on his fake
    holder = state.player(state.ball.holder)
    outlet = _outlet(state, holder.id)
    if outlet is not None:
        return [outlet]
    patient = endgame.running_out(state, team, TICK_HZ)  # the clock is his: no shot now
    if numbers_up(state) and not patient:
        return attack(state, rng, holder) if state.tick % NUMBERS_EVERY == 0 else []
    # down three inside the arc, his heave would be a two: he hunts a three instead
    hunting = (endgame.needs_three(state, team, TICK_HZ)
               and not court.is_three_point(holder.position, state.basket))
    # from behind the board, a reverse
    if _hurried(state) and in_frontcourt(state, holder) and not patient and not hunting:
        return [Shoot(holder.id)] if state.tick % NUMBERS_EVERY == 0 else []
    pressed = (state.ball.picked_up or trap_pair(state) is not None
               or lane_seconds(state, holder, TICK_HZ) >= clear_after(holder))
    held = state.tick - (since or 0)
    quick = pressed or (hunting and _hurried(state))
    if not moment and held < (-round(DECIDE_TIME * TICK_HZ) if pressed else 0):
        return []  # nobody acts before he has read the catch (`Reader.read_at`); pressed, the
        # choice (move it) was made before it, so he moves it once he has noticed the catch
    if not moment and (state.tick % NUMBERS_EVERY if quick else held % every):
        return []  # a dead dribble, or a trapped one, has to be moved on quickly
    options = endgame.adjust(state, holder, holder_options(
        state, holder, rng, surveying=moment and not pressed), TICK_HZ)
    horizon = endgame.holding_for(state, team, TICK_HZ)
    if horizon is not None:
        options = _hold_out(state, holder, options, horizon)
    if hunting:
        if _stepping_back(state, holder):
            return []  # his step-back to the arc: committed
        options = _hunt_three(state, holder, options)
    if pressed:  # he has to move it (dead dribble, trap, his three seconds): shoot or pass
        options = {o: v for o, v in options.items() if isinstance(o, Shoot | Pass)}
        if not options:  # every lane read: he throws it somewhere (not back over half court)
            mates = [p.id for p in state.team(team) if p.id != holder.id
                     and not _over_half_court(state, holder, p)]
            mates = mates or [p.id for p in state.team(team) if p.id != holder.id]
            return [Pass(holder.id, rng.choice(mates))]
    choice = choose(options, holder.profile.awareness, rng)
    return [] if choice is None else [choice]


def off_ball(state: GameState, team: Team) -> list[Command]:
    """Off-ball reads, as the user's `Cut`, in a settled half court. A man whose defender
    (in man) has lost sight of him for his own reaction time back-cuts, if the look at the
    rim beats his squared-up look where he stands, and the paint is his to cut into: no
    teammate in it or heading for the rim (`_paint_taken`). Screeners, rollers, cutters
    and a running play's cast are left to what they are doing. A man whose defender has
    gone to help on a drive relocates behind the help (`relocation`), paint taken or not."""
    if state.offense is not team or not isinstance(state.ball, BallHeld) or state.transition:
        return []
    moved = relocation(state, team)
    if moved is not None:
        return [moved]
    if _paint_taken(state, team):
        return []
    cast = state.play.cast if state.play is not None else ()
    cuts: list[Command] = []
    for mate in state.team(team):
        if (mate.id == state.ball.holder or mate.id in cast or mate.screen_for or mate.rolling
                or mate.posting
                or mate.target.distance_to(state.basket) <= CUT_STOP + 0.5
                or not in_frontcourt(state, mate)):
            continue
        man = next((d for d in state.team(team.opponent)
                    if d.assignment == mate.id and plays_man(state, d)), None)
        if man is None or man.unseen_ticks != reaction_ticks(mate, TICK_HZ):
            continue
        rim = drive_target(mate.position, state.basket, CUT_STOP)
        if value_at(state, mate.id, rim) > shot_value(state, mate.id, squared=True):
            log.debug("tick %d %s back-cuts: %s lost him", state.tick, mate.id, man.id)
            return [Cut(mate.id)]  # one at a time: his cut takes the paint
    return cuts


def relocation(state: GameState, team: Team) -> Relocate | None:
    """The man the helper left relocates behind him (sim/relocate.py) once he reads the
    help: his own reaction time after it."""
    h = state.helping
    if h is None or h.helper is None:
        return None
    man = state.player(h.helper).assignment
    if man is None or state.player(man).team is not team:
        return None
    mate = state.player(man)
    if state.tick - h.helped_at != reaction_ticks(mate, TICK_HZ) \
            or relocation_spot(state, mate, state.player(state.ball.holder)) is None:
        return None
    log.debug("tick %d %s reads the help and relocates", state.tick, mate.id)
    return Relocate(mate.id)


# Feet from his screener: a cutter reads his man as he gets this near, at the screen: as near
# as the play counts him come off it (sim/playrunner.py RUB_OFF). It was 3.0, a knife edge:
# with screeners on time (feature/pace-intention, 2026-12-31) the pin-down's cutter rubbed
# past his screener at 3.26 ft, 1.2 ft of daylight between the bodies, and never read it.
READ_AT = RUB_OFF
CUTTER_LANDS = (25.0, 50.0)  # feet from the rim, degrees off the baseline line: where a pin-down frees him
STAGGER_STEP = 3.0  # feet farther from the rim: a screen past another is the later one


def off_screen_reads(state: GameState, team: Team, rng: random.Random) -> list[Command]:
    """The cutter's read off an off-ball screen (sim/offscreens.py), as the user's
    `ComeOff`: once he is within READ_AT of one of the last screens set for him
    (no other is STAGGER_STEP farther out: the top of a stagger, either block of a
    floppy), and has not yet read it (`came_off`), he prices coming off that one each
    way (`read_values`) and picks by softmax, sharper the more aware he is. Before that, the play runs him. Which block a floppy
    cutter takes is the play's (its `use_screen ... off`), or the user's."""
    if state.offense is not team or not isinstance(state.ball, BallHeld):
        return []
    for cutter in state.team(team):
        screeners = [p for p in state.team(team) if p.screen_for == cutter.id
                     and p.screen_set and p.screen_at is not None]
        if cutter.id == state.ball.holder or not screeners:
            continue
        out = max(s.position.distance_to(state.basket) for s in screeners)
        last = [s for s in screeners
                if s.position.distance_to(state.basket) > out - STAGGER_STEP]
        at = next((s for s in last if cutter.came_off != s.id
                   and cutter.position.distance_to(s.position) <= READ_AT), None)
        if at is None:
            continue
        values = read_values(state, cutter, at)
        temp = READ_TEMP / tilt(cutter.profile.awareness, READ_K)
        pick = _softmax(values, temp, rng)
        log.debug("tick %d %s reads off the screen: %s", state.tick, cutter.id,
                  {repr(o): round(v, 3) for o, v in values.items()})
        return [pick]
    return []


def read_values(state: GameState, cutter: Player, screener: Player) -> dict[Command, float]:
    """Each read off `screener`, priced as his squared-up look where it takes him, against
    his man as he sees him (`chased_to`). The back-cut only with the paint clear
    (`_paint_taken`): a cut into a crowd brings another defender."""
    options: dict[Command, float] = {}
    hip = past_hip(cutter, screener)
    crowded = _paint_taken(state, cutter.team)
    for read in READS:
        if read == "back" and crowded:
            continue
        spot = read_spot(state, screener, read)
        route = [cutter.position, spot] if read in ("curl", "back") else [
            cutter.position, hip, spot]
        options[ComeOff(cutter.id, read, screener.id)] = chased_to(
            state, cutter, route, screener)
    return options


LEAN = 0.3  # seconds of his run a chaser is carried on before he can turn, as the cutter reads it
ON_HEELS = 6.0  # feet: a chaser this near behind a cutter, running his way, trails his route


def chased_to(state: GameState, cutter: Player, route: list[Point],
              screener: Player | None = None) -> float:
    """His squared-up look at the end of `route`, run at his top speed, then the pass
    there from the holder, with his man where the cutter sees him getting by then
    (`chaser_at`), the help where it is; nothing if a defender would jump the pass
    there (`lane_risk`)."""
    spot = route[-1]
    run = sum(a.distance_to(b) for a, b in pairwise(route))
    holder = state.player(state.ball.holder)
    time = run / cutter.max_speed + pass_seconds(holder, holder.position.distance_to(spot))
    man = next((d for d in state.team(cutter.team.opponent) if d.assignment == cutter.id),
               None)
    moved = replace(cutter, position=spot)
    players = [moved if p.id == cutter.id else p for p in state.players]
    if man is not None:
        at = chaser_at(state, man, route, time, screener)
        closed = replace(man, position=at, target=at, velocity=Point(0.0, 0.0))
        players = [closed if p.id == man.id else p for p in players]
    there = replace(state, players=tuple(players))
    if lane_risk(there, holder.id, cutter.id, TICK_HZ) is not None:
        return 0.0  # a defender would jump the pass there
    return value_at(there, cutter.id, spot)


def chaser_at(state: GameState, man: Player, route: list[Point], time: float,
              screener: Player | None) -> Point:
    """Where a cutter running `route` reads his man getting in `time` seconds, from what
    he sees, not his ratings. From where his lean carries him (LEAN seconds of his run):
    on the cutter's heels (`on_heels`) on a read that keeps going his way, he follows
    the route; otherwise he runs straight at goal side of its end (GUARD_DISTANCE toward
    the rim). If the screen catches him on that path as the sim would (`screens.catches`:
    its wall on his run, round it if he sees or knows of it), it holds him (`hold_ticks`,
    as it would an average defender his size, warned of it as the sim would warn him:
    `screens.warned`); he loses any time he is still stuck on it now. Priced as if
    every screen on his path caught him, off-ball reads held 10-15 ticks against 1.6-2.9
    (user, 2027-01-01: price the catch)."""
    start = Point(man.position.x + man.velocity.x * LEAN, man.position.y + man.velocity.y * LEAN)
    spot = route[-1]
    a = spot.angle_to(state.basket)
    goal = Point(spot.x + GUARD_DISTANCE * math.cos(a), spot.y + GUARD_DISTANCE * math.sin(a))
    ahead = Point(route[1].x - route[0].x, route[1].y - route[0].y)
    path = ([start, *route[:-1], goal] if on_heels(man, route[0], ahead)
            else [start, goal])
    held = max(0, man.held_until - state.tick) / TICK_HZ
    if screener is not None and catches(state, man, screener, path):
        unread = replace(man, profile=Profile())  # his body he sees; his craft he does not
        held = max(held, hold_ticks(unread, screener, warned(state, man, screener)) / TICK_HZ)
    covered = _reach(man, max(0.0, time - held - LEAN))
    for p, q in pairwise(path):
        leg = p.distance_to(q)
        if covered < leg:
            frac = covered / leg
            return Point(p.x + (q.x - p.x) * frac, p.y + (q.y - p.y) * frac)
        covered -= leg
    return goal


def _reach(player: Player, seconds: float) -> float:
    """Feet `player` covers in `seconds` from rest, speeding up then braking to a stop
    (sim/lanes.py `travel_ticks`, turned round)."""
    a, v = player.acceleration, player.max_speed
    if seconds <= 2 * v / a:  # never reaches top speed
        return a * seconds * seconds / 4
    return v * (seconds - v / a)


def on_heels(man: Player, cutter_at: Point, ahead: Point) -> bool:
    """`man` is within ON_HEELS behind a cutter at `cutter_at`, running his way: `ahead`
    is the way the cutter's read takes him from there."""
    gap = man.position.distance_to(cutter_at)
    norm = math.hypot(ahead.x, ahead.y)
    if gap > ON_HEELS or norm == 0:
        return False
    behind = ((cutter_at.x - man.position.x) * ahead.x
              + (cutter_at.y - man.position.y) * ahead.y) / norm
    moving = (man.velocity.x * ahead.x + man.velocity.y * ahead.y) / norm
    return behind > 0 and moving >= 0


def _paint_taken(state: GameState, team: Team) -> bool:
    """A teammate is in the paint, or on his way to the rim (cutting, rolling): a cut
    there would only bring another defender into the crowd."""
    return any(court.in_paint(p.position, state.basket) or p.rolling or p.target.distance_to(state.basket) <= CUT_STOP + 0.5
               for p in state.team(team))


def clock_left(state: GameState) -> float | None:
    """Seconds the possession has to get a shot up: the shot clock or, if it runs out
    first, the game clock (None while neither runs)."""
    clocks = [c for c in (remaining(state, TICK_HZ), game_seconds_left(state, TICK_HZ))
              if c is not None]
    return min(clocks, default=None)


def rest_value(state: GameState) -> float:
    """Expected points of keeping the possession alive: REST_PAR until LATE_CLOCK, then down
    in a straight line to CLOCK_PAR as the clock (`clock_left`) runs out (computer vs
    computer, the realized worth of holding is flat until about 10 s left)."""
    left = clock_left(state)
    if left is None:
        return REST_PAR
    return CLOCK_PAR + (REST_PAR - CLOCK_PAR) * min(1.0, left / LATE_CLOCK)


def on_a_drive(state: GameState, holder: Player) -> bool:
    """The holder is on his way to the rim (`driving_at_rim`), or on a drive's first leg:
    by his man's shoulder or off a screener's hip, the drive's stop next on his route
    (sim/driving.py `launch_drive`; computer games seed 2, tick 2302: a pick and pop called
    on that leg was spent as a reject within a second)."""
    rim = state.basket
    return driving_at_rim(state) or any(p.distance_to(rim) <= DRIVE_STOP + 0.5
                                        for p in holder.route)


def screened_for(state: GameState, holder: Player) -> bool:
    """A teammate is on his way to screen for the holder (not yet set): holding it, for
    the screen to get to him, is running the play."""
    return any(p.screen_for == holder.id and not p.screen_set for p in state.team(holder.team))


def handed_it(state: GameState, holder: Player) -> bool:
    """He has just taken a hand-off and its giver still screens for him: he comes off it
    with his dribble live, as a handler does off a ball screen."""
    return any(p.handed_off and p.screen_for == holder.id for p in state.team(holder.team))


def clearing_for(state: GameState, holder: Player) -> bool:
    """A running play waits on the holder's attack (an isolation) and he or a teammate is
    not yet on his spot: holding it lets the floor clear."""
    running = state.play
    if running is None or running.cast[0] != holder.id:
        return False
    trigger = running.play.steps[running.index].trigger
    if trigger.kind != "attack" or running.cast[trigger.by - 1] != holder.id:
        return False
    return any(p.position.distance_to(p.target) > CLEARED
               for p in state.players if p.id in running.cast)


def cutting_for(state: GameState, holder: Player) -> bool:
    """A running off-ball play has the holder in role 1, its passer, and its cutter has not
    yet been sent off his screen (the play's last `use_screen` step is still to fire):
    holding it, for the man the play frees, is running the play. Without it the handler
    acted a mean 0.9 s after the call, before the cut in 94 of 125 pin-downs, floppies and
    staggers, and hit the cutter off it once (computer games, 24 seeds, 2026-12-28)."""
    running = state.play
    if running is None or running.cast[0] != holder.id or not running.play.cutter_roles:
        return False
    cuts = [i for i, step in enumerate(running.play.steps)
            if any(a.do == "use_screen" and a.role in running.play.cutter_roles
                   for a in step.actions)]
    return running.index <= cuts[-1]


def holder_options(state: GameState, holder: Player, rng: random.Random,
                   surveying: bool = False) -> dict[Command | None, float]:
    """What each thing the holder could do is worth, in expected points, as the user's
    commands (None: hold it, the play running on). Within the handlers call: a handler
    creates, so he may hold and may always drive, as may a man who has just taken a hand-off
    (`handed_it`); anyone else plays off the catch: he
    shoots, drives only past a defender closing out (CLOSEOUT_GAP), or moves it on.

    - shoot (frontcourt, not behind the backboard): `shot_value`; still gathering off a catch, turned as far toward the
      rim as the gather lets him (`turned`: the heading he releases with), or, caught going at
      the rim, from where his steps take him (`stride_spot`), else braked to his pull-up
      (`pulled_up`), against the defense for the rest of the gather (`defended`).
    - hold (a handler; anyone `surveying`, on a moment; anyone a ball screen is coming
      for): `rest_value`, plus SCREEN_EDGE while a teammate is on his way to screen for him
      (`screened_for`)
      or CLEAR_EDGE while his isolation clears out (`clearing_for`), or CUT_EDGE while
      his cutter comes off an off-ball screen (`cutting_for`): holding is running
      the play. Surveying, he acts
      only on an advantage: a pass is worth only the receiver's look, the reset waiting
      for his next read. Driving past his man, holding is keeping the drive going: at
      least `loose_drive_value`.
    - pass (never back over half court once the ball has crossed: `_over_half_court`):
      the receiver's squared-up look where he will catch it (`catch_spot`), against the
      defense closed out by the time he gets it off (`closed_out`), or the possession
      going on: `rest_value` for a handler, less RESET_COST for anyone else (he would
      have to give it back), either if the ball gets there (`kept`); to the play's
      cutter coming off its screen (`freed_by_play`), at least what holding for the cut
      was: `rest_value` + CUT_EDGE, if the ball gets there. A lane a
      defender would read is left out, unless the holder misreads this time (MISREAD_CHANCE
      for an average reader, less for a sharp one): then he sees every lane as open.
      While the outlet is on, the rebounder holds for the outlet man and throws it to
      anyone else only for a look.
    - drive (frontcourt, dribble alive): `drive_value`. With a ball screen set for him
      (`screens.set_ball_screen`) the drive comes off it (sim/driving.py), so it is worth at
      least what holding for the screen was: `rest_value` + SCREEN_EDGE. Coming off a
      screen is his choice, priced as his others; the play never moves him.
    - hand off (to a teammate running at him for it): `handoff_value`.
    - shot fake (frontcourt, standing, in triple threat, once a hold, a man closing on him):
      `fake_value`."""
    rest = rest_value(state)
    handlers = (primary(state, holder.team), secondary(state, holder.team))
    handling = holder.id in handlers
    front = in_frontcourt(state, holder)
    outlet = wants_outlet(state)
    values: dict[Command | None, float] = {}
    screened = screened_for(state, holder) and not handed_it(state, holder)  # a hand-off's screen is used
    clearing = clearing_for(state, holder)
    cutting = cutting_for(state, holder)
    if handling or outlet or surveying or screened or clearing or cutting:
        values[None] = rest + (SCREEN_EDGE if screened else CLEAR_EDGE if clearing
                               else CUT_EDGE if cutting else 0.0)
        if driving_at_rim(state) and beaten(state, holder):
            values[None] = max(rest, loose_drive_value(state, holder))
    if front:
        gather = gathering_left(state, TICK_HZ)
        at = holder.position
        if court.behind_backboard(at, state.basket):  # a reverse: he steps out, then goes up
            spot = step_out_spot(at, state.basket)
            time = step_out_seconds(holder, spot, gather)
            values[Shoot(holder.id)] = value_at(defended(state, holder, spot, time),
                                                holder.id, spot)
        elif not gather:
            values[Shoot(holder.id)] = shot_value(state, holder.id)
        elif in_stride(state, holder):
            left = to_release(gather)
            spot = stride_spot(state, holder, left)
            drift = Point(at.x + holder.velocity.x * gather, at.y + holder.velocity.y * gather)
            if not court.behind_backboard(drift, state.basket):  # his run takes him past it
                values[Shoot(holder.id)] = value_at(defended(state, holder, spot, left),
                                                    holder.id, spot)
        else:  # he pulls up: he brakes as he gathers, his own man closing on him too
            left = to_release(gather)
            stopped = pulled_up(state, holder.id, left)
            spot = stopped.player(holder.id).position
            values[Shoot(holder.id)] = shot_value(
                turned(defended(stopped, holder, spot, left), holder.id, left), holder.id)
        screen = set_ball_screen(state, holder)
        if _can_drive(state, holder) and (handling or handed_it(state, holder) or screen
                                          or _closing_out(state, holder)):
            values[Drive(holder.id)] = drive_value(state, holder, rest)
            if screen is not None:  # the drive comes off it: what holding for it was worth
                values[Drive(holder.id)] = max(values[Drive(holder.id)], rest + SCREEN_EDGE)
        fake = fake_value(state, holder, rest if handling else rest - RESET_COST)
        if fake is not None:
            values[ShotFake(holder.id)] = fake
    misread = rng.random() < MISREAD_CHANCE / tilt(holder.profile.awareness, READ_K)
    harry = harried(state, holder, TICK_HZ)
    for mate in state.team(holder.team):
        if mate.id == holder.id:
            continue
        if front and mate.handoff_from == holder.id:  # only to a man running at him for it
            # not a pass through a lane: the exchange's own risk is in its value
            values[HandOff(holder.id, mate.id)] = handoff_value(state, holder, mate, rest)
        going_on = rest if mate.id in handlers else rest - RESET_COST
        if surveying or (outlet and mate.id != handlers[0]):
            going_on = 0.0  # only for a look: surveying, or the outlet is on and he is ahead
        if not misread and lane_risk(state, holder.id, mate.id, TICK_HZ) is not None:
            continue
        if _over_half_court(state, holder, mate):
            continue
        kind = None if misread else around(state, Pass(holder.id, mate.id), TICK_HZ)
        spot = catch_spot(state, holder, mate, kind)
        look = value_at(closed_out(state, holder, mate, spot, kind), mate.id, spot)
        if mate.posting:  # the entry: what he does with it on the block
            look = max(look, post_value(state, mate))
        if freed_by_play(state, holder, mate):  # the pass is the play: what holding for it was
            going_on = max(going_on, rest + CUT_EDGE)
        values[Pass(holder.id, mate.id, misread)] = kept(state, holder, mate, spot, harry,
                                                         kind) * max(look, going_on)
    return _with_post_options(state, holder, values)


def freed_by_play(state: GameState, holder: Player, mate: Player) -> bool:
    """`mate` is the holder's play's cutter, coming off its off-ball screen now (he has
    read it, `came_off`, and it still stands): the ball to him is what the play was run
    for, as the drive off a set ball screen is. Priced at his look alone, it lost to a
    swing or a drive at par after the cut in 48 of 55 off-ball plays (computer games, 24
    seeds, 2026-12-28): his look and the others' all sat within 0.1 of par."""
    running = state.play
    return (running is not None and running.cast[0] == holder.id
            and mate.came_off is not None and mate.id in running.cast)


def kept(state: GameState, passer: Player, mate: Player, at: Point,
         harry: float = 1.0, kind: PassType | None = None) -> float:
    """The chance a pass from `passer` to `mate` thrown to `at` is not lost, as he knows
    his own arm: not stolen, PASS_LOSS a foot of his placement error (x `harry` if he is
    throwing it out of a stand under pressure, sim/stall.py `harried`); and not missed
    (`miss_odds`) and recovered by the defense (MISS_LOST). Priced at the steal alone, a
    pass to a man on the move was charged 1.52% and lost 2.59%, to a set man 1.74% and
    2.17%: 2.63% of passes to moving receivers came down beyond them, 0.11% to set ones
    (96 computer games on main 124a535, 2026-12-29). A ball swung to the other handler
    with no look in it keeps the possession going only if it gets there: priced at the
    possession going on outright, it tied holding, so a handler swung it for nothing
    every other read (2026-12-28: 76 such swings a 100 trips, 2.1 of them lost). Priced
    as he throws it to `at` (sim/passing.py `thrown_as`, his usual pass: a pass he reads
    a lane on is left out, a misread one goes out as the usual pass) at that type's
    placement (`thrown_sd`). A pass thrown around a read (`kind`, sim/lanes.py `around`) is
    priced as that type, its steal as the sim plays it (`around_stolen`): priced as his
    usual pass and called safe, such throws were charged 1.8-3.1% and lost 3.9-5.2%, 130 of
    695 jumped once thrown off their aim (48 computer games on 2e1aed9, 2026-12-29)."""
    if kind is None:
        distance = passer.position.distance_to(at)
        stolen = PASS_LOSS * thrown_sd(passer, distance, thrown_as(passer, distance)) * harry
    else:
        stolen = around_stolen(state, passer, mate, kind, harry)
    return max(0.0, 1.0 - stolen) * (1.0 - MISS_LOST * miss_odds(state, passer, mate, at,
                                                                  harry, kind))


def around_stolen(state: GameState, passer: Player, mate: Player, kind: PassType,
                  harry: float = 1.0) -> float:
    """The chance a pass thrown as `kind` around a read is stolen, as the sim plays it: it
    flies off his aim by his placement error (sim/passing.py `launch_pass`), a defender who
    can get a hand to where it really goes jumps it (sim/lanes.py `read_lane`) and takes it
    at his `steal_chance`, or tips it loose, lost at MISS_LOST as a pass beyond reach is. Over the error's spread by the degree-5 rule `miss_odds` reads:
    on its aim nobody reads it (`around` threw it for that), so only the six spokes
    MISS_SPREAD sd out, a twelfth each, count. In place of PASS_LOSS, which stands in for the
    lanes an unread pass's error finds without reading them."""
    thrown, _ = launch_pass(state, Pass(passer.id, mate.id), TICK_HZ, kind=kind)
    ball = thrown.ball
    if not isinstance(ball, BallInFlight):
        return 0.0
    r = MISS_SPREAD * thrown_sd(passer, ball.start.distance_to(ball.end), kind) * harry
    stolen = 0.0
    for a in (math.pi * k / 3.0 for k in range(6)):
        end = Point(ball.end.x + r * math.cos(a), ball.end.y + r * math.sin(a))
        flight = flight_ticks(pass_seconds(passer, ball.start.distance_to(end), kind), TICK_HZ)
        off = replace(ball, end=end, arrival_tick=ball.launch_tick + flight)
        read = read_lane(replace(thrown, ball=off), off, TICK_HZ)
        if read is not None:
            speed = off.start.distance_to(off.end) * TICK_HZ / max(flight, 1)
            held = steal_chance(thrown.player(read.defender), passer, speed)
            stolen += (held + (1.0 - held) * MISS_LOST) / 12.0  # tipped: lost as a miss is
    return stolen


def miss_odds(state: GameState, passer: Player, mate: Player, at: Point,
              harry: float = 1.0, kind: PassType | None = None) -> float:
    """The chance a pass from `passer` thrown to `at` comes down beyond `mate`'s reach, as
    the flight resolves it (sim/passing.py `resolve_flight`): it lands off `at` by the
    passer's placement error, and he goes for where it comes down the moment it is thrown
    (`meet_run`). A man who gets to `at` with time to spare goes on to a ball off its aim
    from a stand (`cover`); one still on his way is run to each of the error's spread
    (the plane's degree-5 Gaussian rule: half on the aim, a twelfth at each of six
    spokes MISS_SPREAD sd out). A man running one way while led along his run the other
    (his target just changed, or he is turning out of a cut) cannot turn in time: 38 of
    2,521 passes to moving receivers missed with the throw within 0.5 ft of its aim, by
    3-6 ft (96 computer games on main 124a535, 2026-12-29; seed 1 tick 907: backing away
    at 8.6 ft/s, led 4.8 ft the other way, missed by 4.5). Run to where each pass really
    came down, `meet_run` called 80 of 96 misses and no catch a miss (48 games); the rest
    were bodies in his way, which it leaves out. Thrown as `kind` (default his usual pass
    to `at`, `thrown_as`): that type's placement and flight."""
    reach = catch_reach(mate)
    distance = passer.position.distance_to(at)
    kind = kind or thrown_as(passer, distance)
    sd = thrown_sd(passer, distance, kind) * harry

    def missed(to: Point) -> tuple[bool, float]:
        flight = flight_ticks(pass_seconds(passer, passer.position.distance_to(to), kind),
                              TICK_HZ)
        there, spare = meet_run(state, mate, to, flight)
        return there.distance_to(to) > reach, spare

    off, spare = missed(at)
    if sd == 0.0:
        return float(off)
    if spare > 0.0:  # off its aim by more than his reach and the ground he covers from a stand
        return math.exp(-((reach + cover(mate, spare)) / sd) ** 2 / 2.0)
    r = MISS_SPREAD * sd
    spokes = sum(missed(Point(at.x + r * math.cos(a), at.y + r * math.sin(a)))[0]
                 for a in (math.pi * k / 3.0 for k in range(6)))
    return off / 2.0 + spokes / 12.0


def meet_run(state: GameState, mate: Player, at: Point, ticks: int) -> tuple[Point, float]:
    """Where `mate` is when a pass thrown to `at` gets there in `ticks`, going for it as
    sim/passing.py `meet_the_ball` sends him (a man led in stride at the rim runs on) at
    the gait sim/movement.py gives a receiver (a sprint on a push; at his pace on a run
    at the rim or if he would not get there at a run, else a run), from his speed and
    heading now; and the seconds he has to spare there, if he gets there."""
    dt = 1.0 / TICK_HZ
    p = mate
    for k in range(ticks):
        left = (ticks - k) * dt
        if not (at_the_rim(state, p) and run_spot(p, left).distance_to(at) <= catch_reach(p)):
            p = replace(p, target=at, route=())
        if p.position == at:
            return at, left
        top = p.max_speed * (sprint_multiple(p) if pushing(state) else 1.0
                             if rim_run(state, p) or p.position.distance_to(p.target)
                             > run_speed(p) * left else run_share(p))
        position, velocity = steer(replace(p, max_speed=top), dt, inside=True)
        p = replace(p, position=position, velocity=velocity)
    return p.position, 0.0


def cover(mate: Player, seconds: float) -> float:
    """Feet `mate` covers from a stand in `seconds` at his pace, speeding up then braking
    to stop (sim/lanes.py `travel_ticks`, turned round)."""
    a, v = mate.acceleration, mate.max_speed
    if seconds <= 2.0 * v / a:
        return a * seconds * seconds / 4.0
    return v * (seconds - v / a)


def fake_value(state: GameState, holder: Player, going_on: float) -> float | None:
    """A shot fake's worth, if he can fake (standing, in triple threat, not yet faked this
    hold) and a man closing on him can be sold (sim/fake.py `fakeable`): the nearest such
    bites (`bite_odds`) and he goes by him, a drive past its man (`loose_drive_value`); or
    he does not and the possession goes on (`going_on`). The fake pays through the drive,
    so a man who has dribbled (his fake would end his dribble, sim/dribble.py) does not
    fake."""
    ball = state.ball
    if ball.faked_at is not None or ball.dribbled or not _can_drive(state, holder) \
            or math.hypot(holder.velocity.x, holder.velocity.y) >= ON_THE_MOVE:
        return None
    sold = fakeable(state, holder)
    if not sold:
        return None
    closer = min(sold, key=lambda d: d.position.distance_to(holder.position))
    bite = bite_odds(state, closer, holder)
    return bite * loose_drive_value(state, holder) + (1.0 - bite) * going_on


def handoff_value(state: GameState, holder: Player, mate: Player, rest: float) -> float:
    """Handing it off to `mate`: his look where he turns the corner (`handoff.corner`),
    against the defense closed in for his run there and his gather, the defender trailing
    him held by the giver's screen for the hold it would get (`screens.hold_ticks`); or the
    possession going on with him coming off a ball screen (`rest` + SCREEN_EDGE, as a
    holder waiting on one). Less what a bobble costs: the trip if it is taken (TAKE, the
    defender beside the exchange at even hands), else a dead pick-up to reset (RESET_COST)."""
    value = max(handoff_look(state, holder, mate), rest + SCREEN_EDGE)
    return value - bobble_chance(holder, mate, None) * (TAKE * value + RESET_COST)


def handoff_look(state: GameState, holder: Player, mate: Player) -> float:
    """`mate`'s look off a hand-off from `holder`, where he turns the corner. His man loses
    the giver's hold (`hold_ticks`) if the giver's screen catches him (`screens.catches`)
    on his way to where he guards the ball (`man_target`) at the top of the corner and
    past it. Priced as if it always caught him, the hand-off held 8.5 ticks against 3.3
    (user, 2027-01-01: price the catch)."""
    top, past = corner(state, mate, holder)
    run = (mate.position.distance_to(top) + top.distance_to(past)) / run_speed(mate)
    there = replace(state, players=tuple(replace(p, position=past) if p.id == mate.id else p
                                         for p in state.players))
    time = run + expected_gather(there, mate.id)
    closer = min(state.team(mate.team.opponent), key=lambda d: d.position.distance_to(past))
    if closer.id == guarding(state, mate).id:
        made, giver = handed_off_to(state, holder, mate)
        pressure = defender_pressure(state, closer)
        path = [man_target(at, at, state.basket, pressure) for at in (top, past)]
        if catches(made, closer, giver, path):
            time -= hold_ticks(closer, giver, warned(made, closer, giver)) / TICK_HZ
    return value_at(defended(state, mate, past, max(time, 0.0)), mate.id, past)


def handed_off_to(state: GameState, giver: Player, mate: Player) -> tuple[GameState, Player]:
    """The exchange as sim/handoff.py leaves it, from where everyone stands and looks now:
    the ball `mate`'s, the giver set behind him, walling as he sets it (`screens.facing`).
    Returns that state and the set giver."""
    set_giver = replace(giver, screen_for=mate.id, screen_side="behind", screen_set=True)
    made = replace(state, ball=BallHeld(mate.id),
                   players=tuple(set_giver if p.id == giver.id else p for p in state.players))
    set_giver = replace(set_giver, screen_facing=facing(made, set_giver))
    made = replace(made, players=tuple(set_giver if p.id == giver.id else p
                                       for p in made.players))
    return made, set_giver


def warned_at_handoff(state: GameState, closer: Player, giver: Player, mate: Player) -> bool:
    """Whether `closer` is warned of the giver's screen once the hand-off is made: the
    sim's `screens.warned` on the exchange (`handed_off_to`)."""
    made, set_giver = handed_off_to(state, giver, mate)
    return warned(made, closer, set_giver)


def cutter_look(state: GameState, mate: Player) -> float:
    """`mate`'s look where an off-ball screen frees him: squared up at CUTTER_LANDS on the
    arc with no one on him, so his shooting off the catch decides it."""
    rim = state.basket
    spot = spot_from_rim(rim, *CUTTER_LANDS)
    away = Point(court.HALF_LENGTH, rim.y)  # the defense out of the picture
    open_floor = replace(state, players=tuple(
        replace(p, position=away) if p.team is not mate.team else p for p in state.players))
    return value_at(open_floor, mate.id, spot)


def pick_receivers(state: GameState, play: Play) -> tuple[str, ...]:
    """Who comes for the play's hand-offs and off its off-ball screens, best first: for a
    hand-off the teammates with the best look off one from the ball handler (`handoff_look`),
    off a screen those with the best look where it frees them (`cutter_look`); none (the
    play's own) without a holder."""
    ball = state.ball
    if not play.receiver_roles or not isinstance(ball, BallHeld):
        return ()
    holder = state.player(ball.holder)
    picked: list[str] = []
    for role in play.receiver_roles:
        mates = [m for m in state.team(holder.team) if m.id != holder.id and m.id not in picked]
        if role in play.cutter_roles:
            best = max(mates, key=lambda m: cutter_look(state, m))
        else:
            best = max(mates, key=lambda m: handoff_look(state, holder, m))
        picked.append(best.id)
    return tuple(picked)


def choose(values: dict[Command | None, float], awareness: float,
           rng: random.Random) -> Command | None:
    """One option by softmax on its value: temperature READ_TEMP for an average reader,
    cooler (sharper) the more aware he is. Holding if there is nothing else. He picks a
    kind first (hold, shoot, drive, or pass at its best receiver), then, passing, whom to:
    four teammates are one choice to pass, not four votes against holding."""
    if not values:
        return None
    temp = READ_TEMP / tilt(awareness, READ_K)
    passes = {o: v for o, v in values.items() if isinstance(o, Pass)}
    kinds = {o: v for o, v in values.items() if not isinstance(o, Pass)}
    if passes:
        best = max(passes, key=passes.__getitem__)
        kinds[best] = passes[best]
    choice = _softmax(kinds, temp, rng)
    return _softmax(passes, temp, rng) if isinstance(choice, Pass) else choice


def _softmax(values: dict, temp: float, rng: random.Random):
    top = max(values.values())
    options = list(values)
    weights = [math.exp((values[o] - top) / temp) for o in options]
    return rng.choices(options, weights=weights)[0]


def _closing_out(state: GameState, holder: Player) -> bool:
    """No defender is set on him: the nearest not frozen (one who bit on his fake, or is
    caught on a screen) is more than CLOSEOUT_GAP off."""
    nearest = min((d.position.distance_to(holder.position)
                   for d in state.team(holder.team.opponent) if d.held_until <= state.tick),
                  default=math.inf)
    return nearest > CLOSEOUT_GAP


def drive_value(state: GameState, holder: Player, rest: float) -> float:
    """A drive's worth: against the nearest defender not frozen, the share stripped over
    DRIVE_DUELS duels (`duel_odds`, the strip as near as the ball is to his hand:
    `ball_in_reach`) and, of the rest, the share that beats him (`beats`: the sim's duel
    run forward; trapped, `trap_odds`' strip and his hip past both trappers, the split) is worth the better of the look at the drive's
    end and the best kick-out from there (`kick_out`), the share stripped and lost
    (`DuelOdds.lost`) nothing,
    and the rest the possession going on (`rest`): contained, or a strip the offense
    comes up with. The look at the end is against the defense as it will be
    when he gets there: the sim's defense for the drive's time (`defended`), his man
    and the help. With no ball
    screen, the drive steps beside his man first (sim/driving.py `first_step`):
    the stop, and the time, are that route's."""
    free = [d for d in state.team(holder.team.opponent) if d.held_until <= state.tick]
    defender = min(free or state.team(holder.team.opponent),
                   key=lambda d: d.position.distance_to(holder.position))
    stop, time = drive_run(state, holder)
    odds = duel_odds(defender, holder)
    reach = ball_in_reach(defender, holder, in_front=False)  # the dribble where he has it now
    odds = replace(odds, strip=min(odds.strip * reach, 1.0 - odds.beaten))
    # near the rim too, a drive (not a back-down: that is `post_options`) is the hips' race
    trap = trap_pair(state)
    if trap is not None:  # the split: his hip past both trappers (sim/onball.py)
        odds = trap_odds(*trap, holder)
    stripped = 1.0 - (1.0 - odds.strip) ** DRIVE_DUELS
    lost = stripped * odds.lost / odds.strip if odds.strip > 0.0 else 0.0
    past = [defender] if trap is None else list(trap)
    beat = (1.0 - stripped) * float(beats(state, holder, past, time))
    there = defended(state, holder, stop, time)
    end = max(value_at(there, holder.id, stop), kick_out(there, holder, stop))
    return beat * end + (1.0 - beat - lost) * rest


def drive_run(state: GameState, holder: Player) -> tuple[Point, float]:
    """Where `holder`'s drive stops and the seconds he takes to get there: the sim's drive
    (sim/driving.py `launch_drive`: beside his man, off his screener's hip, or straight
    down), stepped as the sim moves him (sim/movement.py `steer`: from the run he has, at
    his gait, `gait_shares`, turning and braking on his handle, `footwork`). Priced at his
    pace from a standing start, straight to the stop, a drive took 1.56 s where the sim's
    beaten drives were still 11 ft out when they gave it up 1.48 s on (521 beaten drives,
    16 computer games on df4ee5c, 2026-12-31)."""
    launched, event = launch_drive(state, Drive(holder.id))
    if not isinstance(event, DriveStarted):  # no drive to launch: straight down at his pace
        stop = drive_target(holder.position, state.basket)
        return stop, holder.position.distance_to(stop) / holder.max_speed
    p = launched.player(holder.id)
    stop = path_end(p)
    mover = replace(p, max_speed=p.max_speed * gait_shares(launched, DT)[holder.id])
    cut, clock = footwork(p), clock_left(state) or SHOT_CLOCK_SECONDS
    for n in range(math.ceil(clock / DT)):  # no longer than the clock has
        if mover.position.distance_to(stop) <= PASS_THROUGH:
            return stop, n * DT
        position, velocity = steer(mover, DT, inside=True, cut=cut)
        mover = replace(mover, position=position, velocity=velocity)
        if mover.route and passed(mover):
            mover = replace(mover, target=mover.route[0], route=mover.route[1:])
    return stop, clock


def beats(state: GameState, holder: Player, past: list[Player], within: float) -> bool:
    """Whether `holder`'s drive, chosen now, gets his hip past every man in `past` (his man,
    or both trappers: the split) within the `within` seconds the drive is priced to take
    (`drive_run`), as the sim plays it (sim/step.py): the
    drive launched on the next tick (`launch_drive`), then tick by tick the beat
    (sim/onball.py `hip_beat`), the defense's eyes and targets (`update_memory`,
    `update_defense_targets`), his dribble (`start_dribble`), the guard's lead foot
    (`set_lead`), the two bodies' hips (`update_hips`), their steps in their gaits
    (`update_movement`), contact (`separate`) and their eyes (`update_facing`); the rest
    stand. No roll: a strip or a pickup on the way is the duel's, priced apart. It ends
    with the drive, stopped or at its stop, or the time out: a drive walled off keeps
    moving in the sim until he gives it up. Priced before as a share
    (`drive_beat`), the beat ran over the sim's where the burst x unset edge was large
    (.74 priced against .36 beaten above 2.5)."""
    launched, event = launch_drive(state, Drive(holder.id))
    if not isinstance(event, DriveStarted):
        return False
    movers = frozenset({holder.id, *(d.id for d in past)})
    left = {d.id for d in past}
    run, going = replace(launched, tick=state.tick + 1), False
    for _ in range(math.ceil(within * TICK_HZ)):
        run, events = hip_beat(run)
        left -= {e.defender for e in events if isinstance(e, BeatenOnBall)}
        if not left:
            return True
        p = run.player(holder.id)
        attacking = math.hypot(p.velocity.x, p.velocity.y) >= ON_THE_MOVE \
            and not retreating(run, p)
        if p.position.distance_to(path_end(p)) <= PASS_THROUGH or (going and not attacking):
            return False
        going |= attacking
        run = set_lead(start_dribble(update_defense_targets(update_memory(run))))
        run = update_hips(run, DT, only=movers)
        run = separate(update_movement(run, DT, only=movers))
        run = replace(update_facing(run, DT, only=movers), tick=run.tick + 1)
    return False


def kick_out(state: GameState, driver: Player, at: Point) -> float:
    """The best pass out of a drive's end, `driver` at `at` against the defense there
    (`defended`): each teammate's look where he catches it (`catch_spot`), closed out
    (`closed_out`), if the ball gets there (`kept`); a lane a defender would read is left
    out, as a holder leaves it (`holder_options`). Only the best look as the defense stands
    at the drive's end is priced in full, closed out and kept: all four cost half again a
    game's CPU.
    Kick-outs were 42% of threes, but a
    drive was priced at the better of its end and the possession going on (`rest_value`),
    never at the look it made (64 computer games on 2440e78, 2026-12-31)."""
    driver = replace(driver, position=at)
    there = replace(state, players=tuple(driver if p.id == driver.id else p for p in state.players))
    open_looks = []
    for mate in there.team(driver.team):
        if mate.id == driver.id or lane_risk(there, driver.id, mate.id, TICK_HZ) is not None:
            continue
        spot = catch_spot(there, driver, mate)
        open_looks.append((value_at(there, mate.id, spot), mate.id, spot))
    if not open_looks:
        return 0.0
    _, mate_id, spot = max(open_looks)  # priced in full, only the best as the defense stands
    mate = there.player(mate_id)
    return kept(there, driver, mate, spot) * value_at(closed_out(there, driver, mate, spot),
                                                      mate.id, spot)


def loose_drive_value(state: GameState, holder: Player) -> float:
    """Keeping a drive going that is past its man: the look at its stop against the defense
    closed in for the drive's time (as in `drive_value`), mapped to what such drives have
    realized (LOOSE_BASE, LOOSE_SLOPE). The raw look overstates it: a loose drive still
    meets help, pickups and a recovering man on the way."""
    stop = drive_target(holder.position, state.basket)
    time = holder.position.distance_to(stop) / holder.max_speed
    end = value_at(defended(state, holder, stop, time), holder.id, stop)
    return LOOSE_BASE + LOOSE_SLOPE * end


BUZZER = 1.0  # placeholder seconds: with this little left and no three to be had, any look


def _hunt_three(state: GameState, holder: Player,
                values: dict[Command | None, float]) -> dict[Command | None, float]:
    """Down three, inside the arc (endgame.needs_three): his options, two-free
    (endgame.adjust), less his shot fake (it pays through a drive, a two) and any pass
    that cannot be caught and got off in the time left (flight and `expected_gather`),
    plus the step-back to the arc (`PullBack`, the user's lever), if his dribble is
    alive, PULL_BACK feet out is a three, and he can get there and up in the time left;
    worth his look from there. With nothing but holding left in the last BUZZER seconds,
    the two: it can still be an and-one. Off the ball nobody posts up (`post_read`). In
    the user's log (2026-12-28, Q4, tick
    10632-10655, down three at 4.3 s) the end-of-clock heave fired inside the arc, a
    13-ft two that went in, a loss by one."""
    left = clock_left(state)
    values = {o: v for o, v in values.items() if not isinstance(o, ShotFake)
              and not (isinstance(o, Pass) and left is not None
                       and left < _catch_and_shoot(state, holder, o.receiver))}
    target = pull_back_target(holder.position, state.basket)
    time = PULL_BACK / holder.max_speed + expected_gather(state, holder.id)
    if (not state.ball.picked_up and not holder.posting
            and court.is_three_point(target, state.basket)
            and (left is None or left > time)):
        values[PullBack(holder.id)] = value_at(state, holder.id, target)
    if (left is not None and left < BUZZER and in_frontcourt(state, holder)
            and all(o is None for o in values)):
        return {Shoot(holder.id): 0.0}
    return values


def _hold_out(state: GameState, holder: Player, values: dict[Command | None, float],
              horizon: float) -> dict[Command | None, float]:
    """Holding it out (endgame.holding_for: `horizon` seconds to the horn or to the last
    shot), keeping the ball is all there is, so each option is the chance he keeps it:
    standing on it until his next read (`onball.stand_risk` over DECISION_EVERY, or what
    is left of the hold: he can swing it then), his man pressing him harder the longer
    he stands, or swinging it now (`kept`, harried out of a stand), the catcher's stand
    starting fresh. A fresh stand risks nothing, so he holds; a stalled one costs him
    (1.1-1.9% a read with his man up on him), but a pass harried out of it costs about
    as much, so he swings it on a close read and his man's reach-ins
    (onball.press_standing) take the ball off the rest. Holding had been worth more than
    any pass outright: in the user's log (passing.jsonl, 2026-12-28) the computer's
    guard stood 10-15 s at the top in three last-shot trips.

    The stake is the game (endgame.HOLD), not the trip's points: priced at `rest_value`
    a swing came within READ_TEMP of a fresh stand, so he swung it at every other read
    and threw it away (96 games, 2026-12-28: last-shot and run-out steals 12 -> 97)."""
    harry = harried(state, holder, TICK_HZ)
    priced: dict[Command | None, float] = {}
    if None in values:
        ahead = min(horizon, DECISION_EVERY / TICK_HZ)
        priced[None] = endgame.HOLD * (1.0 - stand_risk(state, holder, ahead))
    for option in values:
        if isinstance(option, Pass):
            mate = state.player(option.receiver)
            spot = catch_spot(state, holder, mate)
            priced[option] = endgame.HOLD * kept(state, holder, mate, spot, harry)
    return priced


def _stepping_back(state: GameState, holder: Player) -> bool:
    """He is on his way out to a three (a `PullBack` past the arc), with time to get there
    and up: more than BUZZER left."""
    left = clock_left(state)
    return (court.is_three_point(holder.target, state.basket)
            and holder.position.distance_to(holder.target) > 1.0
            and holder.target.distance_to(state.basket)
            > holder.position.distance_to(state.basket)
            and (left is None or left > BUZZER))


def _catch_and_shoot(state: GameState, holder: Player, receiver: str) -> float:
    """Seconds from his pass to `receiver`'s release: the flight, then his gather."""
    flight = pass_seconds(holder, holder.position.distance_to(state.player(receiver).position))
    return flight + expected_gather(state, receiver)


def _hurried(state: GameState) -> bool:
    """The shot clock, or the game clock, is about to run out."""
    left = clock_left(state)
    return left is not None and left < HURRY_SECONDS


def numbers_up(state: GameState) -> bool:
    """More attackers than defenders ahead of the ball in the break."""
    count = numbers(state)
    return count is not None and count[0] > count[1]


def attack(state: GameState, rng: random.Random, holder: Player) -> list[Command]:
    """Play the numbers. Keeping going is worth the better of his drive (the shot at its
    end against the defense where it stands, until he is at its stop) and the
    ball ahead (the best squared-up runner nearer the rim with a clean lane). In the
    frontcourt he shoots if his look is worth that as he judges it: an average reader
    exactly, a careless one settles for less, a sharp one holds out for more (awareness,
    PATIENCE_K). Otherwise the ball goes ahead if that beats his drive, else he drives, else
    (already driving) he keeps going."""
    rim = state.basket
    to_rim = holder.position.distance_to(rim)
    ahead = {p.id: shot_value(state, p.id, squared=True) for p in state.team(holder.team)
             if p.position.distance_to(rim) < to_rim
             and lane_risk(state, holder.id, p.id, TICK_HZ) is None}
    drive = value_at(state, holder.id, drive_target(holder.position, rim)) \
        if to_rim > DRIVE_STOP + 0.5 else 0.0
    keep_going = max(drive, *ahead.values()) if ahead else drive
    patience = tilt(holder.profile.awareness, PATIENCE_K)
    shot = shot_value(state, holder.id)  # nothing behind the board
    if in_frontcourt(state, holder) and shot > 0.0 and shot >= keep_going * patience:
        return [Shoot(holder.id)]
    if ahead and max(ahead.values()) > drive:
        return [Pass(holder.id, _pick({p: v ** PASS_K for p, v in ahead.items()}, rng))]
    if _can_drive(state, holder):
        return [Drive(holder.id)]
    return []


def _over_half_court(state: GameState, passer: Player, mate: Player) -> bool:
    """Once the ball has been in the frontcourt, `mate` would catch it in the backcourt: a
    turnover (sim/bounds.py)."""
    return has_frontcourt(state) and in_backcourt(state, catch_spot(state, passer, mate).x)


def catch_spot(state: GameState, passer: Player, mate: Player,
               kind: PassType | None = None) -> Point:
    """Where `mate` will catch a pass from `passer`: where the passer throws it, his read
    of the run (sim/passing.py `lead_spot`; a roller or cutter catches it nearer the rim,
    a man standing where he stands), led for the flight of the `kind` he throws (default
    his usual pass). An around lob or bounce, led for the usual pass, was priced short of
    where it is thrown: lobs lost 1.45% to misses, bounces 1.56%, priced at 0.8% and 2.7%
    lost all told (96 computer games on 9ca0533, 2026-12-29)."""
    return lead_spot(state, passer, mate, kind)


def closed_out(state: GameState, passer: Player, mate: Player, at: Point,
               kind: PassType | None = None) -> GameState:
    """The defense when `mate`, caught at `at`, can get his shot off: `defended` for the
    ball's flight and the receiver's gather on the catch, on the sim's ticks (`to_the_shot`).
    One closes out, his own man (measured: 0.9 defenders within 8 ft of a kick-out on the
    catch); everyone converging priced a kick-out at 0.65 against 0.96 on the catch, so a
    collapsed paint was never kicked out of. He goes up having braked from the catch at
    his acceleration, as a gatherer does (sim/gather.py: his target is his pull-up):
    priced still running as he came to the ball, his run carried him into his closer (3.3
    ft/s priced, 0.8 at the release; a three priced fouled .122 against .047, .102
    braked: 581 catch-and-shoot threes, 16 computer games on dd87bed, 2026-12-31)."""
    there = replace(mate, position=at)
    caught = replace(state, players=tuple(there if p.id == mate.id else p for p in state.players))
    thrown = kind or usual_pass(state, passer, mate)
    flight = flight_ticks(pass_seconds(passer, passer.position.distance_to(at), thrown), TICK_HZ)
    moving, catch = to_the_shot(caught, there, flight)
    speed = math.hypot(mate.velocity.x, mate.velocity.y)
    left = max(0.0, speed - mate.acceleration * (moving - flight) / TICK_HZ)
    share = left / speed if speed else 0.0
    up = replace(there, velocity=Point(mate.velocity.x * share, mate.velocity.y * share))
    going_up = replace(state, players=tuple(up if p.id == mate.id else p for p in state.players))
    return defended(going_up, mate, at, moving / TICK_HZ, catch=catch / TICK_HZ)


def to_the_shot(state: GameState, receiver: Player, flight: int) -> tuple[int, int]:
    """(Ticks everyone moves, ticks to the catch) from a pass chosen now, in the air
    `flight` ticks, to the receiver's shot off the catch, as the sim plays them
    (sim/step.py): the pass is thrown on the next tick and caught on its arrival tick; he
    goes up his gather after it (sim/gather.py `ready_up`, in whole ticks), shot-ready at
    once, else once he has read his catch (`Reader`: his read, then his command's tick),
    the ball going up before anyone moves on its tick. Priced over the default pass's
    unrounded flight and the gather alone, a closer was caught running a tenth of a second
    short of where the sim had him, and the look priced fouled .155 against .081 on the
    shot (2312 catch-and-shoots, 64 computer games on e703542, 2026-12-31)."""
    setting, shot = set_seconds(state, receiver), release_seconds(state, receiver)
    gather = math.ceil((setting + shot) * TICK_HZ)
    if setting > shot:
        gather = max(gather, Reader.read_ticks(receiver) + 1)
    return flight + gather, 1 + flight


def defended(state: GameState, shooter: Player, at: Point, time: float,
             catch: float = 0.0) -> GameState:
    """The defense `time` seconds on, with `shooter` holding the ball at `at`: each defender
    runs at the spot the sim's defense gives him there, by the sim's own target phases in
    its order (sim/step.py): his team's scheme (sim/defense.py: his man guarded by
    pressure and help as he reads him, the shooter's own man closing out on the ball, by
    his expected read of it once he has had his reaction, sim/closeout.py `read_by`), the
    zone's backfill behind its closer (sim/help.py `zone_backfill`), getting back in the break (sim/transition.py), the nail and low man (sim/nail.py,
    sim/lowman.py) and, on a drive past its man, the helper (sim/help.py) and the low man
    meeting it at the rim (sim/lowman.py `rotate_low_man`), once his reaction has read it, at his gait as the sim sets it each tick (`_pace`), stepped tick by tick as the sim moves him (sim/movement.py `steer`: from
    the run he has, braking to stop there). One who arrived is set there; one still running
    is caught closing (unset, sim/readiness.py). Priced before against the nearest defender alone running at the
    shooter, the rest frozen (on a drive, every defender converging), the computer priced
    its looks over what they made by +.11 at the rim, +.17 short, +.30 mid, +.19 above
    the break (64 computer games on 2440e78, 2026-12-31): the nearest man was not the one
    the sim sent, nor was the shooter's own man frozen. `catch`: seconds until the ball is
    in his hands (a pass still in the air), so a closer reads the time he has as the sim's
    does in the pass's flight (sim/closeout.py `time_left`): read from a catch now, a
    closer on a kick-out flew in the look where the sim's stopped short (205 of 538 looks
    with a flyer, 24 computer games, 2026-12-31). Each steps round the shooter's body as the
    sim's do (sim/movement.py `anticipate`, `_into_bodies`): stepped through it, a closer
    met him at full run in the look where the sim's stopped on his body (a catch-and-shoot
    three priced fouled .060 against .047, .048 with his body; 581 threes, 16 computer
    games on 7911498, 2026-12-31). Stepped at twice the sim's tick, a closer braked late
    and met the shooter faster than the sim's: a three with a man inside 4 ft priced
    fouled .283 against .124 at the release, a catch-and-shoot three .073 against .033
    (1826 paired looks, 32 computer games on 9848837, 2026-12-31)."""
    held = _holding(state, shooter, at, state.tick, state.tick + round(catch * TICK_HZ))
    look = read_by(held, state.tick + round(time * TICK_HZ))
    look = zone_backfill(update_defense_targets(look), TICK_HZ)
    look = sink_low_man(low_man_help(nail_help(get_back(look))))
    if driver(look) is not None:  # a drive past its man: the help comes (from now)
        h = state.helping
        if h is None or h.holder != shooter.id:
            h = Helping(shooter.id, state.tick)
        look, _ = help_the_ball(replace(look, helping=h), TICK_HZ)
        look = rotate_low_man(look)
    helper = look.helping.helper if look.helping is not None else None
    low = look.helping.low if look.helping is not None else None
    burst, duel = bursting(look, DT), in_duel(look)
    body = (held.player(shooter.id),)  # no one runs through the shooter (`steer`'s bodies)
    steps = round(time / DT)
    moved = []
    for p in state.players:
        if p.team is shooter.team:
            moved.append(p)
            continue
        there = look.player(p.id)
        target = there.target
        # a helper leaves his man once he has read the drive; the rest play their man as
        # they read him every tick (sim/defense.py `read_man`); a closer runs his closeout
        # as he has read it (sim/closeout.py): braking in chop steps to stop short, or on
        # through the shooter's shoulder (his route)
        wait = reaction_ticks(p, TICK_HZ) / TICK_HZ if p.id in (helper, low) else 0.0
        mover = replace(p, closing=there.closing, closeout=there.closeout)
        aim, route = target, there.route
        for n in range(steps):
            going = (aim, route) if n * DT >= wait else (p.target, ())
            pace = _pace(p, mover.position.distance_to(going[0]), burst, duel)
            position, velocity = steer(replace(mover, max_speed=pace, target=going[0],
                                               route=going[1]),
                                       DT, inside=True, bodies=body, plan=chop(mover))
            if position == mover.position and velocity == mover.velocity:
                break  # standing at his spot: there he stays
            mover = replace(mover, position=position, velocity=velocity)
            if route and going[1] and passed(replace(mover, target=aim)):
                aim, route = route[0], route[1:]  # by the shoulder: on through it
        moved.append(replace(p, position=mover.position, velocity=mover.velocity, target=target,
                             closing=there.closing, closeout=there.closeout))
    return replace(state, players=tuple(moved))


def _pace(p: Player, gap: float, burst: set[str | None], duel: set[str | None]) -> float:
    """`p`'s top speed `gap` feet off his spot, by the sim's gait for a defender
    (sim/movement.py `gait_shares`): a sprint while over RECOVER_FROM off it
    (`recovering`), a burst for one the sim sends at the play (`bursting`: the closer on
    the ball, the help) at his motor, his pace in a duel with the ball (`in_duel`), else a
    run. Priced at the gait of the gap he started from, a closer sprinting in from over 10 ft
    kept his sprint to the shooter where the sim's dropped to his burst inside it: a
    catch-and-shoot three priced fouled .102 against .047 (.060 by the sim's gait, 581
    threes, 16 computer games on f2fcc6b, 2026-12-31)."""
    if gap > RECOVER_FROM:
        return sprint_speed(p)
    if p.id in burst:
        return p.max_speed * (1.0 if p.id in duel else effort(p))
    return run_speed(p)


def _holding(state: GameState, shooter: Player, at: Point, tick: int,
             caught: int | None = None) -> GameState:
    """`state` at `tick` with `shooter` holding the ball at `at`, where he is going (a
    drive's stop is what draws the help: sim/transition.py `driving_at_rim`), his own hold
    kept if it is his, else a catch there at tick `caught` (default: now)."""
    ball = state.ball
    if not (isinstance(ball, BallHeld) and ball.holder == shooter.id):
        ball = BallHeld(holder=shooter.id, caught=state.tick if caught is None else caught)
    there = replace(state.player(shooter.id), position=at, target=at, route=())
    return replace(state, tick=tick, ball=ball,
                   players=tuple(there if p.id == shooter.id else p for p in state.players))


def to_release(gather: float) -> float:
    """Seconds everyone moves between a Shoot chosen now, `gather` short of gathered, and
    its release, as the sim plays it (sim/step.py): the command lands on the next tick,
    when his gather is a tick shorter (sim/gather.py `gathering_left`), and the shot goes
    up on its tick before anyone moves. Priced over the whole gather, the look gave every
    closer a tick more to run and the shooter a tick more to stop: a pull-up three with a
    man inside 4 ft priced fouled .43 against .22 at the release (86 of 507 gathering
    threes, 16 computer games on e703542, 2026-12-31)."""
    return max(0.0, gather - DT)


def pulled_up(state: GameState, player_id: str, time: float) -> GameState:
    """The state after `player_id` has braked for `time` seconds at his acceleration, as a
    holder does while he gathers to shoot (sim/gather.py: his target is his `pull_up`): at
    it if he has stopped, else on along his run, still moving. Priced where he stood at his
    full speed, a receiver caught on the run had every closer's contact projected into him:
    a foul on 61% of such shots (seed 0 tick 2944 on 2440e78: priced 1.82, released 0.80)."""
    p = state.player(player_id)
    speed = math.hypot(p.velocity.x, p.velocity.y)
    if speed == 0.0:
        return state
    if speed <= p.acceleration * time:
        moved = replace(p, position=p.pull_up, velocity=Point(0.0, 0.0))
    else:
        run = speed * time - 0.5 * p.acceleration * time * time
        ux, uy = p.velocity.x / speed, p.velocity.y / speed
        left = speed - p.acceleration * time
        moved = replace(p, position=court.keep_inside(
            Point(p.position.x + ux * run, p.position.y + uy * run), PULL_UP_INSIDE),
            velocity=Point(ux * left, uy * left))
    return replace(state, players=tuple(moved if q.id == player_id else q for q in state.players))




def turned(state: GameState, player_id: str, time: float) -> GameState:
    """The state after `player_id` has turned toward the rim for `time` seconds at his turn
    rate, as a holder does while he gathers (`target_heading`): the heading he releases with."""
    p = state.player(player_id)
    heading = turn_toward(p.heading, p.position.angle_to(state.basket), p.turn_rate * time)
    return replace(state, players=tuple(replace(q, heading=heading) if q.id == player_id else q
                                        for q in state.players))


def value_at(state: GameState, player_id: str, at: Point) -> float:
    """Expected points if the player shot from `at`, facing the rim, with everyone else
    where they stand."""
    p = state.player(player_id)
    moved = replace(p, position=at, heading=at.angle_to(state.basket))
    state = replace(state, players=tuple(moved if q.id == player_id else q for q in state.players))
    return shot_value(state, player_id)


def shot_value(state: GameState, player_id: str, squared: bool = False) -> float:
    """Expected points if the player shot now: the make (`shot_odds` x 2 or 3), the miss
    (MISS_VALUE under his team's glass call, what the glass gives back) and the foul (a
    fouled make adds a free throw, a fouled miss is two or three; sim/fouls.py); `squared`
    as if he faced the rim (a receiver squares up on the catch). Nothing from behind the
    backboard: no shot goes up from there (sim/shooting.py)."""
    if court.behind_backboard(state.player(player_id).position, state.basket):
        return 0.0
    if squared:
        p = state.player(player_id)
        turned = replace(p, heading=p.position.angle_to(state.basket))
        state = replace(state, players=tuple(turned if q.id == player_id else q
                                             for q in state.players))
    odds = shot_odds(state, player_id)
    shooter = state.player(player_id)
    miss = MISS_VALUE[state.glass[shooter.team]]
    return expected_points(odds, shooter) + carom_odds(odds) * miss


def _can_drive(state: GameState, holder: Player) -> bool:
    """Far enough out to attack, not already driving, and with his dribble alive."""
    rim = state.basket
    return (not state.ball.picked_up and holder.position.distance_to(rim) > DRIVE_FROM
            and holder.target.distance_to(rim) > DRIVE_STOP + 0.5)


POST_DECISIONS = DECISION_EVERY / DUEL_TICKS  # strip duels on the block until his next read
POST_DEFENDER_GAP = 3.0  # feet: where his man plays him on the block, goal side (a read's guess)
# `post_value` runs ahead of what a post touch realizes: catch values 1.2 / 1.4 / 1.75
# realized 1.31 / 1.35 / 1.51 pts a trip (1,146 touches, 96 computer games 2026-12-18), and
# a back-down takes clock. A post-up is worth `post_value` less POST_SHADE.
POST_SHADE = 0.15
# Off the ball it costs more: his man brings help into the lane, he stops spacing, and the
# entry may never come (0.54 to 0.76 touches a call). It must beat the possession going on
# by POST_CLOG as well.
POST_CLOG = 0.3


def post_options(state: GameState, holder: Player) -> dict[Command, float]:
    """A posting holder's moves (sim/post.py), in expected points:

    - the post shot (`Shoot`): `shot_value`; sim/shooting.py prices the hook or turnaround.
    - back down (`Drive`, dribble alive, more than DRIVE_FROM out): the look from where he
      expects to be at his next read, his man moved at `back_down_pace` (the bodies'
      push, sim/post.py) until then and given the same ground, kept if the ball is
      (POST_DECISIONS strips, priced at the share the defense comes up with: `DuelOdds.lost`).
    - drop step (dribble alive): `drop_beat` of a loose drive past his man, priced as
      `loose_drive_value` prices one (the look at the rim, the rest of the defense closed
      in and his man frozen, mapped to what loose drives realize), else the post shot,
      picked up.
    - face up: the squared-up look where he stands, or, out far enough, the share of a
      drive from it that beats his man (`drive_value`, nothing for the rest: the kick out
      is priced on its own)."""
    rim = state.basket
    shot = shot_value(state, holder.id)  # nothing from behind the board
    values: dict[Command, float] = {Shoot(holder.id): shot} if shot > 0.0 else {}
    defender = post_defender(state, holder)
    if not state.ball.picked_up and defender is not None:
        out = holder.position.distance_to(rim)
        if out > DRIVE_FROM:
            gain = back_down_pace(holder, defender) * DECISION_EVERY / TICK_HZ
            closer = short_of(holder.position, rim, max(DRIVE_FROM, out - gain))
            given = short_of(defender.position, rim, max(
                0.0, defender.position.distance_to(rim) - out + closer.distance_to(rim)))
            backed = replace(state, players=tuple(replace(defender, position=given)
                                                  if p.id == defender.id else p
                                                  for p in state.players))
            kept = (1.0 - duel_odds(defender, holder).lost) ** POST_DECISIONS
            values[Drive(holder.id)] = kept * value_at(backed, holder.id, closer)
        stop = drive_target(holder.position, rim)
        time = holder.position.distance_to(stop) / holder.max_speed
        closed = defended(state, holder, stop, time)
        spun = {holder.id: replace(holder, posting=False), defender.id: defender}
        past = replace(closed, players=tuple(spun.get(p.id, p) for p in closed.players))
        loose = LOOSE_BASE + LOOSE_SLOPE * value_at(past, holder.id, stop)  # as `loose_drive_value`
        p = drop_beat(state, holder, defender)
        values[PostMove(holder.id, "drop step")] = p * loose + (1 - p) * shot
    faced = replace(holder, posting=False)
    unposted = replace(state, players=tuple(faced if p.id == holder.id else p for p in state.players))
    face = shot_value(unposted, holder.id, squared=True)
    if _can_drive(unposted, faced):
        face = max(face, drive_value(unposted, faced, 0.0))
    values[PostMove(holder.id, "face up")] = face
    return values


def post_value(state: GameState, player: Player) -> float:
    """What a post-up is worth to `player` on the block where he stands: his best post
    move (`post_options`, the face up aside: that is not playing the post) as if he had
    the ball there with his dribble alive."""
    ball = BallHeld(holder=player.id)
    posted = replace(player, posting=True)
    there = replace(state, ball=ball,
                    players=tuple(posted if p.id == player.id else p for p in state.players))
    moves = post_options(there, posted)
    return max((v for o, v in moves.items() if o != PostMove(player.id, "face up")), default=0.0)


def _with_post_options(state: GameState, holder: Player,
                       values: dict[Command | None, float]) -> dict[Command | None, float]:
    """A posting holder plays the post (`post_options`) instead of driving; a holder who
    can post up (sim/post.py `can_post`, more than DRIVE_FROM out) may, worth his best
    post move shaded (POST_SHADE)."""
    if holder.posting:
        values = {o: v for o, v in values.items() if not isinstance(o, Drive | Shoot)}
        values.update(post_options(state, holder))
        return values
    if (state.ball.shot_at is None and holder.position.distance_to(state.basket) > DRIVE_FROM
            and can_post(state, holder) is None):
        values[PostUp(holder.id)] = post_value(state, holder) - POST_SHADE
    return values


def post_read(state: GameState, team: Team) -> list[Command]:
    """Off the ball, in a settled half court with nobody posting yet: the man (not the
    holder, nor a running play's cast, a screener, roller or cutter) whose post-up on the
    ball-side block (`post_value`, his man GOAL-side there) beats the possession going on
    (`rest_value`) by POST_CLOG, shaded (POST_SHADE), posts up, the best of them. On the
    decision cadence. Not when only a three will do (endgame.needs_three)."""
    if (state.offense is not team or not isinstance(state.ball, BallHeld) or state.transition
            or state.tick % DECISION_EVERY or not in_frontcourt(state, state.player(state.ball.holder))
            or any(p.posting for p in state.team(team))
            or endgame.needs_three(state, team, TICK_HZ)):  # a post-up is a two
        return []
    cast = state.play.cast if state.play is not None else ()
    rest = rest_value(state)
    best: tuple[float, str] | None = None
    for mate in state.team(team):
        if (mate.id == state.ball.holder or mate.id in cast or mate.screen_for or mate.rolling
                or mate.target.distance_to(state.basket) <= CUT_STOP + 0.5):
            continue
        there = _on_the_block(state, mate)
        value = post_value(there, there.player(mate.id))
        if value - POST_SHADE > rest + POST_CLOG and (best is None or value > best[0]):
            best = (value, mate.id)
    if best is None:
        return []
    log.debug("tick %d %s posts up: %.2f xP on the block", state.tick, best[1], best[0])
    return [PostUp(best[1])]


def _on_the_block(state: GameState, mate: Player) -> GameState:
    """`mate` on his post spot, his man (in man; else the defender nearest the spot)
    POST_DEFENDER_GAP off him toward the rim."""
    spot = post_spot(state, mate)
    man = next((d for d in state.team(mate.team.opponent)
                if d.assignment == mate.id and plays_man(state, d)), None)
    if man is None:
        man = min(state.team(mate.team.opponent), key=lambda d: d.position.distance_to(spot))
    guard = short_of(spot, state.basket, spot.distance_to(state.basket) - POST_DEFENDER_GAP)
    moved = {mate.id: replace(mate, position=spot), man.id: replace(man, position=guard)}
    return replace(state, players=tuple(moved.get(p.id, p) for p in state.players))


def _outlet(state: GameState, holder: str) -> Pass | None:
    """The outlet pass, if it is on and the 1 is there for it with a clean lane."""
    if not wants_outlet(state):
        return None
    one = state.player(outlet_man(state, state.offense))
    spot = outlet_spot(state, state.player(holder).position.y)
    if one.position.distance_to(spot) > OUTLET_READY:
        return None
    if lane_risk(state, holder, one.id, TICK_HZ) is not None \
            or _over_half_court(state, state.player(holder), one):
        return None
    return Pass(holder, one.id)


# The coaches' families of calls, as the scout records them.
ALIGNMENT, PACE, PLAY, GLASS = "alignment", "pace", "play", "glass"  # on offense
SIDE = "screen side"  # on offense: True, a ball screen flipped before it set; False, none
SCHEME, PRESSURE, COVERAGE, BREAK = "scheme", "pressure", "coverage", "break"  # on defense
# defensive calls the scout does not record
HELP, DOUBLE, MATCHUP, PICKUP = "help", "double", "matchup", "pickup"
NO_PLAY = "no play"  # the play family's option of calling none

# The coach's short memory of a play (`DefensiveCoach.read_play`).
MEMORY = 3  # the last this many trips of a play against one coverage
READ_PATIENCE = 2  # good looks among them that burn the coverage for that play
GOOD_LOOK = 1.35  # expected points: a trip at or above this hurt (OWN_PAR + 0.12)
LOAD_AFTER = 2  # coverages burned for a play before the coach loads up help on it
# Placeholder: a three rating at or above this is picked up high from the opening call
# (about 1 player in 20, RATING_SD 0.15); everyone else is met at the arc.
DANGEROUS_THREE = 0.8
# Placeholder: points a deny gives up each time its man could have caught an open three: the
# help his defender no longer gives (sim/help.py `free`) and the back-cut he invites. With
# OWN_PAR 1.23, a three rating of about 0.74 or better is denied (1 player in 13, random rosters).
DENY_COST = 0.15
HIGHER = {Pickup.ARC: Pickup.HIGH, Pickup.HIGH: Pickup.HALF}  # a three answer's next pickup


@dataclass(frozen=True)
class Trip:
    """One possession of the other team's play, as the defending scout saw it."""

    coverage: Coverage
    points: float  # expected points


class Damage(StrEnum):
    """How a good look (GOOD_LOOK or better) against the defense came about."""

    MISMATCH = "mismatch"  # under a switch, by a man switched onto in the trip
    ROLLER = "roller"  # a two by a man who set a screen in the trip
    DOWNHILL = "downhill"  # any other two: a drive or a cut to the rim
    THREE = "three"  # a three


@dataclass(frozen=True)
class Defended:
    """One defensive possession, as the scout saw it: its expected points and the first
    good look in it (`damage`, by `shooter`), if any."""

    points: float
    damage: Damage | None = None
    shooter: str | None = None
PRIOR_POSSESSIONS = 36.0  # (sd per possession 0.48 / spread of true option values 0.08)**2
LEARN_K = 40.0  # weight multiplier e**(k x edge in expected points per possession)


@dataclass
class Tally:
    """One family's record in this game: for each option, the possessions played with it
    in force and the expected points they yielded. `prior` is the possessions the team's
    mean counts for in each option's (`lean`)."""

    possessions: Counter = field(default_factory=Counter)
    points: Counter = field(default_factory=Counter)
    prior: float = PRIOR_POSSESSIONS

    def add(self, option, points: float) -> None:
        self.possessions[option] += 1
        self.points[option] += points

    def lean(self, weights: dict, sign: float = 1.0, key=lambda option: option) -> dict:
        """`weights` (the prior: roster fit, coach tendency) times
        e**(sign x LEARN_K x (the option's mean - the team's mean)). Each option's mean is
        shrunk toward the team's by `prior` possessions, so a short record leans little and
        an untried option not at all. The team's mean is the plain mean of the record: only
        differences between options lean, never the team's level (shrinking the team's mean
        toward a league mean would make every option's edge grow with its use, and so lean
        against the most-used option whenever the team sits above the league).
        `sign` -1 favours fewer points (defense); `key` maps an option to its record."""
        total = sum(self.possessions.values())
        if total == 0:
            return dict(weights)
        team = sum(self.points.values()) / total
        leaned = {}
        for option, weight in weights.items():
            k = key(option)
            mean = (self.prior * team + self.points[k]) / (self.prior + self.possessions[k])
            leaned[option] = weight * math.exp(sign * LEARN_K * (mean - team))
        return leaned


OFFENSE_FAMILIES = (ALIGNMENT, PACE, PLAY, GLASS, SIDE)


def glass_tally() -> Tally:
    """The glass record: a net of two possessions, with about twice the variance of one
    (measured sd 0.70 against 0.50), so twice the prior possessions."""
    return Tally(prior=2 * PRIOR_POSSESSIONS)


@dataclass
class Scout:
    """Watches the game for `team` and keeps a `Tally` per family of calls: what each
    alignment, pace and play yielded on its possessions, and what each scheme, pressure,
    coverage and break defense allowed on the other team's. Coverage has a second record
    per play faced, under `(COVERAGE, play name)`, so the coach can re-cover a play it has
    seen (`DefensiveCoach`), and the play's `trips` in order, for the coach's short memory.

    A possession's yield is its expected points: for every shot taken in it, the make odds
    at release (`shot_odds`) times its value, with the free throws a foul brings
    (`expected_points`). A turnover yields 0. Its mean is the points
    scored, without the luck of the make or miss, which a game is too short to average out
    (measured: sd 0.49 per possession against 1.25 for points). The calls in force are read
    from the state when the possession ends; the play is the one run in it, or NO_PLAY if
    the ball was brought up without one.

    The glass call pays on one end and costs on the other: an own possession with a missed
    shot is filed under the glass call in force at its first miss, valued at its expected
    points minus those of the other team's next possession (offensive boards won against
    transition points allowed). Possessions without a miss never brought the glass into play.
    """

    team: Team
    tallies: dict[str, Tally] = field(
        default_factory=lambda: defaultdict(Tally, {GLASS: glass_tally()}))
    last: GameState | None = None
    expected: float = 0.0  # expected points so far in the current possession
    trips: dict[str, list[Trip]] = field(default_factory=lambda: defaultdict(list))
    defended: list[Defended] = field(default_factory=list)  # every defensive possession
    own: list[float] = field(default_factory=list)  # every own possession's expected points
    nets: list[float] = field(default_factory=list)  # every glass net, in order
    damage: tuple[Damage, str] | None = None  # the current one's first good look
    screeners: set[str] = field(default_factory=set)  # who set a screen in it
    switched: set[str] = field(default_factory=set)  # who was switched onto in it
    play: str | None = None  # the play run in the current possession, if any (either side)
    flipped_early: bool | None = None  # its ball screens (SIDE); None: none set or flipped
    missed_with: Glass | None = None  # the glass call at the first miss of an own possession
    glass_owed: tuple[Glass, float] | None = None  # (call, own expected points) to net

    def watch(self, state: GameState) -> None:
        """See one more tick; call with every state, in order."""
        before, self.last = self.last, state
        if before is None or state.tick == before.tick:
            return
        ball = state.ball
        if state.offense is not self.team and state.possession == before.possession:
            self._see_defending(before, state)
        shot = shot_launched(ball, state.tick)
        if shot is not None:
            shooter, points = shot
            # the step takes the shot on its own tick (a screen's hold may end on it)
            look = expected_points(shot_odds(replace(before, tick=state.tick), shooter),
                                   before.player(shooter))
            self.expected += look
            if state.offense is not self.team and look >= GOOD_LOOK and self.damage is None:
                self.damage = (self._damage(before, shooter, points), shooter)
        if (isinstance(ball, BallLoose) and not isinstance(before.ball, BallLoose)
                and not ball.race and state.offense is self.team and self.missed_with is None):
            self.missed_with = state.glass[self.team]
        if state.possession != before.possession:
            self._close(before)
        elif state.offense is self.team:
            self._see_screens(before, state)
        if state.play is not None:
            self.play = state.play.play.name
        elif state.offense is self.team and self.play is None and settled(state):
            self.play = NO_PLAY

    def _see_screens(self, before: GameState, state: GameState) -> None:
        """Note whether its ball screens went to the other side before they set (SIDE): a
        flip of an unset screen, by either lever (the user's key, `IceRead.early`); a flip
        of a set one is a read of the defense, not a side."""
        for p in state.team(self.team):
            was = before.player(p.id)
            if p.screen_flipped and not was.screen_flipped and not was.screen_set:
                self.flipped_early = True
            elif p.screen_set and self.flipped_early is None and ball_screen(state, p):
                self.flipped_early = False

    def _see_defending(self, before: GameState, state: GameState) -> None:
        """Note the screeners, and, under a switch, the men switched onto."""
        self.screeners |= {p.id for p in state.team(state.offense) if p.screen_set}
        if state.calls.coverage(self.team) is not Coverage.SWITCH:
            return
        for d in state.team(self.team):
            was = before.player(d.id).assignment
            if d.assignment is not None and was is not None and d.assignment != was:
                self.switched.add(d.assignment)

    def _damage(self, state: GameState, shooter: str, points: int) -> Damage:
        """`Damage`, in that order of precedence."""
        if shooter in self.switched and state.calls[self.team] is Scheme.MAN:
            return Damage.MISMATCH
        if points == 3:
            return Damage.THREE
        return Damage.ROLLER if shooter in self.screeners else Damage.DOWNHILL

    def _close(self, state: GameState) -> None:
        """Record the possession that `state` (its last tick) ends."""
        if state.offense is self.team:
            options = {ALIGNMENT: alignment_set(state.alignment[self.team]),
                       PACE: state.pace[self.team], PLAY: self.play,
                       SIDE: self.flipped_early}
            self.own.append(self.expected)
        else:
            calls = state.calls
            options = {SCHEME: calls[self.team], PRESSURE: calls.pressure(self.team),
                       COVERAGE: calls.coverage(self.team), BREAK: calls.break_defense(self.team)}
            if self.play is not None:  # the coverage against the play faced
                options[COVERAGE, self.play] = calls.coverage(self.team)
                self.trips[self.play].append(Trip(calls.coverage(self.team), self.expected))
            damage, shooter = self.damage or (None, None)
            self.defended.append(Defended(self.expected, damage, shooter))
        for family, option in options.items():
            if option is not None:
                self.tallies[family].add(option, self.expected)
        log.debug("%s scout: possession %d (%s) yielded %.2f with %s", self.team,
                  state.possession, state.offense, self.expected, options)
        self._net_glass(state)
        self.expected, self.play, self.missed_with = 0.0, None, None
        self.flipped_early = None
        self.damage, self.screeners, self.switched = None, set(), set()

    def _net_glass(self, state: GameState) -> None:
        """Owe the glass call an own possession with a miss; pay it with the next one."""
        if state.offense is self.team:
            owed = None if self.missed_with is None else (self.missed_with, self.expected)
            self.glass_owed = owed
        elif self.glass_owed is not None:
            glass, own = self.glass_owed
            self.tallies[GLASS].add(glass, own - self.expected)
            self.nets.append(own - self.expected)
            log.debug("%s scout: %s netted %.2f", self.team, glass, own - self.expected)
            self.glass_owed = None

    def lean(self, family: str, weights: dict, key=lambda option: option) -> dict:
        """`weights` leaned by the family's record (`Tally.lean`): toward more points on
        offense, fewer on defense."""
        sign = 1.0 if family in OFFENSE_FAMILIES else -1.0
        return self.tallies[family].lean(weights, sign, key)


def _lean(scout: Scout | None, family: str, weights: dict, key=lambda option: option) -> dict:
    return weights if scout is None else scout.lean(family, weights, key)


def alignment_set(name: str) -> str:
    """The set an alignment belongs to: a left twin and its right set are one set."""
    return name.removesuffix(" left")


OWN_PAR = 1.23  # expected points per own possession (computer vs computer, measured)
GLASS_PAR = 0.15  # a glass net in the same games (measured)
TRIP_SD = 0.70  # one possession's expected points (see `Scout`; measured)
GLASS_SD = 0.80  # one glass net (see `glass_tally`; measured)
FAILING_AFTER = 4  # trips a call is given before it can be judged
FAILING_Z = 1.5  # placeholder: standard errors under par at which a call is failing


def failing(trips: list[float], par: float, sd: float) -> bool:
    """Whether the `trips` played under a call (since it was made) sit FAILING_Z standard
    errors under `par`, after at least FAILING_AFTER of them: a reason to change it, where
    a fresh draw is not. Measured against a par, not the team's record, because a call
    that alone has been played is all of the team's record."""
    n = len(trips)
    return n >= FAILING_AFTER and (sum(trips) / n - par) * math.sqrt(n) / sd < -FAILING_Z


def level(trips: list[float]) -> float:
    """A team's expected points per possession in this game, shrunk toward the league's
    OWN_PAR by PRIOR_POSSESSIONS: the broad expectation, tuned by the game."""
    return (PRIOR_POSSESSIONS * OWN_PAR + sum(trips)) / (PRIOR_POSSESSIONS + len(trips))


def glass_par(scout: Scout) -> float:
    """The par for a glass net in this game: the league's GLASS_PAR, moved by how far this
    game's two offenses (`level`) sit from the league. A net is own expected points less
    the other team's next possession, so an offense that scores well all game, half court
    included, raises what a glass call must net to be failing it, and a strong own offense
    raises it the other way."""
    theirs = level([trip.points for trip in scout.defended])
    return GLASS_PAR + (level(scout.own) - OWN_PAR) - (theirs - OWN_PAR)


def replacement(scout: Scout, family: str, weights: dict, current,
                key=lambda option: option):
    """The option to change a failing call to: of the others (by `key`) whose record in
    this game is no worse than the current's (an untried one is even), the one that leans
    best by `weights` and record (`Scout.lean`); None if there is none."""
    record = scout.lean(family, {**{o: 1.0 for o in weights}, current: 1.0}, key)
    leaned = scout.lean(family, weights, key)
    others = [o for o in weights if key(o) != key(current) and record[o] >= record[current]]
    return max(others, key=leaned.get, default=None)


PLAY_RATE = 0.5  # placeholder share of possessions that start with a called play
SIDE_WEIGHTS = {False: 0.75, True: 0.25}  # placeholder: flip a play's first ball screen early
GLASS_WEIGHTS = {Glass.CRASH: 0.25, Glass.BALANCE: 0.5, Glass.BACK: 0.25}  # placeholder


@dataclass
class OffensiveCoach:
    """Calls a half-court play (not a transition one) from `playbook`, or none, once per
    `team` possession, when the ball has been brought up and its holder is not on his way to
    the rim: a ball screen sent to a man already driving is spent before it is set (user log
    compoffense02.jsonl, tick 5106: a high pick and roll called on away-2's drive ended the
    next tick; computer games: 194 of 528 ball-screen plays were called mid-drive, and 123
    of them ended within a second); who comes for a hand-off in it is
    picked by his look off it (`pick_receivers`), as the user picks him. The tendency is a `play_rate`
    share of possessions with a play, spread evenly over the plays; with a `scout` it is
    leaned by what each choice has yielded in this game (`Scout.lean`). With the play he
    draws, by SIDE_WEIGHTS leaned the same way, whether its first ball screen goes to the
    handler's other side (`flip_in`): his screener flips it before it sets (`IceRead`),
    with the user's lever, Shift-F during the play.

    The glass call is made at the first such possession, by `glass_weights` leaned by the
    roster (`glass_lean`) and the record, and kept until its nets since then fail
    (`failing` against this game's `glass_par`); then it goes to the `replacement`. Without a scout it
    is kept."""

    team: Team
    play_rate: float = PLAY_RATE
    playbook: dict[str, Play] = field(default_factory=load_playbook)
    glass_weights: dict[Glass, float] = field(default_factory=lambda: dict(GLASS_WEIGHTS))
    scout: "Scout | None" = None
    last_possession: int = 0
    glass_opened: bool = False
    glass_since: int = 0  # the scout's glass nets before the call in force
    flip_in: int | None = None  # the possession whose first ball screen he flips early
    reads: list[CoachRead] = field(default_factory=list)  # why he changed calls, for the log

    def call(self, state: GameState, rng: random.Random) -> list[Command]:
        if state.offense is not self.team or state.possession == self.last_possession:
            return []
        if not settled(state) or on_a_drive(state, state.player(state.ball.holder)):
            return []
        self.last_possession = state.possession
        calls: list[Command] = []
        glass = self.glass(state, rng)
        if glass is not None and glass is not state.glass[self.team]:
            calls.append(SetGlass(self.team, glass))
        half_court = {p.name: p for p in self.playbook.values() if not p.transition}
        if not half_court:
            return calls
        weights = {NO_PLAY: 1.0 - self.play_rate,
                   **{name: self.play_rate / len(half_court) for name in half_court}}
        weights = _lean(self.scout, PLAY, weights)
        plays = {name: w for name, w in weights.items() if name != NO_PLAY}
        if rng.random() < sum(plays.values()) / sum(weights.values()):
            play = half_court[_pick(plays, rng)]
            calls.append(CallPlay(self.team, play, receivers=pick_receivers(state, play)))
            if _pick(_lean(self.scout, SIDE, SIDE_WEIGHTS), rng):
                self.flip_in = state.possession
        return calls

    def glass(self, state: GameState, rng: random.Random) -> Glass | None:
        """The opening glass call, or a change for a failing one; None to keep it."""
        weights = glass_lean(self.glass_weights, state.team(self.team))
        if not self.glass_opened:
            self.glass_opened = True
            return _pick(_lean(self.scout, GLASS, weights), rng)
        if self.scout is None:
            return None
        nets = self.scout.nets[self.glass_since:]
        if not failing(nets, glass_par(self.scout), GLASS_SD):
            return None
        self.glass_since = len(self.scout.nets)
        current = state.glass[self.team]
        glass = replacement(self.scout, GLASS, weights, current)
        reason = (f"glass {current} failing: {sum(nets) / len(nets):.2f} net over "
                  f"{len(nets)}")
        log.info("%s %s: %s", self.team, reason, glass or "nothing better")
        if glass is not None:
            self.reads.append(coach_read(state, self.team, [SetGlass(self.team, glass)], reason))
        return glass


GLASS_K = 6.0  # crash weight multiplier e**(k x (team crash rating - average)); back: the inverse


def glass_lean(weights: dict[Glass, float], players: tuple[Player, ...]) -> dict[Glass, float]:
    """The coach's glass tendency leaned by the roster: a team that rebounds and plays hard
    (mean of rebounding and motor) crashes more and gets back less; even when average."""
    crash = sum(p.profile.rebounding + p.profile.motor for p in players) / (2 * len(players))
    lean = {Glass.CRASH: tilt(crash, GLASS_K), Glass.BACK: tilt(crash, -GLASS_K)}
    return {g: w * lean.get(g, 1.0) for g, w in weights.items()}


ZONE_RATE = 0.3  # placeholder share of defensive possessions played in a 2-3 zone
PRESSURE_WEIGHTS = {Pressure.PACK: 0.2, Pressure.NORMAL: 0.6, Pressure.PRESS: 0.2}  # placeholder
COVERAGE_WEIGHTS = {Coverage.DROP: 0.45, Coverage.HEDGE: 0.2, Coverage.SWITCH: 0.2,
                    Coverage.ICE: 0.15, Coverage.BLITZ: 0.5}  # placeholder; the blitz as leaned
# The PnR threat (`pnr_threat`) at which a blitz would allow as many points as the better of
# drop and switch. Measured 2027-01-01 (forced coverages, 64 games a coverage): no break-even
# in the range rosters reach (threat 0.97-1.44; blitz never below the better of the two), so
# it sits just past the top and the proactive blitz is about never. BLITZ_WIDTH (placeholder)
# is how sharply the lean turns on around it.
BLITZ_EVEN = 1.45
BLITZ_WIDTH = 0.03
# The damage that shows a handler beating a coverage: over a drop, the pull-up three; against
# a switch, the iso (the man switched onto him, or his drive).
EXPLOITS = {Coverage.DROP: (Damage.THREE,), Coverage.SWITCH: (Damage.MISMATCH, Damage.DOWNHILL)}
PULL_UP_FROM = 17.0  # feet: the pull-up two a drop concedes, at the elbow
BREAK_WEIGHTS = {BreakDefense.NORMAL: 0.6, BreakDefense.GET_BACK: 0.2,
                 BreakDefense.PRESS: 0.2}  # placeholder
PUSH_GET_BACK = 3.0  # get back is this many times as likely against a team that pushes


def press_matchup(state: GameState, team: Team) -> tuple[Player, Player]:
    """(the `team` defender who picks up the ball, the handler he picks up) if `team` pressed
    now. The handler is the player the ball is with or headed to (`ball_man`), or the outlet
    man while the outlet is on; the picker is `team`'s player nearest him, as the press
    itself does (`transition.press_break`)."""
    other = team.opponent
    if wants_outlet(state):
        handler = outlet_man(state, other)
    else:
        handler = ball_man(state) or outlet_man(state, other)
    man = state.player(handler)
    picker = min(state.team(team), key=lambda d: d.position.distance_to(man.position))
    return picker, man


def press_favour(state: GameState, team: Team) -> float:
    """How `team`'s press would fare on the ball (`press_matchup`): (strip odds / average) /
    (beat share / average) in that on-ball duel, the beat the bodies' race (`drive_beat`
    over DRIVE_BEAT, its even matchup). 1.0 for average players built alike."""
    picker, handler = press_matchup(state, team)
    odds = duel_odds(picker, handler)
    return (odds.strip / BASE_STRIP) / (drive_beat(picker, handler) / DRIVE_BEAT)


def pnr_threat(state: GameState, team: Team, handler: Player) -> float:
    """What `handler` makes of a ball screen against `team`'s coverages other than a blitz,
    in expected points: the worse for him of
    - drop: the big sits back and his man trails, so the pull-up is his (the better of his
      open three, `open_three_value`, and his open pull-up two at PULL_UP_FROM), and
    - switch: the iso against the man switched onto him, the one who stops him worst
      (`stop_odds`): a beaten man is a drive past its man (LOOSE_BASE, LOOSE_SLOPE on his
      open look at the rim), else the possession goes on (REST_PAR).
    High only for a handler who is both a shooter and a driver: either coverage holds the
    rest."""
    profile = handler.profile
    pull_up_two = 2.0 * open_two(PULL_UP_FROM) * skill_factor(profile, "mid", PULL_UP_FROM)
    drop = max(open_three_value(profile), pull_up_two)
    own = guarding_now(state, team, handler)
    beat = max(stop_odds(d, handler) for d in state.team(team) if d.id != own.id)
    rim = 2.0 * open_two(0.0) * skill_factor(profile, "rim", 0.0)
    switch = beat * (LOOSE_BASE + LOOSE_SLOPE * rim) + (1.0 - beat) * REST_PAR
    return min(drop, switch)


def blitz_favour(state: GameState, team: Team) -> float:
    """The blitz's lean on `team`'s coverage tendency: a logistic in the other team's most
    threatening called handler's `pnr_threat` about BLITZ_EVEN, where a blitz and the
    better of drop and switch allow the same: about 0 below it, toward 1 above."""
    other = team.opponent
    threat = max(pnr_threat(state, team, state.player(f"{other}-{slot}"))
                 for slot in state.handlers[other])
    return 1.0 / (1.0 + math.exp(-(threat - BLITZ_EVEN) / BLITZ_WIDTH))


def coverage_lean(weights: dict[Coverage, float], state: GameState,
                  team: Team) -> dict[Coverage, float]:
    """The coach's screen-coverage tendency leaned by the matchup: the blitz by
    `blitz_favour`, so only a handler who beats both drop and switch is blitzed."""
    lean = {Coverage.BLITZ: blitz_favour(state, team)}
    return {c: w * lean.get(c, 1.0) for c, w in weights.items()}


def break_lean(weights: dict[BreakDefense, float], state: GameState,
               team: Team) -> dict[BreakDefense, float]:
    """The coach's break tendency leaned by the matchup: the press by `press_favour`, get
    back by PUSH_GET_BACK when the other team pushes."""
    pushing = state.pace[team.opponent] is Pace.PUSH
    lean = {BreakDefense.PRESS: press_favour(state, team),
            BreakDefense.GET_BACK: PUSH_GET_BACK if pushing else 1.0}
    return {b: w * lean.get(b, 1.0) for b, w in weights.items()}


@dataclass
class DefensiveCoach:
    """Calls a scheme, a pressure, a screen coverage, a break defense and help for `team`,
    and keeps them until he has a reason to change one.

    The opening call, at his first defensive possession (`open`), draws each from the
    coach's tendencies (`zone_rate`, `pressure_weights`, `coverage_weights`,
    `break_weights`, `help`: placeholders for the coach model); the coverage is leaned by
    `coverage_lean` (the blitz by the best handler), the break by `break_lean`, and with a `scout` each but help by the points it has allowed in this
    game (`Scout.lean`); an opponent whose three rating is DANGEROUS_THREE or better is
    picked up high (`open_pickups`); the one whose open three beats the possession going
    on by more than a deny costs is denied (`open_deny`). After that he changes a call
    only for a reason:
    - the other team changes its pace: the break call that leans best (`rebreak`);
    - the same `Damage` hurt him `patience` times in the last MEMORY trips since his last
      change: he answers it (`read_damage`, `counter`);
    - the other team calls a play the scout has seen hurt a coverage (`read_play`).
    `patience` also counts the good looks a play needs against a coverage to burn it.
    """

    team: Team
    zone_rate: float = ZONE_RATE
    pressure_weights: dict[Pressure, float] = field(default_factory=lambda: dict(PRESSURE_WEIGHTS))
    coverage_weights: dict[Coverage, float] = field(default_factory=lambda: dict(COVERAGE_WEIGHTS))
    break_weights: dict[BreakDefense, float] = field(default_factory=lambda: dict(BREAK_WEIGHTS))
    help: Help = Help.NORMAL
    patience: int = READ_PATIENCE
    scout: "Scout | None" = None
    last_possession: int = 0
    read_possession: int = 0  # the last possession whose play the coach read
    opened: bool = False  # the opening call is made
    pace_seen: Pace | None = None  # the other team's pace at his last break call
    since: int = 0  # the scout's defended trips before his last change are forgotten
    help_held: bool = False  # a damage answer set his help: a play read does not undo it
    reads: list[CoachRead] = field(default_factory=list)  # why he changed calls, for the log

    def call(self, state: GameState, rng: random.Random) -> list[Command]:
        if state.offense is self.team:
            return []
        if state.possession == self.last_possession:
            return self.read_play(state, rng)
        self.last_possession = state.possession
        if not self.opened:
            self.opened = True
            return self.open(state, rng)
        return self.rebreak(state) + self.read_damage(state)

    def open(self, state: GameState, rng: random.Random) -> list[Command]:
        """The opening call: each family drawn from the tendencies, leaned."""
        self.pace_seen = state.pace[self.team.opponent]
        schemes = _lean(self.scout, SCHEME, {Scheme.ZONE_2_3: self.zone_rate,
                                             Scheme.MAN: 1.0 - self.zone_rate})
        zone = schemes[Scheme.ZONE_2_3] / sum(schemes.values())
        scheme = Scheme.ZONE_2_3 if rng.random() < zone else Scheme.MAN
        pressure = _pick(_lean(self.scout, PRESSURE, self.pressure_weights), rng)
        coverage = _pick(_lean(self.scout, COVERAGE,
                               coverage_lean(self.coverage_weights, state, self.team)), rng)
        break_call = _pick(_lean(self.scout, BREAK,
                                 break_lean(self.break_weights, state, self.team)), rng)
        calls: list[Command] = []
        if scheme is not state.calls[self.team]:
            calls.append(SetDefense(self.team, scheme))
        if pressure is not state.calls.pressure(self.team):
            calls.append(SetPressure(self.team, pressure))
        if coverage is not state.calls.coverage(self.team):
            calls.append(SetCoverage(self.team, coverage))
        if break_call is not state.calls.break_defense(self.team):
            calls.append(SetBreakDefense(self.team, break_call))
        if self.help is not state.calls.help(self.team):
            calls.append(SetHelp(self.team, self.help))
        return calls + self.open_pickups(state) + self.open_deny(state)

    def open_pickups(self, state: GameState) -> list[Command]:
        """Pick up high each opponent whose three rating is DANGEROUS_THREE or better; the
        rest at the arc. A call per man that differs from the one in force."""
        calls: list[Command] = []
        shooters = []
        for man in state.team(self.team.opponent):
            slot = _slot_of(man.id)
            dangerous = man.profile.three >= DANGEROUS_THREE
            pickup = Pickup.HIGH if dangerous else Pickup.ARC
            shooters += [f"{man.id} ({man.profile.three:.2f})"] if dangerous else []
            if pickup is not state.pickups[self.team][slot - 1]:
                calls.append(SetPickup(self.team, slot, pickup))
        if calls:
            reason = (f"three rating {DANGEROUS_THREE:.2f} or better: "
                      f"{', '.join(shooters) or 'nobody'}")
            self.reads.append(coach_read(state, self.team, calls, reason))
        return calls

    def open_deny(self, state: GameState) -> list[Command]:
        """Deny the opponent off the ball (not a handler in force) whose open three
        (`open_three_value`) beats the possession going on (OWN_PAR) by the most, if by
        more than the deny costs (DENY_COST); else no deny. A call only if it differs
        from the one in force."""
        handlers = state.handlers[self.team.opponent]
        shooters = [m for m in state.team(self.team.opponent) if _slot_of(m.id) not in handlers]
        best = max(shooters, key=lambda m: open_three_value(m.profile), default=None)
        edge_ = -math.inf if best is None else open_three_value(best.profile) - OWN_PAR
        slot = _slot_of(best.id) if edge_ > DENY_COST else None
        if slot == state.calls.deny(self.team):
            return []
        calls: list[Command] = [SetDeny(self.team, slot)]
        if slot is not None:
            reason = (f"{best.id}'s open three {open_three_value(best.profile):.2f} xP beats "
                      f"par {OWN_PAR} by more than the deny's {DENY_COST}")
            self.reads.append(coach_read(state, self.team, calls, reason))
        return calls

    def rebreak(self, state: GameState) -> list[Command]:
        """If the other team's pace has changed, the break call that leans best by his
        tendency, the matchup and the record: a reason, so not a draw."""
        pace = state.pace[self.team.opponent]
        if pace is self.pace_seen:
            return []
        self.pace_seen = pace
        leaned = _lean(self.scout, BREAK, break_lean(self.break_weights, state, self.team))
        call = max(leaned, key=leaned.get)
        if call is state.calls.break_defense(self.team):
            return []
        return [SetBreakDefense(self.team, call)]

    def read_damage(self, state: GameState) -> list[Command]:
        """If one kind of `Damage` has hurt him `patience` times in the scout's last MEMORY
        defended trips since his last change, answer it (`counter`) and start counting
        afresh, whether or not he had an answer left."""
        if self.scout is None:
            return []
        trips = self.scout.defended[self.since:][-MEMORY:]
        hits = Counter(t.damage for t in trips if t.damage is not None)
        kind = next((k for k, n in hits.items() if n >= self.patience), None)
        if kind is None:
            return []
        self.since = len(self.scout.defended)
        shooters = {t.shooter for t in trips if t.damage is kind}
        calls = self.counter(kind, shooters, state)
        self.help_held = self.help_held or any(isinstance(c, SetHelp) for c in calls)
        hurt = ", ".join(f"{t.points:.2f}" for t in trips if t.damage is kind)
        reason = (f"{kind} damage by {', '.join(sorted(shooters))} in {self.patience} of the "
                  f"last {len(trips)} trips (xP {hurt})"
                  + ("" if calls else ": no answer left"))
        log.info("%s %s", self.team, reason)
        if calls:
            self.reads.append(coach_read(state, self.team, calls, reason))
        return calls

    def counter(self, kind: Damage, shooters: set[str], state: GameState) -> list[Command]:
        """The first of his `answers` to the damage that changes a call to one whose
        record in this game is no worse than the call in force (`_no_worse`); none if
        every answer is spent or known worse."""
        for family, option in self.answers(kind, shooters, state):
            current = self._call(family, state)
            if option != current and self._no_worse(family, option, current):
                return [self._command(family, option)]
        return []

    def answers(self, kind: Damage, shooters: set[str],
                state: GameState) -> list[tuple[str, object]]:
        """His answers to one kind of damage, (family, call) in order (placeholder table).
        First: if one of their called handlers did it all through the drop's or the
        switch's hole (`_exploited`), blitz him. Then:

        - downhill: in a zone, pack the paint, then go man. In man: off stay home, back to
          normal help first (stay home is what leaves the rim bare against shooters, and no
          screen coverage helps a drive off the catch); then cross-match the rim protector
          onto their worst shooter (`_cross_match`), so the low man is a shot blocker; then, if one man did it all and he
          is picked up above the arc, meet him at the arc again (met high, he has room to
          drive and help is further); then, if one man did it all, put the defender who
          stops him best on him (`stopper_for`); stop pressing shooters (tight on the ball
          is beaten off the dribble); the coverage whose record leans
          best of the others, blitz included (untried ones are even with the team's, so
          each gets a try); a zone, to pack it in; if one man did it all, double him;
          help one notch more.
        - roller: back to drop (the big walls off the roll); load up help (a tag).
        - mismatch: off the switch, to whichever of drop and hedge leans best.
        - three: call off a double (it leaves a shooter); help one notch less from load;
          a zone goes man; if one man did it all, pick him up a notch higher (`HIGHER`:
          high, then half court); press shooters; help one notch less from normal.
        """
        if self._exploited(kind, shooters, state):
            return [(COVERAGE, Coverage.BLITZ), *self._answers(kind, shooters, state)]
        return self._answers(kind, shooters, state)

    def _exploited(self, kind: Damage, shooters: set[str], state: GameState) -> bool:
        """One of the other team's called handlers did all the damage, in man, by the hole
        in the coverage in force (EXPLOITS: the pull-up three over a drop, the iso against
        a switch): the blitz takes the ball out of his hands first."""
        calls = state.calls
        if len(shooters) != 1 or calls[self.team] is not Scheme.MAN:
            return False
        if kind not in EXPLOITS.get(calls.coverage(self.team), ()):
            return False
        (shooter,) = shooters
        other = self.team.opponent
        return shooter.startswith(f"{other}-") and _slot_of(shooter) in state.handlers[other]

    def _answers(self, kind: Damage, shooters: set[str],
                 state: GameState) -> list[tuple[str, object]]:
        me, calls = self.team, state.calls
        man = calls[me] is Scheme.MAN
        coverage, help_ = calls.coverage(me), calls.help(me)
        if kind is Damage.DOWNHILL:
            if not man:
                return [(PRESSURE, Pressure.PACK), (SCHEME, Scheme.MAN)]
            steps = [(HELP, Help.NORMAL)] if help_ is Help.STAY_HOME else []
            cross = self._cross_match(state)
            steps += [(MATCHUP, cross)] if cross is not None else []
            if len(shooters) == 1:
                slot = _slot_of(next(iter(shooters)))
                if state.pickups[me][slot - 1] is not Pickup.ARC:
                    steps.append((PICKUP, (slot, Pickup.ARC)))
                matchup = self._matchup_answer(state, state.player(next(iter(shooters))))
                steps += [(MATCHUP, matchup)] if matchup is not None else []
            if calls.pressure(me) is Pressure.PRESS:
                steps.append((PRESSURE, Pressure.NORMAL))
            steps.append((COVERAGE, self._best_of(*(c for c in Coverage if c is not coverage))))
            steps.append((SCHEME, Scheme.ZONE_2_3))
            if len(shooters) == 1:
                (shooter,) = shooters
                steps.append((DOUBLE, int(shooter.rsplit("-", 1)[1])))
            return steps + [(HELP, Help.LOAD)]
        if kind is Damage.ROLLER:
            return ([(COVERAGE, Coverage.DROP)] if man else []) + [(HELP, Help.LOAD)]
        if kind is Damage.MISMATCH:
            return [(COVERAGE, self._best_of(Coverage.DROP, Coverage.HEDGE))]
        higher = []
        if len(shooters) == 1:
            slot = _slot_of(next(iter(shooters)))
            pickup = HIGHER.get(state.pickups[me][slot - 1])
            higher = [(PICKUP, (slot, pickup))] if pickup is not None else []
        return [(DOUBLE, None),
                *([(HELP, Help.NORMAL)] if help_ is Help.LOAD else []),
                (SCHEME, Scheme.MAN), *higher, (PRESSURE, Pressure.PRESS),
                *([(HELP, Help.STAY_HOME)] if help_ is Help.NORMAL else [])]

    def _cross_match(self, state: GameState) -> tuple[int, int] | None:
        """(defender slot, man slot): the rim protector (`rim_protector`) on their worst
        shooter from three, if that man shoots below average and his defender now protects
        the rim less. Sagged off him, the protector is the low man whenever that man is in
        the weak corner (sim/lowman.py; user, 2027-01-01: "put your 5 on the worst corner
        shooter and let the 5 be the lowman against a cross match")."""
        men = state.team(self.team.opponent)
        worst = min(men, key=lambda m: (m.profile.three, m.id))
        if worst.profile.three >= AVERAGE:
            return None
        protector = rim_protector(state, self.team)
        now = guarding_now(state, self.team, worst)
        if protector.id == now.id or rim_protection(protector) <= rim_protection(now):
            return None
        return _slot_of(protector.id), _slot_of(worst.id)

    def _matchup_answer(self, state: GameState, man: Player) -> tuple[int, int] | None:
        """(defender slot, man slot): the defender who stops `man` best (`stopper_for`), if
        he is not the one on him now (`guarding_now`)."""
        best = stopper_for(state, self.team, man)
        if best.id == guarding_now(state, self.team, man).id:
            return None
        return _slot_of(best.id), _slot_of(man.id)

    def _call(self, family: str, state: GameState):
        calls = state.calls
        return {SCHEME: calls[self.team], PRESSURE: calls.pressure(self.team),
                COVERAGE: calls.coverage(self.team), HELP: calls.help(self.team),
                DOUBLE: calls.double(self.team), MATCHUP: None, PICKUP: None}[family]

    def _command(self, family: str, option) -> Command:
        if family == MATCHUP:
            return SetMatchup(self.team, *option)
        if family == PICKUP:
            return SetPickup(self.team, *option)
        make = {SCHEME: SetDefense, PRESSURE: SetPressure, COVERAGE: SetCoverage,
                HELP: SetHelp, DOUBLE: SetDouble}[family]
        return make(self.team, option)

    def _no_worse(self, family: str, option, current) -> bool:
        """The option's record in this game leans him at least as well as the call in
        force (an untried one is even with the team's). Help, the double, matchups
        and pickups are not recorded: always."""
        if family not in (SCHEME, PRESSURE, COVERAGE):
            return True
        leaned = self.scout.lean(family, {option: 1.0, current: 1.0})
        return leaned[option] >= leaned[current]

    def _leans(self, coverage: Coverage) -> float:
        """How the coverage's record in this game leans him (1.0: even with the team's, or
        untried; more: it has allowed fewer points)."""
        return self.scout.lean(COVERAGE, {coverage: 1.0})[coverage]

    def _best_of(self, *coverages: Coverage) -> Coverage:
        """Of `coverages`, the one whose record leans best (the first, on a tie)."""
        return max(coverages, key=self._leans)

    def read_play(self, state: GameState, rng: random.Random) -> list[Command]:
        """Once per possession, when the other team calls a play this coach has seen.

        Short memory first: a coverage the play has burned (`burned`) is dropped for it,
        for one it has not burned, leaned by the record against the play and overall; if it
        has burned them all, the least bad by record. When the play has burned LOAD_AFTER
        coverages the coach also loads up help on it: the screen is not the answer, more
        bodies at the ball are.

        Otherwise the long record: re-pick among the current coverage and those whose
        record against the play beats it, leaned the same way. No record, or nothing
        better, no change: a coverage that has held the play is not traded for the coach's
        tendency. Loading up is skipped once a damage answer has set his help
        (`help_held`): threes hurting him outrank a play beating his screen coverages."""
        if state.play is None or self.read_possession == state.possession:
            return []
        self.read_possession = state.possession
        name = state.play.play.name
        family = (COVERAGE, name)
        if self.scout is None or not self.scout.tallies[family].possessions:
            return []
        current = state.calls.coverage(self.team)
        # his tendencies, and the coverage he is in (a damage answer may be outside them)
        tendency = coverage_lean(self.coverage_weights, state, self.team)
        tendency.setdefault(current, sum(tendency.values()) / len(tendency))
        burned = {c for c in tendency if self.burned(name, c)}
        record = self.scout.lean(family, {c: 1.0 for c in tendency})
        weights = self.scout.lean(family, _lean(self.scout, COVERAGE, tendency))
        if current in burned:
            fresh = {c: w for c, w in weights.items() if c not in burned}
            coverage = _pick(fresh, rng) if fresh else max(record, key=record.get)
        else:
            coverage = _pick({c: w for c, w in weights.items()  # beats it: not a rounding tie
                              if c is current or (record[c] > record[current]
                                                  and not math.isclose(record[c], record[current]))},
                             rng)
        calls: list[Command] = []
        if coverage is not current:
            calls.append(SetCoverage(self.team, coverage))
        if (len(burned) >= LOAD_AFTER and not self.help_held
                and state.calls.help(self.team) is not Help.LOAD):
            calls.append(SetHelp(self.team, Help.LOAD))
        if calls:
            beaten = ", ".join(f"{c} ({self.burned_by(name, c)})" for c in sorted(burned))
            reason = (f"{name} called; it has beaten {beaten}" if current in burned else
                      f"{name} called; {coverage}'s record against it beats {current}'s")
            log.debug("%s reads %s", self.team, reason)
            self.reads.append(coach_read(state, self.team, calls, reason))
        return calls

    def burned_by(self, play: str, coverage: Coverage) -> str:
        """The play's last MEMORY trips against `coverage`, as xP, e.g. "1.41 1.07 1.55"."""
        trips = [t.points for t in self.scout.trips[play] if t.coverage is coverage][-MEMORY:]
        return " ".join(f"{points:.2f}" for points in trips)

    def burned(self, play: str, coverage: Coverage) -> bool:
        """`patience` good looks (GOOD_LOOK) in the play's last MEMORY trips against
        `coverage`."""
        trips = [t.points for t in self.scout.trips[play] if t.coverage is coverage][-MEMORY:]
        return sum(points >= GOOD_LOOK for points in trips) >= self.patience


def _slot_of(player_id: str) -> int:
    return int(player_id.rsplit("-", 1)[1])


def open_three_value(profile: Profile) -> float:
    """Expected points of his catch-and-shoot three, open, above the break (sim/shooting.py:
    OPEN_THREE by his three rating's tilt, `skill_factor`)."""
    return 3.0 * OPEN_THREE["three"] * skill_factor(profile, "three", DEEP_THREE_FROM)


def stop_odds(defender: Player, man: Player) -> float:
    """`man`'s odds of beating `defender` by his better way at him, with `defender` set: off
    the dribble, the bodies' race on a drive (`drive_beat`: burst, handle against on-ball
    D), or in the post, the share of his run back a back-down keeps (sim/post.py
    `back_down_give`: braced mass, his post skill against the defender's on-ball D; two even
    bigs 0.2, as an even drive beats its man 0.21). Lower is better for the defense."""
    set_up = replace(defender, target=defender.position, velocity=Point(0.0, 0.0))
    return max(drive_beat(set_up, man), back_down_give(man, set_up))


def guarding_now(state: GameState, team: Team, man: Player) -> Player:
    """`team`'s defender on `man`: the one assigned to him, else the one called on him,
    else his own slot's (the matchup a new defense starts from)."""
    defenders = state.team(team)
    calls = state.matchups[team]
    slot = _slot_of(man.id)
    called = calls.index(slot) + 1 if slot in calls else slot
    return next((d for d in defenders if d.assignment == man.id),
                state.player(f"{team}-{called}"))


def rim_protection(defender: Player) -> float:
    """How well he protects the rim: his reach at the top of his jump (`hands.jump_reach`)
    by his timing (contest, as `shooting.blocks` tilts it)."""
    return jump_reach(defender) * tilt(defender.profile.contest, BLOCK_K)


def rim_protector(state: GameState, team: Team) -> Player:
    """`team`'s best rim protector (`rim_protection`)."""
    return max(state.team(team), key=lambda d: (rim_protection(d), d.id))


def stopper_for(state: GameState, team: Team, man: Player) -> Player:
    """`team`'s defender who stops `man` best (`stop_odds`); on a tie, the one on him now."""
    now = guarding_now(state, team, man)
    return min(state.team(team), key=lambda d: (stop_odds(d, man), d.id != now.id))


def call_label(command: Command) -> str:
    """A call command as "<family> <value>", e.g. "coverage hedge" (`SetCoverage`)."""
    if isinstance(command, SetMatchup):
        return f"matchup {command.defender} on {command.man}"
    if isinstance(command, SetPickup):
        return f"pickup {command.man} {command.pickup}"
    value = getattr(command, fields(command)[-1].name)
    return f"{type(command).__name__.removeprefix('Set').lower()} {value}"


def coach_read(state: GameState, team: Team, calls: list[Command], reason: str) -> CoachRead:
    return CoachRead(state.tick, str(team), [call_label(c) for c in calls], reason)


def _pick(weights: dict, rng: random.Random):
    options = list(weights)
    return rng.choices(options, weights=[weights[o] for o in options])[0]


# Expected points a trip against five out, the same roster in each (computer vs computer,
# both teams held in the set, 128 rosters, se ~.02; docs/working_plan.md). Post spots crowd
# the drives: a set pays for every man it puts inside.
ALIGNMENT_VALUE = {"five out": 0.0, "mid screen": -0.002, "one four high": -0.022,
                   "two-three high": -0.023, "four out one in": -0.035, "horns": -0.037,
                   "one three one": -0.041, "single stack": -0.063, "three out two in": -0.069,
                   "overload": -0.072, "one four low": -0.077, "box": -0.115,
                   "double stack": -0.138}
FIT_VALUE = 0.1  # points a trip per unit of `alignment_fit` (same games: 0.09 +- 0.13 points, 0.13 +- 0.06 xP)
ALIGNMENT_K = 20.0  # weight multiplier e**(k x value edge): a set worth 0.05 more is ~2.7x as likely
POST_WITHIN = 15.0  # feet from the rim: inside this a spot is a post spot, not a jumper. The
# high post (alignments.HIGH_POST, 14.5 ft: his foot above the free-throw line) is a post spot
PACE_K = 6.0  # push weight multiplier e**(k x (team motor - average))
AVERAGE_SPEED = 16.0  # ft/s: the league average top speed (sim/setup.py archetypes)


def spot_skill(profile: Profile, distance: float, angle: float) -> float:
    """How well a player suits an alignment spot (feet from the rim, degrees): his three
    or mid-range rating for a jumper spot, finishing and rebounding for a post spot."""
    if distance < POST_WITHIN:
        return (profile.finishing + profile.rebounding) / 2
    spot = spot_from_rim(court.LEFT_RIM, distance, angle)
    return profile.three if court.is_three_point(spot, court.LEFT_RIM) else profile.mid


def alignment_fit(players: list[Player], name: str) -> float:
    """Mean `spot_skill` of each slot's player at his spot in alignment `name`; `players`
    in slot order. AVERAGE for a roster of average players."""
    spots = ALIGNMENTS[name]
    return sum(spot_skill(p.profile, *spot) for p, spot in zip(players, spots, strict=True)) / 5


def alignment_value(players: list[Player], name: str) -> float:
    """What alignment `name` is worth to this roster against five out, in points a trip:
    the set's own (`ALIGNMENT_VALUE`) and how well the players fit its spots."""
    return (ALIGNMENT_VALUE[alignment_set(name)]
            + FIT_VALUE * (alignment_fit(players, name) - AVERAGE))


def alignment_weights(players: list[Player]) -> dict[str, float]:
    """Every alignment, weighted by what it is worth to the roster (`alignment_value`); a set
    with a left twin shares its weight between the two, so it is not called twice as often."""
    names = Counter(alignment_set(name) for name in ALIGNMENTS)
    return {name: math.exp(ALIGNMENT_K * alignment_value(players, name))
            / names[alignment_set(name)] for name in ALIGNMENTS}


def pace_weights(players: list[Player]) -> dict[Pace, float]:
    """Push against pull: even for an average team; motor and speed lean it to push."""
    motor = sum(p.profile.motor for p in players) / len(players)
    speed = sum(p.max_speed for p in players) / len(players) / AVERAGE_SPEED
    return {Pace.PUSH: tilt(motor, PACE_K) * speed, Pace.PULL: 1.0}


def _slot_order(state: GameState, team: Team) -> list[Player]:
    return sorted(state.team(team), key=lambda p: int(p.id.split("-")[1]))


HANDLER_RATINGS = ("handle", "passing", "awareness")  # placeholder: summed, equal weights


def best_handlers(players: list[Player]) -> tuple[int, int]:
    """The two slots whose players rate best as handlers (`HANDLER_RATINGS` summed),
    primary first; ties go to the lower slot, so an even roster keeps 1 and 2."""
    ranked = sorted(players, key=lambda p: -sum(getattr(p.profile, r) for r in HANDLER_RATINGS))
    first, second = (int(p.id.split("-")[1]) for p in ranked[:2])
    return first, second


def best_inbounder(state: GameState, team: Team) -> int | None:
    """`team`'s inbounder call: against a full-court press, the slot of its best passer
    other than the primary handler (he receives it): the throw-in is a pass the press
    reads, and a better passer's is quicker, truer and harder to hold (sim/passing.py,
    sim/lanes.py); ties go to the lower slot. Otherwise None, the default: the man nearest
    the rim gets it in soonest (sim/inbound.py `inbound_pair`)."""
    if state.calls.break_defense(team.opponent) is not BreakDefense.PRESS:
        return None
    first = primary(state, team)
    mates = [p for p in _slot_order(state, team) if p.id != first]
    return _slot_of(max(mates, key=lambda p: p.profile.passing).id)


@dataclass
class StyleCoach:
    """Calls `team`'s handlers at its first own possession (`best_handlers`, kept all
    game), its inbounder at each (`best_inbounder`), and picks its alignment and pace
    at the first too, weighted by the
    roster (`alignment_weights`, `pace_weights`) and, with a `scout`, by what each has
    yielded in this game (`Scout.lean`; a set and its left twin share one record), and
    keeps them until they fail: when the own possessions since the last change sit under
    OWN_PAR (`failing`), it changes one of the two, taking turns, to its `replacement`
    (the other, if that one has none). Without a scout it keeps its opening calls."""

    team: Team
    scout: "Scout | None" = None
    opened: bool = False
    since: int = 0  # the scout's own possessions before the last change
    turn: int = 0  # which of STYLE_FAMILIES a failing stretch changes first
    last_possession: int = 0
    reads: list[CoachRead] = field(default_factory=list)  # why he changed calls, for the log

    def call(self, state: GameState, rng: random.Random) -> list[Command]:
        if state.offense is not self.team or state.possession == self.last_possession:
            return []
        self.last_possession = state.possession
        players = _slot_order(state, self.team)
        options = {ALIGNMENT: (alignment_weights(players), state.alignment[self.team],
                               alignment_set),
                   PACE: (pace_weights(players), state.pace[self.team], lambda o: o)}
        opening: list[Command] = []
        if not self.opened:
            self.opened = True
            picks = {family: _pick(_lean(self.scout, family, weights, key), rng)
                     for family, (weights, _, key) in options.items()}
            handlers = best_handlers(players)
            if handlers != state.handlers[self.team]:
                opening.append(SetHandlers(self.team, *handlers))
        else:
            picks = self.change(state, options)
        opening += self.inbound_call(state)
        return opening + [command for family, pick in picks.items()
                if pick != options[family][1]
                for command in [(SetAlignment if family == ALIGNMENT else SetPace)(
                    self.team, pick)]]

    def inbound_call(self, state: GameState) -> list[Command]:
        """Who throws it in after the other team scores (`best_inbounder`), when that
        differs from the call in force; for the log when it names a man."""
        slot = best_inbounder(state, self.team)
        if slot == state.inbound[self.team]:
            return []
        calls: list[Command] = [SetInbounder(self.team, slot)]
        if slot is not None:
            self.reads.append(coach_read(state, self.team, calls, "their press is on: "
                                         "the best passer throws it in"))
        return calls

    def change(self, state: GameState, options: dict) -> dict:
        """{family: new call} for a failing stretch: one family, or none."""
        if self.scout is None:
            return {}
        trips = self.scout.own[self.since:]
        if not failing(trips, OWN_PAR, TRIP_SD):
            return {}
        self.since = len(self.scout.own)
        for i in range(len(STYLE_FAMILIES)):
            family = STYLE_FAMILIES[(self.turn + i) % len(STYLE_FAMILIES)]
            weights, current, key = options[family]
            pick = replacement(self.scout, family, weights, current, key)
            if pick is not None:
                self.turn = (STYLE_FAMILIES.index(family) + 1) % len(STYLE_FAMILIES)
                reason = (f"offense failing: {sum(trips) / len(trips):.2f} xP a trip over "
                          f"{len(trips)}, par {OWN_PAR}; {family} was {current}")
                log.info("%s %s -> %s", self.team, reason, pick)
                command = (SetAlignment if family == ALIGNMENT else SetPace)(self.team, pick)
                self.reads.append(coach_read(state, self.team, [command], reason))
                return {family: pick}
        return {}


STYLE_FAMILIES = (ALIGNMENT, PACE)


@dataclass
class Reader:
    """What the holder's eyes catch between decisions: a change worth acting on at once
    rather than on the cadence. It remembers what it saw on the last tick, as the user
    sees the screen. The catch (or the board) sets the cadence: `read_at`, his reaction
    time plus DECIDE_TIME after it, he makes his first full read, the user's catch-and-
    shoot, catch-and-swing or catch-and-drive (`run_offense`), and holding, reads again
    every DECISION_EVERY. (Read as a survey instead, the catch let a covered man hold for
    the cadence: 18% of catches moved at 1.5 s and 11% at 3.0 s, 48 computer games on
    bfffabb, 2026-12-28; the user swings it when he sees it.) A moment: the
    holder has beaten his man (help is needed), a teammate has come open, his nearest
    defender now over CLOSEOUT_GAP off (help left him, his man trailed a cut), or a
    teammate has started running at him for a hand-off (sim/handoff.py), or a ball screen
    has been set for him (he can come off it now). He acts on
    it after his reaction time (`help.reaction_ticks`, the defenders' rule) plus
    DECIDE_TIME: a computer holder reads no faster than the human playing him. A catch he
    was shot-ready for (sim/gather.py) he acts on at once: he read it in the air; so is the
    end of his own shot fake (sim/fake.py): he watched his man while the ball was up."""

    holder: str | None = None
    helping: Helping | None = None
    open_men: frozenset[str] = frozenset()
    coming: frozenset[str] = frozenset()  # teammates running at the holder for a hand-off
    screens: frozenset[str] = frozenset()  # teammates with a ball screen set for the holder
    seen: int | None = None  # tick of the change not yet acted on
    read_at: int | None = None  # tick the holder has read his catch: the cadence counts from it

    def moment(self, state: GameState) -> bool:
        holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
        helping, before = state.helping, self.helping
        open_men = frozenset() if holder is None else frozenset(
            p.id for p in state.team(state.player(holder).team)
            if p.id != holder and _closing_out(state, p))
        coming = frozenset() if holder is None else frozenset(
            p.id for p in state.players if p.handoff_from == holder)
        screens = frozenset() if holder is None else frozenset(
            p.id for p in state.players if p.screen_set and p.screen_for == holder)
        caught = holder is not None and holder != self.holder
        faked = holder is not None and state.ball.faked_at is not None \
            and state.tick == state.ball.faked_at + FAKE_TICKS
        beaten = helping is not None and (before is None or helping.since != before.since)
        opened = not caught and bool(open_men - self.open_men)
        handing = not caught and bool(coming - self.coming)
        screened = not caught and bool(screens - self.screens)
        self.holder, self.helping, self.open_men, self.coming = holder, helping, open_men, coming
        self.screens = screens
        if beaten or opened or handing or screened:
            log.debug("tick %d change: beaten=%s opened=%s handing=%s screened=%s",
                      state.tick, beaten, opened, handing, screened)
            self.seen = state.tick if self.seen is None else self.seen
        if caught:
            self.seen = None  # a new holder: what the last one saw is not his
            self.read_at = state.tick + self.read_ticks(state.player(holder))
            if state.ball.ready:  # shot-ready: he read the floor while the ball was in the air
                return True
        if faked:  # the end of his own fake: he read the bite while the ball was up
            self.seen = None
            return True
        if holder is None:
            self.seen = None
        if self.seen is None or state.tick - self.seen < self.read_ticks(state.player(holder)):
            return False
        self.seen = None
        return True

    @staticmethod
    def read_ticks(holder: Player) -> int:
        """Noticing (`help.reaction_ticks`) plus deciding: 0.46 s for the most aware holder,
        0.6 s average, 0.85 s for the least. A person's: ~0.2 s simple visual reaction,
        plus ~0.15 s each time the options double (Hick 1952, "On the rate of gain of
        information"), so ~0.5 s to pick among shoot, swing, drive or hold."""
        return reaction_ticks(holder, TICK_HZ) + round(DECIDE_TIME * TICK_HZ)


@dataclass
class IceRead:
    """A ball screener's flips, with the user's lever (`FlipScreen`), once per screen. His
    read of ice: once his screen is set and the handler's man has stood top side of it
    (`screens.iced`) for the screener's reaction time (his awareness), he flips it to the
    other side. A man trailing top side before the screen sets is no read: the screen
    has not come yet (playing the computer, 285 flips on 348 screens, 2026-12-26). And
    `early`, the coach's call (`OffensiveCoach.flip_in`): the play's first ball screen
    goes to the other side as soon as it is on its way, before it sets."""

    team: Team
    since: dict[str, int] = field(default_factory=dict)  # screener -> tick he was iced from
    flipped_in: int | None = None  # the possession of his last early flip

    def command(self, state: GameState, early: bool = False) -> list[Command]:
        ball = state.ball
        if state.offense is not self.team or not isinstance(ball, BallHeld):
            self.since = {}
            return []
        holder = state.player(ball.holder)
        screens = [s for s in state.team(self.team) if s.screen_for == holder.id
                   and not s.screen_flipped and ball_screen(state, s)]
        if early and self.flipped_in != state.possession:
            unset = [s for s in screens if not s.screen_set]
            if unset:
                self.flipped_in = state.possession
                log.debug("tick %d %s flips his screen early, as called", state.tick, unset[0].id)
                return [FlipScreen(unset[0].id)]
        self.since = {s.id: self.since.get(s.id, state.tick) for s in screens
                      if s.screen_set and iced(state, holder, s)}
        for sid, at in self.since.items():
            if state.tick - at >= reaction_ticks(state.player(sid), TICK_HZ):
                log.debug("tick %d %s reads the ice: flips it", state.tick, sid)
                return [FlipScreen(sid)]
        return []


@dataclass
class Computer:
    """Every decision for `team`, as commands: its defensive coach, its style coach, its
    offensive coach and the on-ball play, in that order, its handler carried up the floor
    by steering (sim/carrying.py), its ball screeners reading ice (`IceRead`). One `scout` watches the game for
    all three coaches, so each call leans to what has worked in this game."""

    team: Team
    defense: DefensiveCoach | None = None
    style: StyleCoach | None = None
    offense: OffensiveCoach | None = None
    scout: Scout | None = None
    reader: Reader = field(default_factory=Reader)
    carry: Carry | None = None
    ice: IceRead | None = None
    timeouts: TimeoutCoach | None = None

    def __post_init__(self) -> None:
        self.timeouts = self.timeouts or TimeoutCoach(self.team)
        self.carry = self.carry or Carry(self.team)
        self.ice = self.ice or IceRead(self.team)
        self.scout = self.scout or Scout(self.team)
        self.defense = self.defense or DefensiveCoach(self.team, scout=self.scout)
        self.style = self.style or StyleCoach(self.team, scout=self.scout)
        self.offense = self.offense or OffensiveCoach(self.team, scout=self.scout)

    def commands(self, state: GameState, rng: random.Random) -> list[Command]:
        self.scout.watch(state)
        calls = (self.defense.call(state, rng) + self.style.call(state, rng)
                 + self.foul_call(state))
        timeout = self.timeouts.call(state, TICK_HZ)  # sim/timeout_coach.py
        if timeout is not None:
            return [*calls, timeout]  # play stops: the rest waits for the throw-in
        on_ball = run_offense(state, rng, self.team, moment=self.reader.moment(state),
                              since=self.reader.read_at)
        shooting = any(isinstance(c, Shoot) for c in on_ball)  # the ball is not live after it
        # a screen for the handler is no screen once he lets it go (seed 1: a flip sent with
        # the pass, rejected)
        releasing = shooting or any(isinstance(c, Pass) for c in on_ball)
        steer = self.carry.command(state, on_ball)  # he brings it up with the user's lever
        # the coach calls the play to a handler who has brought it up, not with the ball
        # leaving him, his drive starting or his carry still running him at the rim
        # (compoffense02.jsonl, tick 4869: a high pick and roll called as its handler passed
        # broke on the catch; computer games: called mid-carry, 49 of 526 ball screens were
        # spent as rejects within a second): he calls it on a later tick
        if steer is None and not (releasing or any(isinstance(c, (Drive, HandOff))
                                                   for c in on_ball)):
            calls += self.offense.call(state, rng)
        on_ball = on_ball if steer is None else [*on_ball, steer]
        reads = off_ball(state, self.team)
        moves = [c for c in reads if isinstance(c, Relocate)]  # he moves as the ball does
        return (calls + moves + on_ball + [c for c in reads if c not in moves]
                + ([] if shooting else post_read(state, self.team))
                + off_screen_reads(state, self.team, rng)
                + ([] if releasing else self.ice.command(
                    state, early=self.offense.flip_in == state.possession
                    and state.play is not None)))  # the play's screen

    def foul_call(self, state: GameState) -> list[Command]:
        """On defense, the call to foul on purpose, when the score and clock want it
        changed (sim/endgame.py)."""
        if state.offense is self.team:
            return []
        call = endgame.foul_call(state, self.team, TICK_HZ)
        if call == state.fouls[self.team]:
            return []
        return [SetFoul(self.team, call.on, call.slot)]

    def take_reads(self) -> list[CoachRead]:
        """Why its coaches changed calls since the last take, in tick order; for the log."""
        reads = sorted(self.defense.reads + self.style.reads + self.offense.reads
                       + self.timeouts.reads, key=lambda r: r.tick)
        self.defense.reads, self.style.reads, self.offense.reads = [], [], []
        self.timeouts.reads = []
        return reads
