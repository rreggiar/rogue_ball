"""On-ball defense: the handler's defender can contain him, strip him, or get beaten.

The beat is geometry, not a roll (`hip_beat`): the defender fronting the handler (the
nearest within REACH with the handler in front of his hips) is beaten the moment the
handler's hip gets past his (sim/hips.py `hip_past`) while the handler attacks (on the
move, not retreating). The beaten man is behind, his hips set the wrong way, carrying the
run he had. He reads the beat (`held_until`, `beaten_ticks`: a read on the scale of his read
of the run, sim/vision.py READ_LAG, by his awareness), then the stance's own body is the
cost: his hips turn to the chase at their rate (sim/hips.py: a drop step over his lead foot)
and he runs in his gait once they are round. What gets the hip past
is the race of bodies: the handler's first step, top speed and cut (sim/dribble.py
`footwork`: his handle) against the defender's slide and retreat in stance (sim/hips.py),
from wherever the play left them. A move (a crossover, a sharp redirect: `point`) beats
a man only if the handler's cut turns him faster than the defender's slide can follow.

While the ball is held by a handler on the move (faster than ON_THE_MOVE) and an opponent is
within REACH, that defender also duels him every so often: one roll for the touches
guarding the ball produces, and a fourth outcome that comes of staying in front. Each
touch needs what it physically takes. A strip is the hand's: any man within REACH, from
any side, at odds scaled by how near his hand the ball is (`ball_in_reach`). A pickup is
the body's: only a man in front of the handler at that tick (`body_in_front`) can stand him up;
one beside or behind him can only reach. The duel is the body in front's (`_guard`) if
there is one, else the nearest hand's (`_reacher`):

- strip (reward): the defender knocks the ball loose (sim/carom.py `knocked_loose`); the
  race for it decides whose it is (sim/rebounding.py), a steal if the defense gets it.
- picked up: a drive stopped within PICKUP_WITHIN of the rim, where he has committed to
  it, ends with the handler stopping his dribble (farther out he just resets). The deeper
  he is contained, the less room he has to keep it alive: the pickup odds grow to
  1 + DEEP_PICKUP times at the rim (`deep_pickup`), so a contained drive stalls short of it. He
  brakes to a stop (sim/movement.py: no step but the ones that stop him), then stands
  (pivoting) and can only pass or shoot (`BallHeld.picked_up`), with the shot clock
  running; a catch is a new dribble.
- contained (the rest): nothing happens; the defender stays in front. The contain is the
  bodies' (sim/hips.py): square to the driving line he slides with the handler, who cannot
  run through him and so gains ground only as fast as the defender backpedals. He can
  probe, pull up or kick, and the bodies can still beat the defender.

Calls set how often a duel happens; the players' profiles set who wins it and by how much
(sim/profile.py):

- incidence: every DUEL_TICKS, or PRESS_DUEL_TICKS while a full-court press is on the ball
  in the offense's backcourt; a defender with more motor attacks the ball more often. A
  defender new to the ball (one the handler has not just dueled, such as help arriving in
  front of a drive) duels when he meets it, off the schedule. That meeting can contain or
  pick him up, but not strip him: strip exposure is time on the ball, carried by the
  scheduled duels, so defenders trading the ball don't multiply the strips.
- strip odds: the defender's hands against the handler's handle; a handler
  without composure coughs it up more; a gambler (low discipline) reaches more. Those are
  the odds at a protected dribble against a man GUARD_DISTANCE off; the duel scales them by
  where the ball actually is (`ball_in_reach`): nearer his hand, a man tight on him or the
  ball crossing in front on a move, more; a man sagged off, less.
- pickup odds: on-ball defense against the handler's handle; a composed handler keeps
  his dribble alive more.
- `duel_odds` still prices a beat (burst and handle against on-ball defense; in the post,
  weight and finishing) for the post duel; the drive's beat and the trap's split are
  `hip_beat`'s, and the autopilot prices them by `drive_beat`.
- retreating (moving away from the rim, e.g. a pull back): only the swipe is rolled (the
  strip or the reach-in); he is giving the ground himself, so he is neither contained nor
  blowing by anyone.

The reach-in (`swipe_foul`): every swipe at the ball (the strip's roll: a scheduled duel,
a press on a standing man, each trapper, a dig in the post, sim/post.py) can meet the
handler instead. That takes his body between the hand and the ball (the dribble on his far
side), and it happens as often as his body is deep inside the defender's reach
(sim/hands.py `depth` at the ball's height) x REACH_FOUL, tilted by the defender's
discipline and on-ball D. The strip and the reach-in are one swipe's two ends: the roll
takes the ball (its low end), or the man (its high end, past every other band), or
neither. The crew looks as at any contact
(sim/contact_fouls.py `judge`): missed, play on; called, a personal foul (free throws in
the bonus, else the offense keeps it), or a shooting foul on a gather.

Standing on the ball (sim/stall.py): a holder who stands past the stall count's start is
not let be. His man, on him, goes at the ball on a schedule that tightens with the stall
(`press_standing`): the strip odds, and, from in front of him, the pickup odds if he has been
dribbling; from behind (a post defender on a posting man's back) it is only a dig at the
ball. No beat and no containment: he is not attacking anyone.

A move (`point`) also puts the ball across in front of the defender for its next duel
(`ball_in_reach`): against an average build at GUARD_DISTANCE it is about twice as near his hand
than a protected dribble. The move costs what the turn costs: speed (movement.py), the
ground a straight drive would have made.

Trapped (sim/trap.py: the trapper and another defender both within REACH), the duel is a
trap duel, moving or standing, on the trapper's schedule, from both defenders' odds:

- strip: their strip odds summed, x TRAP_STRIP.
- pickup: their pickup odds summed, x TRAP_PICKUP, anywhere on the floor.
- contained: nothing happens; two bodies around him are the trap. With his dribble picked
  up only the strip is rolled.

The split is no roll: it is the beat (`hip_beat`) against both trappers. Both front him;
his body has to get through the gap between theirs (no body runs through another,
sim/movement.py) or round one of them, and his hip past both of theirs. Each one passed is
beaten and held for his reaction. A tight trap, the bodies touching, leaves no gap a man
fits through; a late or loose one does. What decides it is the beat's race: his first
step, speed and cut (handle) against their slides, retreats and reads (on-ball D: the
trapper is in stance on the ball too, sim/hips.py `in_stance`).
"""

