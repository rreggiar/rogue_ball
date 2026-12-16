"""On-ball defense: the handler's defender can contain him, strip him, or get beaten.

While the ball is held by a handler on the move (faster than ON_THE_MOVE) and an opponent is
goal side of him within REACH, that defender duels him every so often. One roll, three
outcomes, the risk / reward / miss of guarding the ball, and a fourth that comes of staying
in front:

- strip (reward): the defender takes the ball; the possession changes.
- beaten (miss): the defender is frozen for a moment and the handler goes by.
- picked up: a drive stopped within PICKUP_WITHIN of the rim, where he has committed to
  it, ends with the handler stopping his dribble (farther out he just resets). He stands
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
  front of a drive) duels when he meets it, off the schedule.
- strip odds: the defender's hands and length against the handler's handle; a handler
  without composure coughs it up more; a gambler (low discipline) reaches more.
- pickup odds: on-ball defense against the handler's handle; a composed handler keeps
  his dribble alive more.
- beaten odds: burst (first step x top speed) and handle against on-ball defense; a
  gambler gets beaten more, and so does a defender not set (sim/readiness.py), up to
  1 + UNSET_BEATEN times as often. In the post (a handler inside the short zone, backing down),
  weight and finishing take the place of burst and handle: size and touch win there.
- retreating (moving away from the rim, e.g. a pull back): only the strip is rolled; he is
  giving the ground himself, so he is neither contained nor blowing by anyone.
- containment: the handler gains ground toward the rim at CONTAIN_PACE of the defender's
  top speed, less for a better on-ball defender; a beaten defender is frozen longer if he is slow to react
  (awareness).
"""

import logging
import random
from dataclasses import dataclass, replace

from rogue_ball.court import Point
from rogue_ball.sim.events import BallStripped, BeatenOnBall, Event, PickedUp, PossessionStarted
from rogue_ball.sim.possession import change_possession, in_frontcourt
from rogue_ball.sim.profile import edge, tilt
from rogue_ball.sim.readiness import readiness
from rogue_ball.sim.shooting import SHORT_WITHIN
from rogue_ball.sim.state import BallHeld, BreakDefense, GameState, Player

log = logging.getLogger(__name__)

DUEL_TICKS = 10  # 0.5 s at 20 Hz between duels
PRESS_DUEL_TICKS = 4  # 0.2 s: a press attacks the ball more often
REACH = 4.0  # feet: a defender this close, goal side, is guarding the ball
ON_THE_MOVE = 2.0  # feet per second: a handler slower than this is not attacking anyone
CONTAIN_PACE = 0.25  # share of the defender's top speed he gives up toward the rim while containing
BEATEN_TICKS = 10  # 0.5 s a beaten average defender stands frozen

# Placeholder odds for two average players, and how hard each profile input moves them
# (`edge` / `tilt` exponents: at the extremes a factor of e**k).
BASE_STRIP = 0.02
BASE_BEATEN = 0.10
BASE_PICKUP = 0.05
PICKUP_WITHIN = 20.0  # feet from the rim: a drive stopped inside this can end in a pickup
SKILL_K = 2.0  # hands vs handle, handle vs on-ball D
COMPOSURE_K = 1.0
GAMBLE_K = 1.0  # discipline: a gambler strips and gets beaten more
MOTOR_K = 1.0  # incidence
CONTAIN_K = 0.5  # on-ball D tightens the contain pace
AWARENESS_K = 1.0  # recovery from a beat
UNSET_BEATEN = 2.0  # a defender not set at all is beaten up to (1 + this) times as often


@dataclass(frozen=True)
class DuelOdds:
    strip: float
    beaten: float
    pickup: float


def _speed(p: Player) -> float:
    return (p.velocity.x ** 2 + p.velocity.y ** 2) ** 0.5


def _burst(p: Player) -> float:
    return p.acceleration * p.max_speed


def ball_defender(state: GameState) -> Player | None:
    """The opponent guarding the ball: goal side of a moving handler, within REACH, not
    frozen; the nearest such one."""
    ball = state.ball
    if not isinstance(ball, BallHeld):
        return None
    holder = state.player(ball.holder)
    if _speed(holder) < ON_THE_MOVE:
        return None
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


def contain_pace(defender: Player) -> float:
    """Feet per second of ground toward the rim this defender gives while containing."""
    return defender.max_speed * CONTAIN_PACE / tilt(defender.profile.on_ball_d, CONTAIN_K)


def beaten_ticks(defender: Player) -> int:
    return max(1, round(BEATEN_TICKS / tilt(defender.profile.awareness, AWARENESS_K)))


def duel(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Run the on-ball duel on duel ticks; see the module docstring."""
    defender = ball_defender(state)
    if defender is None:
        return state, []
    holder = state.player(state.ball.holder)
    every = duel_every(state, holder, defender)
    if state.tick % every and holder.dueled_by == defender.id:
        return state, []
    holder = replace(holder, dueled_by=defender.id)
    state = _update(state, holder)
    odds = duel_odds(defender, holder, in_post(state, holder))
    roll = rng.random()
    if roll >= odds.strip and retreating(state, holder):
        return state, []
    if roll < odds.strip:
        stripped = BallStripped(state.tick, defender.id, holder.id)
        state = change_possession(state, defender.team, defender.id)
        return state, [stripped, PossessionStarted(state.tick, str(state.offense),
                                                   state.possession)]
    if roll < odds.strip + odds.beaten:
        frozen = replace(defender, held_until=state.tick + beaten_ticks(defender))
        return _update(state, frozen), [BeatenOnBall(state.tick, holder.id, defender.id)]
    committed = holder.position.distance_to(state.basket) <= PICKUP_WITHIN
    if committed and roll < odds.strip + odds.beaten + odds.pickup:
        stopped = replace(holder, target=holder.position, route=(), velocity=Point(0.0, 0.0))
        state = replace(_update(state, stopped), ball=BallHeld(holder.id, picked_up=True))
        return state, [PickedUp(state.tick, holder.id, defender.id)]
    log.debug("tick %d: %s contains %s", state.tick, defender.id, holder.id)
    held = replace(holder, contained_until=state.tick + every, contain_pace=contain_pace(defender))
    return _update(state, held), []


def _update(state: GameState, player: Player) -> GameState:
    return replace(state, players=tuple(player if p.id == player.id else p
                                        for p in state.players))
