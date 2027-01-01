"""Hips: which way a man's hips are squared, and how fast his legs carry him for it.

A man runs forward fastest. Across his hips (a slide) he goes no faster than SLIDE of his
pace, back over his heels (a backpedal) no faster than BACKPEDAL of it upright, STANCE_BACK
of it in a defensive stance (low and wide, he gives up the retreat to stay square and
ready to slide: the ball's defender in stance, `in_stance`, and a trapper on him). In stance his slide and his
retreat are his on-ball D's (`stance_gait`): a good on-ball defender's feet keep pace with
a run across him and back at him, a poor one's fall behind it. Each part of his run
is its own limit, so a man giving ground still slides across at his full slide (`in_gait`,
applied in sim/movement.py `steer`). His eyes (`heading`, sim/facing.py) are another
matter: a guard can look at the rim while his hips go with his run.

His hips turn at HIP_TURN of his turn rate, by his lead foot (`update_hips`), toward:

- out from the rim at his man, for the ball's defender in stance (`in_stance`): square to
  the handler's line to the rim, he slides along it with him and gives ground over his
  heels;
- the defender he walls off, for a set screener: chest to the man (the wall, sim/screens.py
  `screen_facing`, runs from the defender through him);
- his eyes, for a post man backing down (sim/post.py): his back is to the rim; on a drop
  step his run round his man's hip (the spin opens his hips to it);
- his back to his man, for a man boxing out (sim/boxout.py): he turns into him to seal
  him behind his hips while his eyes stay on the ball; a long way off he opens up and
  runs, as below, and the turn back into him is the time that costs;
- for everyone else, his eyes or his run, whichever gets him to his spot sooner
  (`opens_up`): a short way he slides or backpedals still facing his work, a long way
  he opens his hips and runs, and the turn is the time that costs. A man defender's spot
  goes with his man, so a man cutting away faster than he can backpedal makes him open up. The ball's defender
  goes this way too once the handler's hip is past his own (`hip_past`: the handler is
  on the rim side of the line through his hips): the race is long, so he opens up and
  runs. A man standing on his spot squares to his eyes, except:
- a shooter waiting for the ball (`spot_up`: off the ball on the team that has it, or has
  it in the air to a teammate, and on his spot, within SET_WITHIN of it): he sets his
  feet toward the rim while his eyes stay on the ball, so a catch there needs less of a
  turn (sim/gather.py `turn_seconds`). How far toward the rim, from his eyes, is his
  skill at the shot from there (ZONE_SKILL, sim/shooting.py) and his awareness (reading
  that it may come):
  SPOT_SET for an average man, tilted by each (SPOT_K); a good shooter who reads it sits
  square to the rim and stays there as the ball moves round, a poor or unaware one drifts
  with his eyes and pays the turn on the catch. Farther from his spot (relocating, cutting,
  running a play's part) he squares to his eyes or opens up and runs, as anyone.

A man still reacting (`held_until`) or off his feet (`aloft_until`) turns nothing.

The decisive moment of a drive is the driver getting his hip past the defender's (user,
2026-12-31). A defender square to the driving line slides across it as fast as the driver
goes round him, and the driver, unable to run through him (sim/movement.py `_into_bodies`),
gains ground only as fast as he gives it: that is the contain, at STANCE_BACK of his pace
(about 3 ft/s for a guard). A beat (sim/onball.py `hip_beat`) is the hip getting past;
then the defender, after his read of it (`held_until`, a few ticks), turns and runs from
the run he had: his hips come round at their rate (a drop step over his lead foot) while
his legs slide toward the chase, and the turn is the ground he loses. The shares are
placeholders, fitted on the drive probe (docs/working_plan.md, "Stance bodies"). His hips
turn at HIP_TURN of `hip_turn_rate` (sim/stance.py): with his lead foot up (only the ball's
guard sets one) a turn over the lead foot is a drop step, slower, and a turn to the back
foot's side a quick open, faster; square, his turn rate either way.
"""

import math

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.facing import turn_toward, wrap_angle
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.shooting import ZONE_SKILL, zone_at
from rogue_ball.sim.stance import hip_turn_rate
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Player
from rogue_ball.sim.vision import plays_man