import logging
import math
import random
from dataclasses import dataclass

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim import referees
from rogue_ball.sim.ball_path import STRIP_HEIGHT
from rogue_ball.sim.carom import knocked_loose
from rogue_ball.sim.contact_fouls import FOUL_K, judge
from rogue_ball.sim.defense import GUARD_DISTANCE
from rogue_ball.sim.events import (
    BeatenOnBall,
    Crossed,
    Event,
    PickedUp,
)
from rogue_ball.sim.hands import depth, hand_gap
from rogue_ball.sim.hips import hip_ahead, hip_past
from rogue_ball.sim.possession import in_frontcourt
from rogue_ball.sim.profile import edge, tilt
from rogue_ball.sim.readiness import readiness
from rogue_ball.sim.shooting import SHORT_WITHIN
from rogue_ball.sim.stall import stall, standing, stood
from rogue_ball.sim.stance import REACH
from rogue_ball.sim.state import BallHeld, Body, BreakDefense, GameState, Player, Trapping
from rogue_ball.sim.vision import READ_LAG

log = logging.getLogger(__name__)

DUEL_TICKS = 10  # 0.5 s at 20 Hz between duels
PRESS_DUEL_TICKS = 4  # 0.2 s: a press attacks the ball more often
ON_THE_MOVE = 2.0  # feet per second: a handler slower than this is not attacking anyone
REARM = 0.5  # placeholder feet: back this far in front of a beaten man's hips, the handler is fronted again
STALL_HZ = 20  # sim ticks a second (sim/step.py TICK_HZ), for the stall count
BEATEN_TICKS = round(READ_LAG * STALL_HZ)  # 3: an average beaten man reads the beat as fast as a run (sim/vision.py)

