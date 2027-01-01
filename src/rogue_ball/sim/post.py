"""Post-ups: the seal, the entry, the back-down, the post moves, and the double.

A player posts up with `PostUp`. Off the ball he runs to the block on the ball's side
(POST_SPOT, just outside the lane, so his three-second count does not run) and seals
there; with the ball (dribble alive, in the frontcourt, within POST_RANGE of the rim) he
turns his back to the basket where he stands (sim/facing.py). The entry is an ordinary
pass: a defender fronting or three-quartering him (a deny: `SetDeny` slides him into the
passing lane, sim/defense.py) is in its lane and reads it like any other.

What happens on the block is the bodies' (user, 2026-12-31: actions work from the
geometry, augmented by ability), not dice:

- the defender plays a post man body on: chest on his back, goal side (sim/defense.py), or
  in front of him if his team denies him (`SetDeny`: fronting, three-quartering).
- seal: a post man at his block puts his body on his man's line to the ball (`seal_spot`,
  no farther than SEAL_ROOM off the block). Touching him there, he is sealed (screens.py
  `blocks`; `Sealed` is reported on the duel schedule while it holds): to get to the ball, to
  front or to help, the defender has to go round him (sim/movement.py: bodies are stepped
  round, not run through), and a pass to the post man's ball side is clear of him. A
  defender in front of him (a deny) is not on his back: there is nothing to seal.
- back-down (a posting holder's `Drive`): he backs into the man on his back, and the man
  braces. Each pushes with his braced body (contact.py `braced_mass`: weight by strength):
  the post man's drive is LEVERAGE times his, tilted by his post skill (LEAN_K: the low,
  set base of the man who chooses when to lean), against the defender's brace, tilted by
  his on-ball D (BRACE_K: his footwork). Legs push less the faster they move (`back_down_pace`):
  the pair gives ground toward the rim at the speed where the post man's drive falls to
  the defender's brace, out of his backward run (BACKPEDAL of his pace), so a heavier,
  stronger man walks a lighter one under the rim and two even bigs inch. A man not
  touching him is not braced against him: he backs into the room until he is. Ball
  security is the on-ball duel's strip (hands against handle), on the duel schedule
  (DUEL_TICKS, scaled by the defender's motor, `onball.duel_every`); the dig from behind
  can meet his back instead (`onball.swipe_foul`, a reach-in). He keeps his
  dribble: a man backing down is not stood up the way a face-up drive is (no pickup,
  `onball.deep_pickup` is for drives), but he is in the lane, where the three-second count
  runs (sim/three_seconds.py).
- drop step (`PostMove`): he spins off his man's hip, on the side the man does not cover
  (`spin_side`), beside the hip while the man is on his way to the rim, then straight on
  to it once he is not; no longer posting, he is a driver. The defender plays square, on
  his back, through the back-down and commits on a read (user, 2026-12-31: `read_spin`):
  after his read lag (sim/vision.py READ_LAG, shorter by on-ball D and awareness), to the
  right side, truer the better both are (`misread`), or before it on a gambler's guess
  (`gamble`, low discipline). Read right, he plays the man body on round the spin; read
  late or wrong, the way to the rim opens. The post man's post skill turns his hips and
  cuts his run on the spin (`Player.drop_step`, SPIN_K, sim/hips.py and sim/dribble.py).
  `DropStepped` reports a spin that left his man off his way to the rim and behind him,
  or beat him on the drive's beat (onball.py `hip_beat`), as won; one that has not in
  DROP_TICKS as lost: then he is a contained driver, and the duel's pickup can stand him up.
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
import math
import random

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.carom import knocked_loose
from rogue_ball.sim.commands import PostMove, PostUp
from rogue_ball.sim.contact import braced_mass
from rogue_ball.sim.driving import drive_target
from rogue_ball.sim.events import CommandRejected, DropStepped, Event, FacedUp, PostedUp, Sealed
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.gait import run_speed
from rogue_ball.sim.hips import BACKPEDAL, HIP_TURN, SPIN_K, hip_past, stance_gait
from rogue_ball.sim.onball import REACH, duel_every, duel_odds, reach_in, swipe_foul, trap_pair
from rogue_ball.sim.possession import in_frontcourt
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.screens import blocks, end_screen
from rogue_ball.sim.setup import spot_from_rim
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Player, ball_position
from rogue_ball.sim.vision import READ_K, READ_LAG

log = logging.getLogger(__name__)

POST_RANGE = 18.0  # feet from the rim: a holder this close can post up; a post man sent farther stops
POST_SPOT = (9.5, 75.0)  # [feet, degrees] the block, a foot outside the lane line
SEAL_AT = 1.5  # feet from his block: he is there, sealing
SEAL_ROOM = 1.5  # placeholder feet off his block he goes to put his body on his man's line to the ball
LEVERAGE = 1.25  # placeholder: a post man backing in drives with this many times his braced weight
#   (he leans when he chooses; the defender answers): two even bigs give ground at 0.2 of his run back
LEAN_K = 0.5  # placeholder: post skill's tilt on his drive (x0.82 at 0.1, x1.22 at 0.9)
BRACE_K = 0.5  # placeholder: on-ball D's tilt on the defender's brace (his footwork)
CONTACT = 0.1  # feet: bodies this close are leaning on each other (contact.py leaves met bodies touching)
SPIN_MISREAD = 0.25  # placeholder: share of an average post defender's reads of a drop step that go to the wrong side
MISREAD_K = 1.0  # on-ball D and awareness, each: a better defender reads it truer (x0.74 at 0.8)
GAMBLE = 0.1  # placeholder: share of drop steps an average-discipline post defender guesses a side on as it starts
GAMBLE_K = 2.0  # discipline: a gambler guesses more (x1.8 at 0.2, x0.55 at 0.8)
DROP_TICKS = 20  # placeholder: a drop step not past his man's hip in 1 s has been stood up
HZ = 20  # sim ticks a second (sim/step.py TICK_HZ)
POST_HOLD = 3.0  # placeholder seconds on the block off the ball, waiting for the entry, before he gives it up
MOVES = ("drop step", "face up")


def _update(state: GameState, player: Player) -> GameState:
    return replace(state, players=tuple(player if p.id == player.id else p
                                        for p in state.players))


def _touching(a: Player, b: Player) -> bool:
    return a.position.distance_to(b.position) <= a.body.radius + b.body.radius + CONTACT


def _unit(a: Point, b: Point) -> Point:
    d = a.distance_to(b)
    if d == 0.0:
        return Point(1.0, 0.0)
    return Point((b.x - a.x) / d, (b.y - a.y) / d)


def back_down_give(holder: Player, defender: Player) -> float:
    """The share of his run back (BACKPEDAL of his pace) `holder`, backing in, keeps
    against `defender` braced on his back: 1 less the defender's brace over his drive
    (see the module docstring), nothing when the brace holds. Two even bigs: 0.2. The
    back-down's odds for pricing who stops him (sim/autopilot.py `stop_odds`)."""
    drive = LEVERAGE * braced_mass(holder) * tilt(holder.profile.post, LEAN_K)
    brace = braced_mass(defender) * tilt(defender.profile.on_ball_d, BRACE_K)
    return max(0.0, 1.0 - brace / drive)


