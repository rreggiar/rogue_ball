"""A holder who stands on the ball gets pressed: the longer he stands without attacking
anyone, the closer his man plays him and the more often he goes at the ball.

User report (passing.jsonl, 2026-12-28): the computer's guard brought it up and stood dead
still at the top of the key, 26 ft out, for 10-15 s of a last-shot trip three times in one
game, untouched: the on-ball duel (sim/onball.py) only came for a handler on the move, and
his man waited at his pickup point (sim/pickup.py). In a real game a stationary ball
handler gets pressed up on and challenged, again and again.

The count: `GameState.stand`, the holder and the tick from which he has stood (slower than
STILL_SPEED, not gathering a shot, not posting: the post has its own duel; not waiting on
his play or a ball screen coming). It
restarts the moment he moves and on every catch. `stall` turns it into a level, 0 to 1:
nothing for STALL_FROM seconds (a read, a screen on its way), then up in a straight line
to 1 at STALL_FULL.

The count sets how often he is challenged (incidence); who wins is the profiles', as
always (`onball.duel_odds`):

- his man plays him tighter and comes out to him past his pickup point
  (sim/defense.py `man_targets`), as tight as full pressure at a full stall;
- the on-ball duel comes for him standing, on a schedule stretched by 1 / stall
  (sim/onball.py `press_standing`): a reach-in (the strip odds) and, if he has been
  dribbling, a dig that makes him pick it up (the pickup odds), wherever he is;
- a pass thrown out of it is harried: its placement error grows by up to HARRIED times
  (sim/passing.py), and the passer prices that (sim/autopilot.py `kept`).

Sources for the scale, not rules the sim enforces: FIBA's closely guarded count (Official
Basketball Rules 2024, Art. 27: a player holding a live ball with a defender within 1 m
must pass, shoot or dribble within 5 s) and the NCAA men's equivalent for a held ball
(since 2015-16 the count no longer runs on a dribble). The NBA has no closely guarded
count; its five-second rule is for a player backing down below the free-throw line
extended. STALL_FULL takes the 5 s from them. STALL_FROM and HARRIED are placeholders.
"""

from rogue_ball.fastcopy import replace
from rogue_ball.sim.state import BallHeld, GameState, Player

STILL_SPEED = 2.0  # feet per second: slower than this he is not attacking (onball.ON_THE_MOVE)
STALL_FROM = 2.0  # placeholder seconds standing before the defense presses him
STALL_FULL = 5.0  # seconds standing at which he is pressed fully: FIBA's closely guarded count
HARRIED = 1.0  # placeholder: a fully stalled, closely guarded passer's placement error x (1 + this)
HARRIED_WITHIN = 4.0  # feet: a defender this near is on him (onball.REACH)


def _speed(p: Player) -> float:
    return (p.velocity.x ** 2 + p.velocity.y ** 2) ** 0.5


def standing(state: GameState, holder: Player) -> bool:
    """The holder is standing on the ball: not on the move, not shooting, not posting, and
    not waiting on a play run through him or a ball screen on its way (`_set_for`)."""
    ball = state.ball
    return (_speed(holder) < STILL_SPEED and ball.shot_at is None and not holder.posting
            and not _set_for(state, holder))


def _set_for(state: GameState, holder: Player) -> bool:
    """His stand is a play's timing: the play runs through him (he is its first man) or a
    teammate is on his way to screen for him. His man stays where he is: crowding him
    walks into the screen. Every stand in the user's log (passing.jsonl) had neither."""
    running = state.play
    if running is not None and running.cast and running.cast[0] == holder.id:
        return True
    return any(p.screen_for == holder.id for p in state.players if p.team is holder.team)


def count_stall(state: GameState) -> GameState:
    """Start or stop the holder's count (`GameState.stand`); none while nobody holds it,
    and a new holder (a catch, a hand-off, a strip) starts his own."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or not standing(state, state.player(ball.holder)):
        stand = None
    elif state.stand is not None and state.stand[0] == ball.holder:
        return state
    else:
        stand = (ball.holder, state.tick)
    return state if stand == state.stand else replace(state, stand=stand)


def stood(state: GameState) -> int | None:
    """Ticks the holder has stood on the ball, or None if he is not standing."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or state.stand is None or state.stand[0] != ball.holder:
        return None
    return state.tick - state.stand[1]


def stall(state: GameState, tick_hz: int) -> float:
    """0..1: how long the holder has stood, against STALL_FROM and STALL_FULL."""
    ticks = stood(state)
    if ticks is None:
        return 0.0
    return min(1.0, max(0.0, (ticks / tick_hz - STALL_FROM) / (STALL_FULL - STALL_FROM)))


def harried(state: GameState, passer: Player, tick_hz: int) -> float:
    """The factor on `passer`'s placement error: 1 + HARRIED x his stall while a defender
    is on him (HARRIED_WITHIN), else 1."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.holder != passer.id:
        return 1.0
    on = any(d.position.distance_to(passer.position) <= HARRIED_WITHIN
             for d in state.team(passer.team.opponent))
    return 1.0 + HARRIED * stall(state, tick_hz) if on else 1.0