# Placeholder odds for two average players, and how hard each profile input moves them
# (`edge` / `tilt` exponents: at the extremes a factor of e**k).
# Fitted to steals, not to knock-aways: 0.004 gave 1.55 BallStripped per 100 trips when every
# strip was a steal; on a physical loose ball the defense comes up with about 31% of them
# (512 games), so the odds rose about x4 to put the steals back. That fit (0.0165) was made
# while the computer priced every strip as lost and under-drove; with the drives back it is
# refit to the pre-bounce 1.64 per 100 (docs/working_plan.md, "Strip odds refit to drives");
# and again (0.0145 -> 0.0100) once the strip went with where the ball is (`ball_in_reach`,
# 1.30 on average over game duels: the defender plays inside GUARD_DISTANCE).
BASE_STRIP = 0.0100  # per scheduled duel, for a protected dribble at GUARD_DISTANCE
BASE_BEATEN = 0.10
BASE_PICKUP = 0.05
PICKUP_WITHIN = 20.0  # feet from the rim: a drive stopped inside this can end in a pickup
DEEP_PICKUP = 3.0  # placeholder: contained at the rim, the pickup odds are 1 + this times those at PICKUP_WITHIN
SKILL_K = 2.0  # hands vs handle, handle vs on-ball D
COMPOSURE_K = 1.0
GAMBLE_K = 1.0  # discipline: a gambler strips and gets beaten more
MOTOR_K = 1.0  # incidence
AWARENESS_K = 1.0  # recovery from a beat
UNSET_BEATEN = 2.0  # a defender not set at all is beaten up to (1 + this) times as often
CROSS_TURN = 60.0  # degrees between where he was headed and where he is pointed: a move
DRIBBLE_OUT = 0.5  # placeholder: feet the dribble is out from the handler's body
FINGERTIP = 0.5  # feet: the nearest the ball comes to a defender's hand (body to body)
REACH_FOUL = 0.013  # fit: a swipe through the handler's body at the defender's
# shoulder (depth 1) meets the body this often, for an average defender (docs/working_plan.md,
# "Reach-ins from the hand")
CLEAN_K = 1.0  # on-ball D: a good defender's swipe finds the ball, x0.61 ... x1.65 the worst
TRAP_STRIP = 1.0  # trap duel: x the two defenders' strip odds summed
TRAP_PICKUP = 1.5  # x their pickup odds summed
# Measured, not fitted: the share of knock-aways the defense comes up with (466 of 1490 on
# the 512 at BASE_STRIP 0.0165); the offense keeps the rest, in bounds or out off the
# defense (docs/working_plan.md, "Strip odds refit to steals").
STRIP_LOST = 0.31


@dataclass(frozen=True)
class DuelOdds:
    strip: float  # the defender knocks the ball loose
    beaten: float
    pickup: float

    @property
    def lost(self) -> float:
        """The chance the duel loses the ball: a strip the defense comes up with
        (STRIP_LOST). What a holder prices a strip at; the offense keeps the rest."""
        return self.strip * STRIP_LOST


def _speed(p: Player) -> float:
    return (p.velocity.x ** 2 + p.velocity.y ** 2) ** 0.5


def _burst(p: Player) -> float:
    return p.acceleration * p.max_speed


def ball_defender(state: GameState) -> Player | None:
    """The opponent guarding the ball: in front of a moving handler (`body_in_front`), within
    REACH, not still reacting; the nearest such one."""
    ball = state.ball
    if not isinstance(ball, BallHeld):
        return None
    holder = state.player(ball.holder)
    if _speed(holder) < ON_THE_MOVE:
        return None
    return _guard(state, holder)


def body_in_front(d: Player, holder: Player) -> bool:
    """`d`'s body is in front of `holder` now: face to face, the handler in front of d's
    hips (not `hip_past`) and d in front of the handler's. A man he has gone by, beside or
    behind him, is not in his way."""
    return hip_ahead(d, holder) > 0.0 and hip_ahead(holder, d) > 0.0