def back_down_pace(holder: Player, defender: Player) -> float:
    """Feet a second `holder`, backing in, moves `defender` braced on his back: see the
    module docstring. Legs push less the faster they go: his drive falls from full at a
    standstill to nothing at his run back (BACKPEDAL of his pace), and the pair gives
    ground where it meets the defender's brace (`back_down_give`)."""
    return BACKPEDAL * holder.max_speed * back_down_give(holder, defender)


def backing_into(state: GameState) -> tuple[Player, Player] | None:
    """(holder, defender): a posting holder on a live dribble, running back at the rim
    (his target nearer it than he is), with his post defender touching him."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.picked_up or ball.shot_at is not None:
        return None
    holder = state.player(ball.holder)
    rim = state.basket
    if not holder.posting or holder.target.distance_to(rim) >= holder.position.distance_to(rim):
        return None
    defender = post_defender(state, holder)
    if defender is None or not _touching(holder, defender):
        return None
    return holder, defender


def back_down(state: GameState, dt: float) -> GameState:
    """The back-down's push (after everyone steps, before the bodies separate): the
    defender on his back gives ground along the line between them at `back_down_pace`;
    the post man, who closes on a body no faster than it gives (sim/movement.py
    `_into_bodies`), follows him in."""
    pair = backing_into(state)
    if pair is None:
        return state
    holder, defender = pair
    pace = back_down_pace(holder, defender)
    n = _unit(holder.position, defender.position)
    give = pace - (defender.velocity.x * n.x + defender.velocity.y * n.y)
    if give <= 0.0:
        return state
    pushed = replace(defender,
                     velocity=Point(defender.velocity.x + n.x * give, defender.velocity.y + n.y * give),
                     position=Point(defender.position.x + n.x * give * dt,
                                    defender.position.y + n.y * give * dt))
    return _update(state, pushed)


def read_lag(defender: Player) -> float:
    """Seconds `defender` takes to read a drop step off him: the read lag of sim/vision.py
    (READ_LAG), shortened by his on-ball D and his awareness (READ_K each)."""
    p = defender.profile
    return READ_LAG / (tilt(p.on_ball_d, READ_K) * tilt(p.awareness, READ_K))


def misread(defender: Player) -> float:
    """The chance his read of a drop step goes to the wrong side: SPIN_MISREAD, shrunk by
    his on-ball D and his awareness (MISREAD_K each); never worse than a guess."""
    p = defender.profile
    return min(0.5, SPIN_MISREAD / (tilt(p.on_ball_d, MISREAD_K) * tilt(p.awareness, MISREAD_K)))


def gamble(defender: Player) -> float:
    """The chance he guesses a side as a drop step starts, before his read: GAMBLE, more
    for a gambler (low discipline, GAMBLE_K)."""
    return min(1.0, GAMBLE * tilt(defender.profile.discipline, -GAMBLE_K))


def _time_to(distance: float, accel: float, top: float) -> float:
    """Seconds to cover `distance` from a standstill, speeding up at `accel` to `top`."""
    if distance <= top * top / (2.0 * accel):
        return math.sqrt(2.0 * distance / accel)
    return top / (2.0 * accel) + distance / top


def drop_beat(state: GameState, holder: Player, defender: Player) -> float:
    """The autopilot's price of a drop step on `defender` (sim/autopilot.py): the share
    that gets past his hip, from the race `read_spin` runs. A gambler's guess (`gamble`)
    is wrong half the time; a read is wrong at `misread`, and a right one is late if his
    read lag and his slide across half a body's width (the ground the spin gains on him
    before its hip clears his; square, he slides without a turn) take longer than the
    spin: his run to the man's hip (`hip_spot`) or his hip turn (SPIN_K) to it, whichever
    is longer (he runs as he turns). Scenes: docs/working_plan.md, "Post from bodies"."""
    side = spin_side(state, holder, defender)
    hip = hip_spot(state, holder, defender, side)
    turn = abs(wrap_angle(holder.position.angle_to(hip) - holder.squared))
    spin = max(turn / (HIP_TURN * holder.turn_rate * tilt(holder.profile.post, SPIN_K)),
               _time_to(holder.position.distance_to(hip), holder.acceleration, holder.max_speed))
    clear = holder.body.radius + defender.body.radius + CONTACT
    slide = stance_gait(defender)[0] * defender.max_speed
    late = 1.0 if read_lag(defender) + _time_to(clear / 2.0, defender.acceleration, slide) > spin else 0.0
    wrong = misread(defender)
    guess = gamble(defender)
    return guess * 0.5 + (1.0 - guess) * (wrong + (1.0 - wrong) * late)


def cut_off(state: GameState, holder: Player, defender: Player, side: float) -> Point:
    """Where `defender` goes to meet a drop step he reads (or guesses) to `side`: a slide
    across his line to the rim, a body's width (`hip_spot`'s clear) that way, at the
    depth he is. On the spin's real side he plays him body on instead (sim/defense.py),
    going round with him."""
    a = _unit(defender.position, state.basket)
    clear = holder.body.radius + defender.body.radius + CONTACT
    return Point(defender.position.x - a.y * side * clear, defender.position.y + a.x * side * clear)


def read_spin(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """The post defender's read of a drop step on him (user, 2026-12-31: square, commit
    on a read). Through the back-down he is square on the man's back; as the spin starts a
    gambler may guess a side at once (`gamble`, a coin flip), else he reads it after his
    `read_lag`, to the wrong side at `misread`. Then he commits (`Player.spin_read`): the
    right side, he plays the man body on round the spin; the wrong one, he slides to its
    `cut_off` and the spin goes round the side he left (sim/onball.py `hip_beat`)."""
    holder = next((p for p in state.team(state.offense) if p.drop_step is not None), None)
    if holder is None:
        return state, []
    man, at, side = holder.drop_step
    defender = state.player(man)
    if defender.spin_read is not None:
        return state, []
    if state.tick == at and rng.random() < gamble(defender):
        read = 1.0 if rng.random() < 0.5 else -1.0
    elif state.tick - at >= round(read_lag(defender) * HZ):
        read = -side if rng.random() < misread(defender) else side
    else:
        return state, []
    target = defender.target if read == side else cut_off(state, holder, defender, read)
    log.debug("tick %d %s reads %s's drop step to the %s side", state.tick, defender.id,
              holder.id, "right" if read == side else "wrong")
    return _update(state, replace(defender, spin_read=read, target=target)), []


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
    """The opponent on his back: nearer the rim than him, within REACH, not still reacting; the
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


