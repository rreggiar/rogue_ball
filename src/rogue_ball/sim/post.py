"""Post-ups: the seal, the entry, the back-down, the post moves, and the double.

A player posts up with `PostUp`. Off the ball he runs to the block on the ball's side
(POST_SPOT, just outside the lane, so his three-second count does not run) and seals
there; with the ball (dribble alive, in the frontcourt, within POST_RANGE of the rim) he
turns his back to the basket where he stands (sim/facing.py). The entry is an ordinary
pass: a defender fronting or three-quartering him (a deny: `SetDeny` slides him into the
passing lane, sim/defense.py) is in its lane and reads it like any other.

Calls set how often each contest happens (DUEL_TICKS, scaled by the defender's motor, as
the on-ball duel: `onball.duel_every`); the two players' profiles and bodies decide it:

- seal: a post man at his block, his defender behind him (goal side, within REACH),
  pins him there for SEAL_TICKS on a win: the defender cannot front, help or contest
  until he gets round. BASE_SEAL for an even matchup, x (weight ratio)^2 x (height
  ratio)^2 (strength and size), x post against on-ball D (POST_K). A defender in front
  of him (a deny) is not on his back: there is nothing to seal.
- back-down (a posting holder's `Drive`): each duel the defender behind him either holds
  his ground (the post man gains nothing toward the rim until the next) or gives a step
  (BACK_PACE for the duel's time): BASE_GAIN x (weight ratio)^2 x post against on-ball
  D. Ball security is the on-ball duel's strip (hands against handle). He keeps his
  dribble: a man backing down is not stood up the way a face-up drive is (no pickup,
  `onball.deep_pickup` is for drives), but he is in the lane, where the three-second
  count runs (sim/three_seconds.py).
- drop step (`PostMove`): one roll, BASE_DROP x (burst ratio)^2 x post against on-ball D.
  A win spins him past his man (frozen, `onball.beaten_ticks`; help reads the beat as for
  a drive) to the rim, no longer posting; a loss stands him up: he picks up his dribble,
  still posting, and has the turnaround or the kick out left.
- face up (`PostMove`): he turns to the rim and plays as any handler would.
- the post shot (a posting holder's `Shoot`, sim/shooting.py): a hook inside HOOK_WITHIN,
  a turnaround beyond, on his post skill (the turnaround half his mid-range); the move
  squares him up, and his height counts through reach on the contest and the blocks.
- the double: `SetDouble` on the post man sends a second defender (sim/trap.py); the trap
  duel applies, and the kick out is an ordinary pass to whoever the double left.

Posting ends with a pass or shot from him (he is no longer the post), with the ball
loose or dead, with a face up or a won drop step, when he is sent beyond POST_RANGE, or
with the possession (possession.fresh). Off the ball it lasts his run to the block at
full speed and POST_HOLD there: a post man the entry has not reached by then (the ball not on its way to him) gives up the block, free
to space, cut or screen again, or to post up anew.
"""

import logging
import random

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import PostMove, PostUp
from rogue_ball.sim.driving import drive_target
from rogue_ball.sim.events import (
    BallStripped,
    BeatenOnBall,
    CommandRejected,
    DropStepped,
    Event,
    FacedUp,
    PickedUp,
    PossessionStarted,
    PostedUp,
    Sealed,
)
from rogue_ball.sim.gait import run_speed
from rogue_ball.sim.onball import REACH, SKILL_K, beaten_ticks, duel_every, duel_odds, trap_pair
from rogue_ball.sim.possession import change_possession, in_frontcourt
from rogue_ball.sim.profile import edge
from rogue_ball.sim.screens import end_screen
from rogue_ball.sim.setup import spot_from_rim
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Player, ball_position

log = logging.getLogger(__name__)

POST_RANGE = 18.0  # feet from the rim: a holder this close can post up; a post man sent farther stops
POST_SPOT = (9.5, 75.0)  # [feet, degrees] the block, a foot outside the lane line
SEAL_AT = 1.5  # feet from his block: he is there, sealing
BASE_SEAL = 0.25  # placeholder: an even matchup's seal odds per duel
SEAL_TICKS = 20  # 1 s pinned behind him
BASE_GAIN = 0.4  # placeholder: an even matchup's odds per duel that the defender gives a step
BACK_PACE = 4.0  # placeholder feet per second toward the rim for a duel's time on a gain (2 ft)
BASE_DROP = 0.3  # placeholder: an even matchup's drop step wins this often
POST_K = SKILL_K  # post against on-ball D, as handle against it on a drive
MAX_ODDS = 0.9
HZ = 20  # sim ticks a second (sim/step.py TICK_HZ)
POST_HOLD = 3.0  # placeholder seconds on the block off the ball, waiting for the entry, before he gives it up
MOVES = ("drop step", "face up")