def _reacher(state: GameState, holder: Player) -> Player | None:
    """The nearest opponent within REACH of `holder`, from any side, not still reacting:
    the hand that can get at the ball."""
    hands = [d for d in state.team(holder.team.opponent)
             if d.position.distance_to(holder.position) <= REACH and d.held_until <= state.tick]
    return min(hands, key=lambda d: d.position.distance_to(holder.position), default=None)


def _guard(state: GameState, holder: Player) -> Player | None:
    """The nearest opponent within REACH in front of `holder` (`body_in_front`), not still
    reacting: the body that can stop him."""
    guards = [d for d in state.team(holder.team.opponent)
              if d.position.distance_to(holder.position) <= REACH
              and body_in_front(d, holder)
              and d.held_until <= state.tick]
    return min(guards, key=lambda d: d.position.distance_to(holder.position), default=None)


def duel_every(state: GameState, holder: Player, defender: Player) -> int:
    """Ticks between duels: the incidence. The call sets it; the defender's motor scales it."""
    pressing = state.calls.break_defense(state.offense.opponent) is BreakDefense.PRESS
    pressed = pressing and state.transition and not in_frontcourt(state, holder)
    base = PRESS_DUEL_TICKS if pressed else DUEL_TICKS
    return max(1, round(base / tilt(defender.profile.motor, MOTOR_K)))


def retreating(state: GameState, holder: Player) -> bool:
    """Moving away from the rim he attacks."""
    rim = state.basket
    away = (holder.position.x - rim.x, holder.position.y - rim.y)
    return holder.velocity.x * away[0] + holder.velocity.y * away[1] > 0.0


def in_post(state: GameState, holder: Player) -> bool:
    """Close enough to the rim that attacking it is a back-down, not a drive."""
    return holder.position.distance_to(state.basket) < SHORT_WITHIN


def duel_odds(defender: Player, holder: Player, post: bool = False) -> DuelOdds:
    """Who wins a duel, from the two profiles; BASE_STRIP / BASE_BEATEN / BASE_PICKUP when
    both are average and built alike. `post`: the handler is backing down (see the module docstring)."""
    d, h = defender.profile, holder.profile
    gamble = tilt(d.discipline, -GAMBLE_K)
    strip = BASE_STRIP * edge(d.hands, h.handle, SKILL_K) * tilt(h.composure, -COMPOSURE_K) * gamble
    if post:
        advantage = (holder.body.weight_lb / defender.body.weight_lb) ** 2
        skill = edge(h.finishing, d.on_ball_d, SKILL_K)
    else:
        advantage = (_burst(holder) / _burst(defender)) ** 2
        skill = edge(h.handle, d.on_ball_d, SKILL_K)
    unset = 1.0 + UNSET_BEATEN * (1.0 - readiness(defender, holder))
    beaten = BASE_BEATEN * advantage * skill * gamble * unset
    pickup = BASE_PICKUP * edge(d.on_ball_d, h.handle, SKILL_K) * tilt(h.composure, -COMPOSURE_K)
    strip = min(strip, 1.0)
    beaten = min(beaten, 1.0 - strip)
    return DuelOdds(strip=strip, beaten=beaten, pickup=min(pickup, 1.0 - strip - beaten))


# fit to the sim's own drives: the computer's chosen half-court drives that got past the man
# they were priced against, by gap decile, to its fixed point (beatfit/, 3238 drives, 64
# computer games on 3f0dddc, 2026-12-31; docs/working_plan.md "Price truth"): .406 against
# .405. 0.19 and 4.0 priced .434 against .406, .11 against .35 at the widest deficit.
DRIVE_BEAT = 0.21  # the share of drives an even matchup beats its man
DRIVE_BEAT_K = 1.0  # logit slope of the drive's beat on handle minus on-ball D