def apply_post_move(state: GameState, cmd: PostMove) -> tuple[GameState, list[Event]]:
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
    return drop_step(state, holder)


def spin_side(state: GameState, holder: Player, defender: Player) -> float:
    """+1 or -1: the side of his line to the rim he spins to, the one `defender` does not
    cover (the far side of it from him); square on it, baseline."""
    rim = state.basket
    to_rim = _unit(holder.position, rim)
    off = (to_rim.x * (defender.position.y - holder.position.y)
           - to_rim.y * (defender.position.x - holder.position.x))  # + : he is to the left
    if abs(off) > CONTACT:
        return -math.copysign(1.0, off)
    baseline = -1.0 if rim.x < court.HALF_LENGTH else 1.0
    return 1.0 if -to_rim.y * baseline < 0.0 else -1.0


def drop_step(state: GameState, holder: Player) -> tuple[GameState, list[Event]]:
    """The drop step; see the module docstring: off his man's hip on the side he does not
    cover, then to the rim. The beat is the drive's (onball.py `hip_beat`); `spun` reports it."""
    rim = state.basket
    defender = post_defender(state, holder)
    if defender is None:
        free = replace(holder, posting=False, target=drive_target(holder.position, rim), route=())
        return _update(state, free), [DropStepped(state.tick, holder.id, "", won=True)]
    side = spin_side(state, holder, defender)
    hip = hip_spot(state, holder, defender, side)
    spun = replace(holder, posting=False, target=hip, route=(drive_target(hip, rim),),
                   drop_step=(defender.id, state.tick, side))
    log.debug("tick %d %s drop-steps off %s's hip", state.tick, holder.id, defender.id)
    return _update(state, spun), []


