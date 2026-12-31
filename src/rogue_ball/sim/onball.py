"""On-ball defense: the handler's defender can contain him, strip him, or get beaten.

While the ball is held by a handler on the move (faster than ON_THE_MOVE) and an opponent is
goal side of him within REACH, that defender duels him every so often. One roll, three
outcomes, the risk / reward / miss of guarding the ball, and a fourth that comes of staying
in front:

- strip (reward): the defender knocks the ball loose (sim/carom.py `knocked_loose`); the
  race for it decides whose it is (sim/rebounding.py), a steal if the defense gets it.
- beaten (miss): the defender is caught reacting for a moment (`held_until`): no new step,
  he brakes on the run he had (sim/movement.py) and is off balance in contact (sim/contact.py),
  so the handler goes by him, round or through, free of any containment he was under.
- picked up: a drive stopped within PICKUP_WITHIN of the rim, where he has committed to
  it, ends with the handler stopping his dribble (farther out he just resets). The deeper
  he is contained, the less room he has to keep it alive: the pickup odds grow to
  1 + DEEP_PICKUP times at the rim (`deep_pickup`), so a contained drive stalls short of it. He
  brakes to a stop (sim/movement.py: no step but the ones that stop him), then stands
  (pivoting) and can only pass or shoot (`BallHeld.picked_up`), with the shot clock
  running; a catch is a new dribble.
- contained (the rest): the defender stays in front; until the next duel the handler
  gains ground toward the rim no faster than the defender gives it (`contain_pace`). He
  is free across the floor and away from it: he can probe, pull up or kick, and the next
  duel can still beat the defender.

Calls set how often a duel happens; the players' profiles set who wins it and by how much
(sim/profile.py):

- incidence: every DUEL_TICKS, or PRESS_DUEL_TICKS while a full-court press is on the ball
  in the offense's backcourt; a defender with more motor attacks the ball more often. A
  defender new to the ball (one the handler has not just dueled, such as help arriving in
  front of a drive) duels when he meets it, off the schedule. That meeting can beat,
  contain or pick him up, but not strip him: strip exposure is time on the ball, carried
  by the scheduled duels, so defenders trading the ball don't multiply the strips.
- strip odds: the defender's hands and length against the handler's handle; a handler
  without composure coughs it up more; a gambler (low discipline) reaches more. Those are
  the odds at a protected dribble against a man GUARD_DISTANCE off; the duel scales them by
  where the ball actually is (`ball_in_reach`): nearer his hand, a man tight on him or the
  ball crossing in front on a move, more; a man sagged off, less.
- pickup odds: on-ball defense against the handler's handle; a composed handler keeps
  his dribble alive more.
- a big showing on the ball (hedge, blitz: `defense.showing`) who is beaten is gone round
  wide: he is caught reacting as usual, but the handler is held to his containing pace until the
  next duel, the time the show buys the guard to get back in front.
- beaten odds: burst (first step x top speed) and handle against on-ball defense; a
  gambler gets beaten more, and so does a defender not set (sim/readiness.py), up to
  1 + UNSET_BEATEN times as often. In the post (a handler inside the short zone, backing down),
  weight and finishing take the place of burst and handle: size and touch win there.
- retreating (moving away from the rim, e.g. a pull back): only the strip is rolled; he is
  giving the ground himself, so he is neither contained nor blowing by anyone.
- containment: the handler gains ground toward the rim at CONTAIN_PACE of the defender's
  top speed, less for a better on-ball defender, and less the deeper he is: inside
  PICKUP_WITHIN the defender has his feet in the paint and gives ground in proportion to
  what is left (`give_ground`), so a contained drive stalls short of the rim, where the
  duels go on (a pickup, a beat) and the handler has to stop for a floater or kick; a beaten defender reacts longer if he is slow to react
  (awareness).

Standing on the ball (sim/stall.py): a holder who stands past the stall count's start is
not let be. His man, on him, goes at the ball on a schedule that tightens with the stall
(`press_standing`): the strip odds, and the pickup odds if he has been dribbling. No beat
and no containment: he is not attacking anyone.

A move: a handler on the move pointed CROSS_TURN or more off where he was headed (a
crossover, a between-the-legs, a sharp redirect: `point`, by a Steer or a Drive) puts his
next duel, if it comes within one duel's time, to his handle. His beaten odds rise CROSS_BEATEN times, by his handle against the
defender's on-ball D (CROSS_K): a great handle wrong-foots his man, a poor one barely moves
him. The ball crosses in front of the defender (`ball_in_reach`): against a man at
GUARD_DISTANCE it is about three times nearer his hand than a protected dribble. The move costs what the turn costs: speed (movement.py), the ground a
straight drive would have made. The duel's schedule is the cap: changing direction more
often does not roll more often. And a move only works on a man who bit: the bonus is in
proportion to how far the defender is sold (`sold`), his momentum along the run the handler
just left, out to SOLD_SHARE of his top speed. A man sliding with a long drive is wrong-footed
by the cross; a man the handler has wiggled at every tenth of a second has not moved off his
spot and is not (user, steering_2.jsonl: rapid h/k toggles beat 17 of 21 duels). A drive
from a stand at a faced-up man (sim/driving.py) is a move with no run to sell: its full bonus.

Trapped (sim/trap.py: the trapper and another defender both within REACH), the duel is a
trap duel, moving or standing, on the trapper's schedule, from both defenders' odds:

- strip: their strip odds summed, x TRAP_STRIP.
- split: the lesser of their beaten odds x TRAP_SPLIT (he has to beat both); both are
  caught reacting and he is loose.
- pickup: their pickup odds summed, x TRAP_PICKUP, anywhere on the floor.
- contained: he gives no ground. With his dribble picked up only the strip is rolled.
"""