def drive_beat(defender: Player, holder: Player) -> float:
    """The share of drives that get the handler's hip past `defender` (`hip_beat`), for
    pricing: DRIVE_BEAT at an even matchup, its log-odds moved DRIVE_BEAT_K per point of
    handle over on-ball D (measured on the bodies: the cut and the stance's slide, retreat
    and read), times the burst edge squared and the defender's unset share (`duel_odds`'s:
    a quicker man and a man not set lose the race more). Discipline does not enter: the
    beat is the bodies' race, not a gamble."""
    gap = holder.profile.handle - defender.profile.on_ball_d
    lean = DRIVE_BEAT * math.exp(DRIVE_BEAT_K * gap)
    share = lean / (lean + 1.0 - DRIVE_BEAT)  # the logistic, exactly DRIVE_BEAT at even
    advantage = (_burst(holder) / _burst(defender)) ** 2
    unset = 1.0 + UNSET_BEATEN * (1.0 - readiness(defender, holder))
    return min(1.0, advantage * unset * share)


def point(holder: Player, target: Point, tick: int) -> Player:
    """The handler pointed at `target`; a move (`moved_at`) if that turns him CROSS_TURN or
    more off where he was headed while he is on the move."""
    ax, ay = holder.target.x - holder.position.x, holder.target.y - holder.position.y
    bx, by = target.x - holder.position.x, target.y - holder.position.y
    a, b = math.hypot(ax, ay), math.hypot(bx, by)
    turned = a > 0.0 and b > 0.0 and \
        (ax * bx + ay * by) / (a * b) <= math.cos(math.radians(CROSS_TURN))
    if turned and _speed(holder) >= ON_THE_MOVE:
        return replace(holder, target=target, moved_at=tick, moved_from=Point(ax / a, ay / a))
    return replace(holder, target=target)


def ball_in_reach(defender: Player, holder: Player, in_front: bool) -> float:
    """How much nearer the defender's hand the ball is than in the duel the odds are
    priced at (`duel_odds`: a protected dribble against a man of average build
    GUARD_DISTANCE off): the multiple on the strip odds. The dribble is DRIBBLE_OUT from the
    handler's body at his hip (ball_path.STRIP_HEIGHT), on his far side from the defender, or
    crossing in front of him on a move (`body_in_front`). How far the defender's hand is
    from it is his own arm's (sim/hands.py `hand_gap`: half his wingspan, bending for a ball
    under his shoulder), so a long man gets to a ball a short one cannot."""
    average = replace(defender, body=Body())  # the build the odds are priced at, in his place
    priced = hand_gap(average, GUARD_DISTANCE + holder.body.radius + DRIBBLE_OUT, STRIP_HEIGHT)
    return priced / max(hand_gap(defender, _dribble(defender, holder, in_front), STRIP_HEIGHT),
                        FINGERTIP)


def _dribble(defender: Player, holder: Player, in_front: bool) -> float:
    """Feet over the floor from the defender to the ball: DRIBBLE_OUT off the handler's
    body, on his far side, or in front of him on a move."""
    out = holder.body.radius + DRIBBLE_OUT
    gap = defender.position.distance_to(holder.position)
    return gap - out if in_front else gap + out


def swipe_foul(defender: Player, holder: Player, in_front: bool) -> float:
    """The chance the defender's swipe at the ball meets the handler instead: a reach-in.
    Only where the handler's body stands between his hand and the ball (the dribble on his
    far side; a ball crossing in front meets the hand first), and as often as the body is
    deep inside the defender's reach (sim/hands.py `depth`, at the ball's height: a man
    tight on him swipes through the body, one at his fingertips mostly at air), x
    REACH_FOUL. His discipline (a gambler's swipe is wilder: contact_fouls.FOUL_K) and his
    on-ball D (a good defender's hand finds the ball: CLEAN_K) tilt how clean it is."""
    body = max(0.0, defender.position.distance_to(holder.position) - holder.body.radius)
    if _dribble(defender, holder, in_front) <= body:
        return 0.0
    d = defender.profile
    clean = tilt(d.discipline, -FOUL_K) * tilt(d.on_ball_d, -CLEAN_K)
    return min(1.0, REACH_FOUL * depth(defender, body, STRIP_HEIGHT) * clean)