def _update(state: GameState, player: Player) -> GameState:
    return replace(state, players=tuple(player if p.id == player.id else p
                                        for p in state.players))


def _burst(p: Player) -> float:
    return p.acceleration * p.max_speed


def strength(holder: Player, defender: Player) -> float:
    """(weight ratio)^2: the heavier man moves the lighter one."""
    return (holder.body.weight_lb / defender.body.weight_lb) ** 2


def size(holder: Player, defender: Player) -> float:
    """(height ratio)^2: the taller man holds his seal over the top."""
    return (holder.body.height_in / defender.body.height_in) ** 2


def skill(holder: Player, defender: Player) -> float:
    return edge(holder.profile.post, defender.profile.on_ball_d, POST_K)


def seal_odds(post: Player, defender: Player) -> float:
    return min(MAX_ODDS, BASE_SEAL * strength(post, defender) * size(post, defender)
               * skill(post, defender))


def gain_odds(holder: Player, defender: Player) -> float:
    return min(MAX_ODDS, BASE_GAIN * strength(holder, defender) * skill(holder, defender))


def drop_odds(holder: Player, defender: Player) -> float:
    return min(MAX_ODDS, BASE_DROP * (_burst(holder) / _burst(defender)) ** 2
               * skill(holder, defender))


def post_spot(state: GameState, player: Player) -> Point:
    """The block on the ball's side of the floor (his own side with the ball in the middle)."""
    rim = state.basket
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    ball = ball_position(state)
    right = (ball.y - rim.y) * toward_center
    if abs(right) < 1.0:
        right = (player.position.y - rim.y) * toward_center
    distance, angle = POST_SPOT
    return spot_from_rim(rim, distance, angle if right >= 0.0 else -angle)


def post_defender(state: GameState, holder: Player) -> Player | None:
    """The opponent on his back: nearer the rim than him, within REACH, not frozen; the
    nearest such one. No speed needed, unlike the on-ball duel's (`onball.ball_defender`)."""
    rim = state.basket
    behind = [d for d in state.team(holder.team.opponent)
              if d.position.distance_to(holder.position) <= REACH
              and d.position.distance_to(rim) < holder.position.distance_to(rim)
              and d.held_until <= state.tick]
    return min(behind, key=lambda d: d.position.distance_to(holder.position), default=None)


def can_post(state: GameState, player: Player) -> str | None:
    """Why a holder cannot post up where he is, or None if he can."""
    ball = state.ball
    if ball.picked_up:
        return "he has picked up his dribble"
    if ball.shot_at is not None:
        return "he is gathering a shot"
    if not in_frontcourt(state, player):
        return "not in the frontcourt"
    if player.position.distance_to(state.basket) > POST_RANGE:
        return "too far from the rim to post up"
    if court.behind_backboard(player.position, state.basket):
        return "behind the backboard"
    return None


def _hold_ticks(player: Player, spot: Point) -> int:
    """Ticks an off-ball post-up lasts: his run to `spot` (at his run, sim/gait.py), then
    POST_HOLD."""
    return round((player.position.distance_to(spot) / run_speed(player) + POST_HOLD) * HZ)


def apply_post_up(state: GameState, cmd: PostUp) -> tuple[GameState, Event]:
    player = state.player(cmd.player)
    if player.team is not state.offense:
        return state, CommandRejected(state.tick, repr(cmd), "only the offense posts up")
    ball = state.ball
    if isinstance(ball, BallHeld) and ball.holder == player.id:
        why = can_post(state, player)
        if why is not None:
            return state, CommandRejected(state.tick, repr(cmd), why)
        posted = replace(player, posting=True, target=player.position, route=())
        log.debug("tick %d %s posts up with the ball", state.tick, player.id)
        return _update(state, posted), PostedUp(state.tick, player.id, ball=True)
    if not isinstance(ball, BallHeld | BallInFlight):
        return state, CommandRejected(state.tick, repr(cmd), "the ball is not live")
    if player.screen_for is not None:
        state = end_screen(state, player.id)
        player = state.player(player.id)
    spot = post_spot(state, player)
    posted = replace(player, posting=True, target=spot, route=(), rolling=False,
                     post_until=state.tick + _hold_ticks(player, spot))
    log.debug("tick %d %s posts up at (%.1f, %.1f)", state.tick, player.id, spot.x, spot.y)
    return _update(state, posted), PostedUp(state.tick, player.id, ball=False)