import logging
import math
import random
from dataclasses import dataclass

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.carom import knocked_loose
from rogue_ball.sim.defense import GUARD_DISTANCE, showing
from rogue_ball.sim.events import (
    BeatenOnBall,
    Crossed,
    Event,
    PickedUp,
)
from rogue_ball.sim.possession import in_frontcourt
from rogue_ball.sim.profile import edge, tilt
from rogue_ball.sim.readiness import readiness
from rogue_ball.sim.shooting import SHORT_WITHIN
from rogue_ball.sim.stall import stall, standing, stood
from rogue_ball.sim.state import BallHeld, BreakDefense, GameState, Player, Trapping

log = logging.getLogger(__name__)

DUEL_TICKS = 10  # 0.5 s at 20 Hz between duels
PRESS_DUEL_TICKS = 4  # 0.2 s: a press attacks the ball more often
REACH = 4.0  # feet: a defender this close, goal side, is guarding the ball
ON_THE_MOVE = 2.0  # feet per second: a handler slower than this is not attacking anyone
CONTAIN_PACE = 0.25  # share of the defender's top speed he gives up toward the rim while containing
BEATEN_TICKS = 10  # 0.5 s a beaten average defender takes no new step (reacting)
STALL_HZ = 20  # sim ticks a second (sim/step.py TICK_HZ), for the stall count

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
CONTAIN_K = 0.5  # on-ball D tightens the contain pace
AWARENESS_K = 1.0  # recovery from a beat
UNSET_BEATEN = 2.0  # a defender not set at all is beaten up to (1 + this) times as often
CROSS_TURN = 60.0  # degrees between where he was headed and where he is pointed: a move
CROSS_BEATEN = 2.0  # placeholder: a move by an even handle doubles his beaten odds
CROSS_K = 3.0  # handle vs on-ball D on the move's beaten odds: x1.1 at 0.3 vs 0.5, x3.6 at 0.7
DRIBBLE_OUT = 0.5  # placeholder: feet the dribble is out from the handler's body
FINGERTIP = 0.5  # feet: the nearest the ball comes to a defender's hand (body to body)
SOLD_SHARE = 0.5  # placeholder: a defender carried this share of his top speed along the run left is fully sold
TRAP_STRIP = 1.0  # trap duel: x the two defenders' strip odds summed
TRAP_SPLIT = 0.5  # x the lesser of their beaten odds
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
    """The opponent guarding the ball: goal side of a moving handler, within REACH, not
    still reacting; the nearest such one."""
    ball = state.ball
    if not isinstance(ball, BallHeld):
        return None
    holder = state.player(ball.holder)
    if _speed(holder) < ON_THE_MOVE:
        return None
    return _guard(state, holder)