def hip_spot(state: GameState, holder: Player, defender: Player, side: float) -> Point:
    """Where a drop step goes round `defender`: touching him beside his hip on `side` of
    his line to the rim, half a body on toward it. Taken from where he is each tick
    (`spun`), so a man sliding with the spin is followed round, not run away from."""
    a = _unit(defender.position, state.basket)
    clear = holder.body.radius + defender.body.radius + CONTACT
    return Point(defender.position.x - a.y * side * clear + a.x * clear / 2,
                 defender.position.y + a.x * side * clear + a.y * clear / 2)


def spun(state: GameState) -> tuple[GameState, list[Event]]:
    """A drop step's end: past his man's hip (`hip_beat` has beaten him: won), or not past
    it in DROP_TICKS, picked up or rid of the ball (lost)."""
    events: list[Event] = []
    holder = next((p for p in state.team(state.offense) if p.drop_step is not None), None)
    if holder is None:
        return state, events
    man, at, side = holder.drop_step
    ball = state.ball
    has_it = isinstance(ball, BallHeld) and ball.holder == holder.id and not ball.picked_up
    defender = state.player(man)
    rim = state.basket
    gone = not blocks(defender, holder, rim) and \
        holder.position.distance_to(rim) < defender.position.distance_to(rim)  # he left the way open
    won = has_it and (gone or defender.held_until > state.tick and hip_past(defender, holder))
    if won or not has_it or state.tick - at >= DROP_TICKS:
        events.append(DropStepped(state.tick, holder.id, man, won=won))
        state = _update(state, replace(defender, spin_read=None))
        return _update(state, replace(holder, drop_step=None)), events
    if holder.route and not hip_past(defender, holder):
        if blocks(defender, holder, holder.route[-1]):  # still in his way: going round him
            state = _update(state, replace(holder, target=hip_spot(state, holder, defender, side)))
        else:  # the way to the rim is open: he takes it
            state = _update(state, replace(holder, target=holder.route[-1], route=()))
    return state, events


