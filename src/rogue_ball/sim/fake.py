"""The shot fake: the holder shows the shot, and the man closing on him may bite.

`ShotFake` (the user's key, or the autopilot) stops the holder for FAKE_TICKS with the ball
up. Each opponent in front of him (nearer the rim) within FAKE_RANGE bites or not, rolled
once each:

- incidence is the holder's: he fakes when he chooses to, once per hold (`BallHeld.faked_at`).
- success is the ratings': SET_BITE times BASE_BITE for an average defender set on him
  (sim/readiness.py), rising with how unset he is to (1 + UNSET_BEATEN) times BASE_BITE for
  one not set at all, as a closeout flying at him is beaten off the dribble (sim/onball.py);
  a gambler (low discipline) bites more; and the fake is as
  good as the shot it shows (his skill from where he stands, `shooting.skill_factor`): a
  non-shooter's fake is not respected.

A man who bites has left his feet: aloft for the fake, his closeout carrying him on at
the speed he had, then landing to brake on it for the beaten time (`onball.beaten_ticks`),
so the holder can go by him; how far by is how hard he was coming (sim/movement.py). The ball keeps who bit
(`BallHeld.bitten`) so the screen shows him leave his feet (render/motion.py).

A fake from triple threat (he has not dribbled this hold, sim/dribble.py) keeps his dribble:
he can still put it down and go. A fake after he has dribbled ends it (`picked_up`): he
can only pass or shoot.
"""

import logging
import random

from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import ShotFake
from rogue_ball.sim.events import CommandRejected, Event, FakeBit, ShotFaked
from rogue_ball.sim.onball import UNSET_BEATEN, beaten_ticks
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.readiness import readiness
from rogue_ball.sim.shooting import skill_factor, zone_at
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

FAKE_TICKS = 6  # 0.3 s with the ball up
FAKE_RANGE = 10.0  # feet: a man closing from this near can be sold
BASE_BITE = 0.15  # placeholder: the bite odds' scale, an average defender against an average shooter
SET_BITE = 0.4  # placeholder: a set man bites SET_BITE * BASE_BITE
GAMBLE_K = 1.0  # discipline: a gambler leaves his feet more


def fakeable(state: GameState, holder: Player) -> list[Player]:
    """The opponents a fake can sell: in front of him within FAKE_RANGE, not still reacting."""
    rim = state.basket
    return [d for d in state.team(holder.team.opponent)
            if d.position.distance_to(holder.position) <= FAKE_RANGE
            and d.position.distance_to(rim) < holder.position.distance_to(rim)
            and d.held_until <= state.tick]


def bite_odds(state: GameState, defender: Player, holder: Player) -> float:
    """The chance `defender` bites on `holder`'s fake (the module docstring)."""
    zone, distance, _ = zone_at(holder.position, state.basket)
    shooter = min(1.0, skill_factor(holder.profile, zone, distance))
    unset = SET_BITE + (1.0 + UNSET_BEATEN - SET_BITE) * (1.0 - readiness(defender, holder))
    return min(1.0, BASE_BITE * unset * tilt(defender.profile.discipline, -GAMBLE_K) * shooter)


def shot_fake(state: GameState, cmd: ShotFake,
              rng: random.Random) -> tuple[GameState, list[Event]]:
    ball = state.ball
    if not (isinstance(ball, BallHeld) and ball.holder == cmd.player):
        return state, [CommandRejected(state.tick, repr(cmd), "he does not hold the ball")]
    if ball.faked_at is not None or ball.shot_at is not None or ball.handoff_to is not None:
        return state, [CommandRejected(state.tick, repr(cmd), "he has faked or is committed")]
    holder = state.player(cmd.player)
    events: list[Event] = [ShotFaked(state.tick, holder.id)]
    frozen = {holder.id: replace(holder, target=holder.position, route=(),
                                 held_until=state.tick + FAKE_TICKS)}
    for d in fakeable(state, holder):
        if rng.random() < bite_odds(state, d, holder):
            frozen[d.id] = replace(d, held_until=state.tick + FAKE_TICKS + beaten_ticks(d),
                                   aloft_until=state.tick + FAKE_TICKS)
            events.append(FakeBit(state.tick, d.id, holder.id))
            log.debug("tick %d %s bites on %s's fake", state.tick, d.id, holder.id)
    players = tuple(frozen.get(p.id, p) for p in state.players)
    if ball.dribbled:
        log.debug("tick %d %s fakes off the dribble: picked up", state.tick, holder.id)
    bitten = tuple(e.defender for e in events if isinstance(e, FakeBit))
    held = replace(ball, faked_at=state.tick, picked_up=ball.picked_up or ball.dribbled,
                   bitten=bitten)
    return replace(state, players=players, ball=held), events