def _guard(state: GameState, holder: Player) -> Player | None:
    """The nearest opponent goal side of `holder` within REACH, not still reacting."""
    rim = state.basket
    guards = [d for d in state.team(holder.team.opponent)
              if d.position.distance_to(holder.position) <= REACH
              and d.position.distance_to(rim) < holder.position.distance_to(rim)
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
    length = (defender.body.wingspan_in / holder.body.wingspan_in) ** 2
    strip = (BASE_STRIP * edge(d.hands, h.handle, SKILL_K) * tilt(h.composure, -COMPOSURE_K)
             * gamble * length)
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


def sold(defender: Player, holder: Player) -> float:
    """0..1: how far `defender` bit on the run `holder`'s move turned off (the module
    docstring). His speed along the part of the old heading the new one gave up, against
    SOLD_SHARE of his top speed; 1 for a move from a stand."""
    old = holder.moved_from
    if old is None:
        return 1.0
    nx, ny = holder.target.x - holder.position.x, holder.target.y - holder.position.y
    n = math.hypot(nx, ny)
    if n == 0.0:
        return 0.0
    gx, gy = old.x - nx / n, old.y - ny / n  # the part of the old run given up
    g = math.hypot(gx, gy)
    if g == 0.0:
        return 0.0
    along = (defender.velocity.x * gx + defender.velocity.y * gy) / g
    return min(1.0, max(0.0, along / (SOLD_SHARE * defender.max_speed)))


def move_odds(odds: DuelOdds, defender: Player, holder: Player) -> DuelOdds:
    """A duel on a move (see the module docstring): the beat is the handle's, as far as
    the defender was sold. The strip is the ball's: it crosses in front of him (`ball_in_reach`)."""
    full = CROSS_BEATEN * edge(holder.profile.handle, defender.profile.on_ball_d, CROSS_K)
    beaten = min(odds.beaten * (1.0 + (full - 1.0) * sold(defender, holder)), 1.0 - odds.strip)
    return replace(odds, beaten=beaten, pickup=min(odds.pickup, 1.0 - odds.strip - beaten))


def ball_in_reach(defender: Player, holder: Player, in_front: bool) -> float:
    """How much nearer the defender's hand the ball is than in the duel the odds are
    priced at (`duel_odds`: a protected dribble against a man GUARD_DISTANCE off): the
    multiple on the strip odds. The dribble is DRIBBLE_OUT from the handler's body, on his
    far side from the defender, or crossing in front of him on a move (`in_front`)."""
    out = holder.body.radius + DRIBBLE_OUT
    gap = defender.position.distance_to(holder.position)
    ball = max(gap - out if in_front else gap + out, FINGERTIP)
    return (GUARD_DISTANCE + out) / ball


def contain_pace(defender: Player) -> float:
    """Feet per second of ground toward the rim this defender gives while containing."""
    return defender.max_speed * CONTAIN_PACE / tilt(defender.profile.on_ball_d, CONTAIN_K)


def beaten_ticks(defender: Player) -> int:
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
    """The trap duel's odds, from both defenders' (see the module docstring)."""
    a, b = duel_odds(other, holder), duel_odds(trapper, holder)
    strip = min((a.strip + b.strip) * TRAP_STRIP, 1.0)
    split = min(min(a.beaten, b.beaten) * TRAP_SPLIT, 1.0 - strip)
    pickup = min((a.pickup + b.pickup) * TRAP_PICKUP, 1.0 - strip - split)
    return DuelOdds(strip=strip, beaten=split, pickup=pickup)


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
    if state.ball.picked_up:
        return state, []
    if roll < odds.strip + odds.beaten:
        events: list[Event] = []
        for d in (other, trapper):
            state = _update(state, replace(d, held_until=state.tick + beaten_ticks(d)))
            events.append(BeatenOnBall(state.tick, holder.id, d.id))
        return state, events
    if roll < odds.strip + odds.beaten + odds.pickup:
        stopped = replace(holder, target=holder.pull_up, route=())
        state = replace(_update(state, stopped), ball=replace(state.ball, picked_up=True))
        return state, [PickedUp(state.tick, holder.id, trapper.id)]
    held = replace(holder, contained_until=state.tick + duel_every(state, holder, trapper),
                   contain_pace=0.0)
    return _update(state, held), []


def duel(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Run the on-ball duel on duel ticks; see the module docstring."""
    pair = trap_pair(state)
    if pair is not None:
        return trap_duel(state, rng, *pair)
    defender = ball_defender(state)
    if defender is None:
        return press_standing(state, rng)
    if state.player(state.ball.holder).posting:
        return state, []  # a posting handler's duel is the back-down (sim/post.py)
    holder = state.player(state.ball.holder)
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
            odds = move_odds(odds, defender, holder)
            moves = [Crossed(state.tick, holder.id, defender.id)]
        state = _update(state, replace(holder, moved_at=None, moved_from=None))  # one duel per move
        holder = state.player(holder.id)
    odds = replace(odds, strip=min(odds.strip * ball_in_reach(defender, holder, in_front), 1.0))
    if meeting:
        odds = replace(odds, strip=0.0)
    roll = rng.random()
    if roll >= odds.strip and retreating(state, holder):
        return state, []
    if roll < odds.strip:
        state, knocked = knocked_loose(state, holder.id, defender.id, rng)
        return state, [*moves, *knocked]
    if roll < odds.strip + odds.beaten:
        reacting = replace(defender, held_until=state.tick + beaten_ticks(defender))
        beaten = [*moves, BeatenOnBall(state.tick, holder.id, defender.id)]
        if showing(state, defender):  # round the show, but wide: time for the guard
            holder = replace(holder, contained_until=state.tick + every,
                             contain_pace=contain_pace(defender) * give_ground(to_rim))
        else:  # past his man: nobody is holding him in any more
            holder = replace(holder, contained_until=0, contain_pace=0.0)
        state = _update(state, holder)
        return _update(state, reacting), beaten
    pickup = min(odds.pickup * deep_pickup(to_rim), 1.0 - odds.strip - odds.beaten)
    if to_rim <= PICKUP_WITHIN and roll < odds.strip + odds.beaten + pickup:
        stopped = replace(holder, target=holder.pull_up, route=())
        state = replace(_update(state, stopped), ball=replace(state.ball, picked_up=True))
        return state, [*moves, PickedUp(state.tick, holder.id, defender.id)]
    log.debug("tick %d: %s contains %s", state.tick, defender.id, holder.id)
    held = replace(holder, contained_until=state.tick + every,
                   contain_pace=contain_pace(defender) * give_ground(to_rim))
    return _update(state, held), moves


DEAD_LOSS = 0.05  # placeholder: a dead dribble's cost, the chance its forced, harried pass is lost
RISK_STEP = 0.5  # seconds: the stand ahead is priced in steps this long


def stand_risk(state: GameState, holder: Player, seconds: float) -> float:
    """The chance he loses the ball standing on it `seconds` more, as `press_standing`
    would come for him: the stall growing from where it is (sim/stall.py), a reach-in
    every `duel_every` / stall ticks by the man on him, each a strip the defense comes
    up with (`DuelOdds.lost`) or, with a live dribble that has been used, a pickup costing DEAD_LOSS. Nobody on
    him (`_guard`), nothing. What the holder weighs a stand against moving it on
    (sim/autopilot.py, sim/endgame.py)."""
    defender = _guard(state, holder)
    if defender is None or seconds <= 0.0 or holder.posting:
        return 0.0
    odds = duel_odds(defender, holder)
    ball = state.ball
    dead = odds.pickup * DEAD_LOSS if ball.dribbled and not ball.picked_up else 0.0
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
    on him (REACH, goal side), every `duel_every` / stall ticks of his stand: a reach-in
    takes it at the duel's strip odds; if he has been dribbling, the dig makes him pick it
    up at its pickup odds, wherever he is. He is not attacking, so nobody is beaten and
    nobody contains him."""
    ball = state.ball
    ticks = stood(state)
    if ticks is None:
        return state, []
    holder = state.player(ball.holder)
    level = stall(state, STALL_HZ)
    if level == 0.0 or not standing(state, holder):
        return state, []
    defender = _guard(state, holder)
    if defender is None:
        return state, []
    every = max(1, round(duel_every(state, holder, defender) / level))
    if ticks % every:
        return state, []
    odds = duel_odds(defender, holder)
    roll = rng.random()
    log.debug("tick %d: %s presses %s, standing (stall %.2f)", state.tick, defender.id,
              holder.id, level)
    if roll < odds.strip:
        return knocked_loose(state, holder.id, defender.id, rng)  # off the presser's hand
    if ball.dribbled and not ball.picked_up and roll < odds.strip + odds.pickup:
        state = replace(state, ball=replace(ball, picked_up=True))
        return state, [PickedUp(state.tick, holder.id, defender.id)]
    return state, []


def give_ground(to_rim: float) -> float:
    """Share of his contain pace a defender gives a handler `to_rim` feet out: all of it
    beyond PICKUP_WITHIN, then in proportion to the ground left."""
    return min(1.0, to_rim / PICKUP_WITHIN)


def deep_pickup(to_rim: float) -> float:
    """How much likelier a contained drive `to_rim` feet out ends in a pickup than one at
    PICKUP_WITHIN: 1 there, rising to 1 + DEEP_PICKUP at the rim."""
    depth = max(0.0, 1.0 - to_rim / PICKUP_WITHIN)
    return 1.0 + DEEP_PICKUP * depth


def _update(state: GameState, player: Player) -> GameState:
    return replace(state, players=tuple(player if p.id == player.id else p
                                        for p in state.players))