def post_duel(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Ball security on the block: the on-ball strip by the man on his back, on the duel
    schedule; see the module docstring. Trapped, the trap duel runs instead (sim/onball.py)."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.picked_up or ball.shot_at is not None:
        return state, []
    holder = state.player(ball.holder)
    if not holder.posting or trap_pair(state) is not None:
        return state, []
    defender = post_defender(state, holder)
    if defender is None or state.tick % duel_every(state, holder, defender):
        return state, []
    state = _update(state, replace(holder, dueled_by=defender.id))
    strip = duel_odds(defender, holder).strip
    roll = rng.random()
    if roll < strip:
        return knocked_loose(state, holder.id, defender.id, rng)
    if roll >= 1.0 - swipe_foul(defender, holder, False):  # the dig meets his back or arm
        return reach_in(state, rng, defender)
    return state, []


def seal_spot(state: GameState, post: Player, defender: Player, block: Point) -> Point:
    """Where `post` puts his body to seal `defender`: touching him on his line to the
    ball, no farther than SEAL_ROOM off the block."""
    toward = _unit(defender.position, ball_position(state))
    reach = post.body.radius + defender.body.radius
    spot = Point(defender.position.x + toward.x * reach, defender.position.y + toward.y * reach)
    off = block.distance_to(spot)
    if off <= SEAL_ROOM:
        return spot
    return Point(block.x + (spot.x - block.x) * SEAL_ROOM / off,
                 block.y + (spot.y - block.y) * SEAL_ROOM / off)


def seal(state: GameState) -> tuple[GameState, list[Event]]:
    """Post men at their blocks off the ball step onto the line from the man on their back
    to the ball (`seal_spot`); touching him there, on a duel tick, he is `Sealed`."""
    events: list[Event] = []
    ball = state.ball
    holder = ball.holder if isinstance(ball, BallHeld) else None
    to = ball_position(state)
    for post in state.team(state.offense):
        if not post.posting or post.id == holder:
            continue
        block = post_spot(state, post)
        if post.position.distance_to(block) > SEAL_AT + SEAL_ROOM:
            continue  # still on his way
        defender = post_defender(state, post)
        if defender is None:  # nobody on his back (a fronting defender is not): hold the block
            state = _update(state, replace(post, target=block))
            continue
        state = _update(state, replace(post, target=seal_spot(state, post, defender, block)))
        if (_touching(post, defender) and blocks(post, defender, to)
                and not state.tick % duel_every(state, post, defender)):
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