def reach_in(state: GameState, rng: random.Random, defender: Player,
             tick_hz: int = STALL_HZ) -> tuple[GameState, list[Event]]:
    """`defender`'s swipe met the holder: the crew looks (sim/contact_fouls.py `judge`)."""
    log.debug("tick %d: %s reaches in on %s", state.tick, defender.id, state.ball.holder)
    return judge(state, referees.REACH_IN, defender.id, rng, tick_hz)


def beaten_ticks(defender: Player) -> int:
    """Ticks the beaten man takes to read the beat before he turns: BEATEN_TICKS, shorter
    the more aware he is. The ground he loses after it is his body's (sim/hips.py)."""
    return max(1, round(BEATEN_TICKS / tilt(defender.profile.awareness, AWARENESS_K)))


def trap_pair(state: GameState) -> tuple[Player, Player] | None:
    """(the handler's other defender, the trapper), both within REACH and not still reacting, if
    the ball is trapped."""
    t: Trapping | None = state.trapping
    if t is None or t.trapper is None or not isinstance(state.ball, BallHeld) \
            or state.ball.holder != t.holder:
        return None
    holder, trapper = state.player(t.holder), state.player(t.trapper)

    def on(d: Player) -> bool:
        return d.position.distance_to(holder.position) <= REACH and d.held_until <= state.tick
    if not on(trapper):
        return None
    others = [d for d in state.team(holder.team.opponent) if d.id != trapper.id and on(d)]
    other = min(others, key=lambda d: d.position.distance_to(holder.position), default=None)
    return None if other is None else (other, trapper)


def trap_odds(other: Player, trapper: Player, holder: Player) -> DuelOdds:
    """The trap duel's odds, from both defenders' (see the module docstring). No beat: the
    split is the bodies' (`hip_beat`)."""
    a, b = duel_odds(other, holder), duel_odds(trapper, holder)
    strip = min((a.strip + b.strip) * TRAP_STRIP, 1.0)
    pickup = min((a.pickup + b.pickup) * TRAP_PICKUP, 1.0 - strip)
    return DuelOdds(strip=strip, beaten=0.0, pickup=pickup)


def trap_duel(state: GameState, rng: random.Random, other: Player,
              trapper: Player) -> tuple[GameState, list[Event]]:
    """The trap duel; see the module docstring."""
    holder = state.player(state.ball.holder)
    if state.tick % duel_every(state, holder, trapper):
        return state, []
    odds = trap_odds(other, trapper, holder)
    roll = rng.random()
    if roll < odds.strip:
        return knocked_loose(state, holder.id, trapper.id, rng)  # off the trapper's hand
    cut = 1.0  # each trapper's reach-in off the top of the roll
    for d in (other, trapper):
        cut -= swipe_foul(d, holder, False)
        if roll >= cut:
            return reach_in(state, rng, d)
    if state.ball.picked_up:
        return state, []
    if roll < odds.strip + min(odds.pickup, cut - odds.strip):
        stopped = replace(holder, target=holder.pull_up, route=())
        state = replace(_update(state, stopped), ball=replace(state.ball, picked_up=True))
        return state, [PickedUp(state.tick, holder.id, trapper.id)]
    return state, []