SLIDE = 0.7  # placeholder: share of his pace running across his hips
BACKPEDAL = 0.5  # placeholder: share of his pace running back over his heels, upright
STANCE_BACK = 0.18  # placeholder: the same in a defensive stance (fit: the contain)
STANCE_K = 0.6  # placeholder: on_ball_d's tilt on his slide and his retreat in stance
HIP_TURN = 1.0  # placeholder: share of his turn rate his hips turn at
STANCE_WITHIN = 4.0  # placeholder: feet: the ball's defender this close to the handler is in stance
SPIN_K = 0.5  # placeholder: post skill's tilt on his hip turn on a drop step (sim/post.py)
SPOT_SET = 0.6  # placeholder: share of the way from his eyes to the rim an average shooter sets his feet waiting for the ball
SPOT_K = 1.5  # placeholder: per rating of his shot skill from his spot, and of his awareness, on SPOT_SET
SET_WITHIN = 3.0  # placeholder: feet: this close to his spot a man waiting for the ball is on it
SAME_SPOT = 0.05  # feet: closer than this, a spot has no direction from him


def stance_gait(p: Player) -> tuple[float, float]:
    """(slide, back): the shares of his pace his stance gives across his hips and back over
    his heels, SLIDE and STANCE_BACK tilted by his on_ball_d (STANCE_K): a good on-ball
    defender's feet keep up with a run across him and give ground as fast as it comes.
    No more than his pace either way."""
    k = tilt(p.profile.on_ball_d, STANCE_K)
    return min(SLIDE * k, 1.0), min(STANCE_BACK * k, 1.0)


def in_gait(hips: float, v: Point, top: float, back: float = BACKPEDAL,
            slide: float = SLIDE) -> Point:
    """`v` cut to what his legs give with his hips squared to `hips`: across them no faster
    than `slide` of `top` (SLIDE, or his `stance_gait`), back over his heels no faster than
    `back` of it (BACKPEDAL upright, his `stance_gait` in stance), in all no faster than
    `top`."""
    cx, cy = math.cos(hips), math.sin(hips)
    ahead, across = v.x * cx + v.y * cy, -v.x * cy + v.y * cx
    ahead = max(ahead, -back * top)
    across = max(-slide * top, min(across, slide * top))
    speed = math.hypot(ahead, across)
    if speed > top:
        ahead, across = ahead / speed * top, across / speed * top
    return Point(ahead * cx - across * cy, ahead * cy + across * cx)


def hip_ahead(defender: Player, man: Player) -> float:
    """Feet `man` is in front of the line through `defender`'s hips (his chest's side);
    0 or less: past him."""
    h = defender.squared
    return ((man.position.x - defender.position.x) * math.cos(h)
            + (man.position.y - defender.position.y) * math.sin(h))


def hip_past(defender: Player, man: Player) -> bool:
    """`man` is on the far side of the line through `defender`'s hips: past him."""
    return hip_ahead(defender, man) <= 0.0


def in_stance(state: GameState, p: Player) -> Player | None:
    """The handler, if `p` guards him (his man, or the man he traps: sim/trap.py) within
    STANCE_WITHIN with him not past his hip."""
    ball = state.ball
    if not isinstance(ball, BallHeld):
        return None
    trap = state.trapping
    traps = trap is not None and trap.trapper == p.id and trap.holder == ball.holder
    if p.assignment != ball.holder and not traps:
        return None
    man = state.player(ball.holder)
    if man.position.distance_to(p.position) > STANCE_WITHIN or hip_past(p, man):
        return None
    return man


def gait_speed(hips: float, toward: float, top: float) -> float:
    """How fast his legs carry him toward `toward` with his hips squared to `hips`
    (`in_gait`'s limits on a run that way)."""
    a = toward - hips
    ahead, across = math.cos(a), abs(math.sin(a))
    speed = top
    if ahead < 0.0:
        speed = min(speed, BACKPEDAL * top / -ahead)
    if across > 0.0:
        speed = min(speed, SLIDE * top / across)
    return speed


