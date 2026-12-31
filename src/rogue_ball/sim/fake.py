"""The shot fake: the holder shows the shot, and the man closing on him may bite.

`ShotFake` (the user's key, or the autopilot) stops the holder for FAKE_TICKS with the ball
up. Incidence is the holder's: he fakes when he chooses to, once per hold
(`BallHeld.faked_at`).

Whether a defender bites is whether he would jump at the shot the fake shows, and when.
That shot would be out of the holder's hands in `release_in`: what is left of his gather
(sim/gather.py) and the rise of the shot, the fake's own length. Each opponent in front of
him (nearer the rim), not still reacting, has a contest plan for it (`takeoff`):

- on his feet: he can be stopped (below screens.STANDING) within his hand's reach
  (hands.hand_reach, the arm model blocks and contests use) of the shooter by the release, as his acceleration and top speed
  allow, and his braking distance from the run he has (`braking_distance`) ends short of
  the shooter's body. He jumps with the release; a set man close in is this man, fakeable
  at the gather. A man still running must decide by his brake point (past it he can no
  longer stop short of the shooter), so the faster he comes the sooner he must decide.
- carried: he cannot stop in time but his speed carries him within reach by the release, a
  closeout flying in. He must leave his feet as he comes into reach (or at the release, if
  later). His closeout is already his jump: he is committed.
- neither (too far to get a hand up by the release, sitting back or coming slowly): he would
  not jump at a real shot, so he does not jump at the fake.

Then whether he bites is his read (`bite_odds`), the one die. His read takes his reaction
time (sim/reaction.py, awareness); the share of it still to come when he must decide
is how blind he goes (`blind`), and a committed man goes fully blind. He bites at
MISREAD of BITE with his full read, rising to BITE fully blind; a gambler (low discipline)
bites more, and the fake is as good as the shot it shows (his skill from where he stands,
`shooting.skill_factor`): a non-shooter's fake is not respected. So a set man near a
gathered shooter can bite, a quick reader less, a hard closeout most.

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
from rogue_ball.sim.gather import gathering_left
from rogue_ball.sim.hands import hand_reach
from rogue_ball.sim.onball import beaten_ticks
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.screens import STANDING
from rogue_ball.sim.shooting import skill_factor, zone_at
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

FAKE_TICKS = 6  # 0.3 s with the ball up
HZ = 20  # sim ticks a second (sim/step.py TICK_HZ)
SHOT_RISE = FAKE_TICKS / HZ  # seconds: the shot the fake shows is out of his hands as the fake ends
BITE = 0.3  # placeholder: an average closer gone blind bites on an average shooter's fake
MISREAD = 0.35  # placeholder: share of BITE he still bites at with his full read
GAMBLE_K = 1.0  # discipline: a gambler leaves his feet more


def release_in(state: GameState, holder: Player) -> float:
    """Seconds until the shot the fake shows would leave `holder`'s hands."""
    return gathering_left(state, HZ) + SHOT_RISE


def closing_speed(defender: Player, holder: Player) -> float:
    """`defender`'s speed toward `holder`, ft/s (0 moving away)."""
    gap = defender.position.distance_to(holder.position)
    if gap == 0.0:
        return 0.0
    ux = (holder.position.x - defender.position.x) / gap
    uy = (holder.position.y - defender.position.y) / gap
    return max(0.0, defender.velocity.x * ux + defender.velocity.y * uy)


def stopped_cover(speed: float, accel: float, top: float, seconds: float) -> float | None:
    """Most feet a man at `speed` covers in `seconds` and is stopped (below STANDING) at the
    end: speeding up toward `top`, then braking. None if he cannot shed his speed in time."""
    if speed - STANDING > accel * seconds:
        return None
    if speed <= STANDING and seconds <= 0.0:
        return 0.0
    peak = max(speed, min(top, (accel * seconds + speed) / 2.0))
    up, down = (peak - speed) / accel, peak / accel
    cruise = max(0.0, seconds - up - down)
    return (peak * peak - speed * speed) / (2.0 * accel) + peak * cruise + peak * peak / (2.0 * accel)


def braking_distance(speed: float, accel: float) -> float:
    """Feet a man at `speed` runs on while braking at `accel` to below STANDING (the braking
    of sim/movement.py `steer`)."""
    return max(0.0, speed * speed - STANDING * STANDING) / (2.0 * accel)


def takeoff(state: GameState, defender: Player, holder: Player) -> tuple[float, bool] | None:
    """(seconds until he must decide to leave his feet, committed) in `defender`'s contest
    of the shot the fake shows, were it real; None if he would not jump at it (the module
    docstring)."""
    seconds = release_in(state, holder)
    gap = defender.position.distance_to(holder.position)
    short = gap - hand_reach(defender)  # inside his reach his hand is on the shot
    speed = closing_speed(defender, holder)
    cover = stopped_cover(speed, defender.acceleration, defender.max_speed, seconds)
    room = max(0.0, gap - defender.body.radius - holder.body.radius)  # short of the shooter
    stop = braking_distance(speed, defender.acceleration)
    if cover is not None and short <= cover and stop <= room:
        if speed <= STANDING:
            return seconds, False  # set: he jumps with the release
        return min(seconds, (room - stop) / speed), False  # he must decide by his brake point
    if short <= speed * seconds:
        return min(seconds, max(0.0, short) / max(speed, 1e-9)), True  # carried in: he goes as he arrives
    return None


def blind(state: GameState, defender: Player, holder: Player) -> float | None:
    """Share of his read still to come when he must decide (1: none of it, or
    committed); None if he would not jump at the shot."""
    plan = takeoff(state, defender, holder)
    if plan is None:
        return None
    seconds, committed = plan
    if committed:
        return 1.0
    read = reaction_ticks(defender, HZ) / HZ
    return min(1.0, max(0.0, 1.0 - seconds / read)) if read > 0.0 else 0.0


def fakeable(state: GameState, holder: Player) -> list[Player]:
    """The opponents a fake can sell: in front of him, not still reacting, who would jump
    to contest the shot it shows (`takeoff`)."""
    rim = state.basket
    return [d for d in state.team(holder.team.opponent)
            if d.position.distance_to(rim) < holder.position.distance_to(rim)
            and d.held_until <= state.tick and takeoff(state, d, holder) is not None]


def bite_odds(state: GameState, defender: Player, holder: Player) -> float:
    """The chance `defender` bites on `holder`'s fake: none if he would not jump at the
    shot, else his misread (the module docstring)."""
    gone = blind(state, defender, holder)
    if gone is None:
        return 0.0
    zone, distance, _ = zone_at(holder.position, state.basket)
    shooter = min(1.0, skill_factor(holder.profile, zone, distance))
    read = MISREAD + (1.0 - MISREAD) * gone
    return min(1.0, BITE * read * tilt(defender.profile.discipline, -GAMBLE_K) * shooter)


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