def hip_beat(state: GameState) -> tuple[GameState, list[Event]]:
    """The beat (module docstring): every defender within REACH with the handler REARM or
    more in front of his hips, and himself in front of the handler's (face to face: a man
    chasing from behind is not in his way, and his hips turning as he trails is no beat),
    is fronting him (`Player.fronted_by`): his own man, and in a trap both trappers. When
    the handler's hip gets past one's (`hip_past`), or he goes by him beside him (the man
    behind the handler's hips), while he attacks (on the move, not retreating), that man
    is beaten; past both trappers, he has split the trap. Past one
    by less than REARM back the other way, he is not in front of him again: a hip
    flickering on the line is one beat."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.picked_up:
        return state, []
    holder = state.player(ball.holder)
    if holder.posting:
        return state, []  # a posting handler's duel is the back-down (sim/post.py)
    events: list[Event] = []
    attacking = _speed(holder) >= ON_THE_MOVE and not retreating(state, holder)
    still: list[str] = []
    for front in holder.fronted_by:
        d = state.player(front)
        if d.position.distance_to(holder.position) > REACH:
            continue
        if not hip_past(d, holder) and hip_ahead(holder, d) > 0.0:
            still.append(front)
        elif attacking:  # past his hip, or gone by beside him: the handler's hips past his
            state = _update(state, replace(d, held_until=state.tick + beaten_ticks(d)))
            events.append(BeatenOnBall(state.tick, holder.id, d.id))
    new = [d for d in state.team(holder.team.opponent)
           if d.id not in holder.fronted_by and d.held_until <= state.tick
           and d.position.distance_to(holder.position) <= REACH and hip_ahead(d, holder) >= REARM
           and hip_ahead(holder, d) > 0.0]
    front = tuple(sorted([*still, *(d.id for d in new)],
                         key=lambda i: state.player(i).position.distance_to(holder.position)))
    if front != holder.fronted_by:
        state = _update(state, replace(holder, fronted_by=front))
    return state, events


def duel(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """The beat (`hip_beat`), then the on-ball duel on duel ticks; see the module docstring."""
    state, beats = hip_beat(state)
    state, events = _duel(state, rng)
    return state, [*beats, *events]


def _duel(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    pair = trap_pair(state)
    if pair is not None:
        return trap_duel(state, rng, *pair)
    ball = state.ball
    if not isinstance(ball, BallHeld) or _speed(state.player(ball.holder)) < ON_THE_MOVE:
        return press_standing(state, rng)
    holder = state.player(ball.holder)
    if holder.posting:
        return state, []  # a posting handler's duel is the back-down (sim/post.py)
    defender = _guard(state, holder) or _reacher(state, holder)
    if defender is None:
        return state, []
    every = duel_every(state, holder, defender)
    if state.tick % every and holder.dueled_by == defender.id:
        return state, []
    meeting = state.tick % every != 0  # off the schedule: a defender new to the ball
    holder = replace(holder, dueled_by=defender.id)
    state = _update(state, holder)
    odds = duel_odds(defender, holder, in_post(state, holder))
    to_rim = holder.position.distance_to(state.basket)
    moves: list[Event] = []
    in_front = holder.moved_at is not None and state.tick - holder.moved_at <= every
    if in_front:
        if not retreating(state, holder):
            moves = [Crossed(state.tick, holder.id, defender.id)]
        state = _update(state, replace(holder, moved_at=None, moved_from=None))  # one duel per move
        holder = state.player(holder.id)
    odds = replace(odds, strip=min(odds.strip * ball_in_reach(defender, holder, in_front), 1.0))
    foul = min(swipe_foul(defender, holder, in_front), 1.0 - odds.strip)
    if meeting:  # no swipe: the meeting is the body's
        odds, foul = replace(odds, strip=0.0), 0.0
    roll = rng.random()
    if roll < odds.strip:
        state, knocked = knocked_loose(state, holder.id, defender.id, rng)
        return state, [*moves, *knocked]
    if roll >= 1.0 - foul:  # the swipe's other end: off the top of the roll
        state, whistled = reach_in(state, rng, defender)
        return state, [*moves, *whistled]
    if retreating(state, holder):
        return state, []
    pickup = min(odds.pickup * deep_pickup(to_rim), 1.0 - odds.strip - foul)
    if to_rim <= PICKUP_WITHIN and body_in_front(defender, holder) and roll < odds.strip + pickup:
        stopped = replace(holder, target=holder.pull_up, route=())
        state = replace(_update(state, stopped), ball=replace(state.ball, picked_up=True))
        return state, [*moves, PickedUp(state.tick, holder.id, defender.id)]
    log.debug("tick %d: %s contains %s", state.tick, defender.id, holder.id)
    return state, moves


DEAD_LOSS = 0.05  # placeholder: a dead dribble's cost, the chance its forced, harried pass is lost
RISK_STEP = 0.5  # seconds: the stand ahead is priced in steps this long


def stand_risk(state: GameState, holder: Player, seconds: float) -> float:
    """The chance he loses the ball standing on it `seconds` more, as `press_standing`
    would come for him: the stall growing from where it is (sim/stall.py), a reach-in
    every `duel_every` / stall ticks by the man on him, each a strip the defense comes
    up with (`DuelOdds.lost`) or, with a live dribble that has been used and the man in front
    of him (`body_in_front`), a pickup costing DEAD_LOSS. Nobody on him, nothing. What the holder weighs a stand against moving it on
    (sim/autopilot.py, sim/endgame.py)."""
    defender = _guard(state, holder) or _reacher(state, holder)
    if defender is None or seconds <= 0.0 or holder.posting:
        return 0.0
    odds = duel_odds(defender, holder)
    ball = state.ball
    live = ball.dribbled and not ball.picked_up and body_in_front(defender, holder)
    dead = odds.pickup * DEAD_LOSS if live else 0.0
    per_duel = odds.lost + dead
    every = duel_every(state, holder, defender) / STALL_HZ  # seconds between duels at a full stall
    ticks = stood(state) or 0
    keep, t = 1.0, 0.0
    while t < seconds:
        step = min(RISK_STEP, seconds - t)
        ahead = replace(state, stand=(holder.id, state.tick - ticks - round((t + step) * STALL_HZ)))
        level = stall(ahead, STALL_HZ)
        keep *= (1.0 - per_duel) ** (level * step / every)
        t += step
    return 1.0 - keep


def press_standing(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """A holder standing on the ball (sim/stall.py) is challenged by his man, once he is
    on him (REACH, the man in front if any, else the nearest hand), every `duel_every` /
    stall ticks of his stand: a reach-in takes it at the duel's strip odds; if he has been
    dribbling and the man is in front of him (`body_in_front`), the dig makes him pick it up at
    its pickup odds, wherever he is. He is not attacking, so nobody is beaten and
    nobody contains him."""
    ball = state.ball
    ticks = stood(state)
    if ticks is None:
        return state, []
    holder = state.player(ball.holder)
    level = stall(state, STALL_HZ)
    if level == 0.0 or not standing(state, holder):
        return state, []
    defender = _guard(state, holder) or _reacher(state, holder)
    if defender is None:
        return state, []
    every = max(1, round(duel_every(state, holder, defender) / level))
    if ticks % every:
        return state, []
    odds = duel_odds(defender, holder)
    foul = min(swipe_foul(defender, holder, False), 1.0 - odds.strip)
    roll = rng.random()
    log.debug("tick %d: %s presses %s, standing (stall %.2f)", state.tick, defender.id,
              holder.id, level)
    if roll < odds.strip:
        return knocked_loose(state, holder.id, defender.id, rng)  # off the presser's hand
    if roll >= 1.0 - foul:  # off the top of the roll, as in the duel
        return reach_in(state, rng, defender)
    if ball.dribbled and not ball.picked_up and body_in_front(defender, holder) \
            and roll < odds.strip + min(odds.pickup, 1.0 - odds.strip - foul):
        state = replace(state, ball=replace(ball, picked_up=True))
        return state, [PickedUp(state.tick, holder.id, defender.id)]
    return state, []


def deep_pickup(to_rim: float) -> float:
    """How much likelier a contained drive `to_rim` feet out ends in a pickup than one at
    PICKUP_WITHIN: 1 there, rising to 1 + DEEP_PICKUP at the rim."""
    depth = max(0.0, 1.0 - to_rim / PICKUP_WITHIN)
    return 1.0 + DEEP_PICKUP * depth


def _update(state: GameState, player: Player) -> GameState:
    return replace(state, players=tuple(player if p.id == player.id else p
                                        for p in state.players))