def opens_up(p: Player, drift: Point = Point(0.0, 0.0), squared: float | None = None) -> bool:
    """Turning his hips to his run gets him to his target sooner than going there squared
    to `squared` (his eyes, by default): the turn's time plus a run at full pace, against a
    slide or backpedal.
    A target moving at `drift` (a man defender's goes with his man) is closed on only as
    fast as he outruns it along the way: a man running away faster than he can backpedal
    or slide is never caught squared up, so he opens up and runs."""
    dist = p.position.distance_to(p.target)
    run = p.position.angle_to(p.target)
    away = drift.x * math.cos(run) + drift.y * math.sin(run)
    squared_closing = gait_speed(p.heading if squared is None else squared, run, p.max_speed) - away
    if squared_closing <= 0.0:
        return True
    open_closing = p.max_speed - away
    turn = abs(wrap_angle(run - p.squared)) / (HIP_TURN * hip_turn_rate(p, run))
    return turn + dist / open_closing < dist / squared_closing


def spot_up(state: GameState, p: Player) -> float:
    """The share of the way from his eyes to the rim `p` sets his feet, waiting for the
    ball: 0 unless his team has it (held by a teammate, or a pass in the air) and he is
    within SET_WITHIN of his spot; else SPOT_SET tilted by his skill at the shot from where he stands and his awareness
    (SPOT_K), at most all the way."""
    ball = state.ball
    if p.team is not state.offense or not isinstance(ball, BallHeld | BallInFlight) \
            or (isinstance(ball, BallHeld) and ball.holder == p.id) \
            or p.position.distance_to(p.target) > SET_WITHIN:
        return 0.0
    skill = getattr(p.profile, ZONE_SKILL[zone_at(p.position, state.basket)[0]])
    return min(1.0, SPOT_SET * tilt(skill, SPOT_K) * tilt(p.profile.awareness, SPOT_K))


def set_hips(state: GameState, p: Player) -> float:
    """Where `p` squares his hips if he does not open up: his eyes, turned toward the rim
    by his `spot_up` share."""
    share = spot_up(state, p)
    if share <= 0.0:
        return p.heading
    to_rim = p.position.angle_to(state.basket)
    return wrap_angle(p.heading + share * wrap_angle(to_rim - p.heading))


def hips_target(state: GameState, p: Player) -> float:
    """Where `p` squares his hips: see the module docstring."""
    if p.posting:
        return p.heading
    if p.drop_step is not None and p.position.distance_to(p.target) >= SAME_SPOT:
        return p.position.angle_to(p.target)  # the spin opens his hips to it
    man = in_stance(state, p)
    if man is not None:
        return state.basket.angle_to(man.position)
    if p.screen_set and p.screen_facing is not None:
        return wrap_angle(p.screen_facing + math.pi)
    boxing = next((b.man for b in state.boxing if b.defender == p.id), None)
    if boxing is not None:  # boxing out: his back to his man
        man = state.player(boxing)
        drift, squared = man.velocity, man.position.angle_to(p.position)
    else:
        drift = state.player(p.assignment).velocity if plays_man(state, p) else Point(0.0, 0.0)
        squared = set_hips(state, p)
    if p.position.distance_to(p.target) >= SAME_SPOT and opens_up(p, drift, squared):
        return p.position.angle_to(p.target)
    return squared


def update_hips(state: GameState, dt: float, only: frozenset[str] | None = None) -> GameState:
    """Turn everyone's hips toward `hips_target` at HIP_TURN of his turn rate that way
    (`hip_turn_rate`: slower over a lead foot, faster to the back foot); in stance, tilted
    by his on-ball D (STANCE_K): a good on-ball defender's hips stay square to a run
    turning across him; on a drop step (sim/post.py), by his post skill (SPIN_K). `only`:
    turn just these men's hips (a what-if run, sim/autopilot.py)."""
    players = []
    for p in state.players:
        if (only is not None and p.id not in only) or p.held_until > state.tick \
                or p.aloft_until > state.tick:
            players.append(p)
            continue
        target = hips_target(state, p)
        rate = HIP_TURN * hip_turn_rate(p, target)
        if in_stance(state, p) is not None:
            rate *= tilt(p.profile.on_ball_d, STANCE_K)
        if p.drop_step is not None:  # the spin is post footwork
            rate *= tilt(p.profile.post, SPIN_K)
        hips = turn_toward(p.squared, target, rate * dt)
        players.append(replace(p, hips=hips))
    return replace(state, players=tuple(players))