def apply_post_move(state: GameState, cmd: PostMove,
                    rng: random.Random) -> tuple[GameState, list[Event]]:
    ball = state.ball
    if not (isinstance(ball, BallHeld) and ball.holder == cmd.player):
        return state, [CommandRejected(state.tick, repr(cmd), "only the ball-handler makes a post move")]
    holder = state.player(cmd.player)
    if not holder.posting:
        return state, [CommandRejected(state.tick, repr(cmd), "he is not posting up")]
    if cmd.move not in MOVES:
        return state, [CommandRejected(state.tick, repr(cmd), f"unknown post move {cmd.move!r}")]
    if cmd.move == "face up":
        return _update(state, replace(holder, posting=False)), [FacedUp(state.tick, holder.id)]
    if ball.picked_up or ball.shot_at is not None:
        return state, [CommandRejected(state.tick, repr(cmd), "he has picked up his dribble")]
    return drop_step(state, holder, rng)


def drop_step(state: GameState, holder: Player, rng: random.Random) -> tuple[GameState, list[Event]]:
    """The drop step; see the module docstring."""
    to_rim = drive_target(holder.position, state.basket)
    defender = post_defender(state, holder)
    if defender is None:
        free = replace(holder, posting=False, target=to_rim, route=(), contained_until=0)
        return _update(state, free), [DropStepped(state.tick, holder.id, "", won=True)]
    if rng.random() < drop_odds(holder, defender):
        frozen = replace(defender, held_until=state.tick + beaten_ticks(defender))
        spun = replace(holder, posting=False, target=to_rim, route=(), contained_until=0,
                       contain_pace=0.0, dueled_by=defender.id)
        state = _update(_update(state, spun), frozen)
        return state, [DropStepped(state.tick, holder.id, defender.id, won=True),
                       BeatenOnBall(state.tick, holder.id, defender.id)]
    stood = replace(holder, target=holder.position, route=(), velocity=Point(0.0, 0.0))
    state = replace(_update(state, stood), ball=replace(state.ball, picked_up=True))
    return state, [DropStepped(state.tick, holder.id, defender.id, won=False),
                   PickedUp(state.tick, holder.id, defender.id)]


def post_duel(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """The back-down duel against the man on his back, on the duel schedule; see the
    module docstring. Trapped, the trap duel runs instead (sim/onball.py)."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.picked_up or ball.shot_at is not None:
        return state, []
    holder = state.player(ball.holder)
    if not holder.posting or trap_pair(state) is not None:
        return state, []
    defender = post_defender(state, holder)
    if defender is None:
        return state, []
    every = duel_every(state, holder, defender)
    if state.tick % every:
        return state, []
    strip = duel_odds(defender, holder, post=True).strip
    roll = rng.random()
    if roll < strip:
        stripped = BallStripped(state.tick, defender.id, holder.id)
        state = change_possession(state, defender.team, defender.id)
        return state, [stripped, PossessionStarted(state.tick, str(state.offense), state.possession)]
    gained = roll < strip + gain_odds(holder, defender)
    log.debug("tick %d %s %s on %s", state.tick, holder.id,
              "gains a step" if gained else "is held", defender.id)
    held = replace(holder, contained_until=state.tick + every,
                   contain_pace=BACK_PACE if gained else 0.0, dueled_by=defender.id)
    return _update(state, held), []


def seal(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Post men at their blocks try to seal the defender on their backs."""
    events: list[Event] = []
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    for post in state.team(state.offense):
        if not post.posting or post.id == holder or post.position.distance_to(post.target) > SEAL_AT:
            continue
        defender = post_defender(state, post)
        if defender is None or state.tick % duel_every(state, post, defender):
            continue  # nobody on his back (a fronting defender is not), or not a duel tick
        if rng.random() < seal_odds(post, defender):
            state = _update(state, replace(defender, held_until=state.tick + SEAL_TICKS))
            events.append(Sealed(state.tick, post.id, defender.id))
    return state, events


def update_posts(state: GameState) -> GameState:
    """End posting where it no longer applies; see the module docstring."""
    ball = state.ball
    live = isinstance(ball, BallHeld | BallInFlight)
    passer = ball.passer if isinstance(ball, BallInFlight) else None
    has_it = ball.holder if isinstance(ball, BallHeld) else \
        ball.receiver if isinstance(ball, BallInFlight) else None
    rim = state.basket
    players = []
    for p in state.players:
        waited = p.id != has_it and state.tick >= p.post_until
        if p.posting and (not live or p.team is not state.offense or p.id == passer
                          or p.target.distance_to(rim) > POST_RANGE or waited):
            p = replace(p, posting=False)
        players.append(p)
    return replace(state, players=tuple(players))
