"""Chasing a man off an off-ball screen: the defender's technique.

Once a teammate of his man has set an off-ball screen for him (a screen at a spot:
sim/offscreens.py), a man defender plays it one way, picked once per screen from his
reading of the shooter (`pick`) and held until the screen is gone (until it is set,
he plays his man as anywhere). Then he trails his man until he settles or has the ball (`still_running`),
watching him all the while (sim/facing.py):

    trail  chases his man: on his heels to the screen, then over the top of it on his
           high hip (TRAIL_HIGH), running at where he is going (LEAD seconds ahead,
           farther the better his on_ball_d); goal-side of him if he cuts at the rim.
           The honest way: he is caught on the screen, and a curl leaves him behind.
    under  he leaves his man to wait goal-side of the curl, beneath the screen, then
           chases him once he is past it. Takes away the curl and the back-cut; a
           fade or a straight run to the arc leaves him a screen away: the counter
           for a man who cannot shoot.
    lock   top-lock: he sits on the high side (LOCK_GAP above his man, or above the
           screen until his man is past it), so he cannot come off it straight; he
           gives up the curl and the back-cut: the counter for a shooter who cannot
           finish.

`pick` weighs what each gives up against the shooter (his three, moving, finishing),
sharper the more aware and disciplined the defender.

A ball screen he reads the same way, between two of them (BALL_TECHNIQUES), under a drop
or a hedge (switch, blitz and ice already say how he plays it):

    trail  over the top: he fights through it (sim/screens.py holds him on it) and
           chases the ball on its hip.
    under  he steps beneath the screener (UNDER_DEPTH feet goal side of him), so the
           screen never meets him, and he is in front of the ball once it comes off; he
           gives up the pull-up behind the screen: the counter for a man who cannot shoot,
           and only for him (a jumper below AVERAGE; a shooter is always gone over).

Where the technique leaves him, and whether the screen catches him (sim/screens.py), is
geometry; the cutter's read (sim/offscreens.py) is what punishes it.
"""

import logging
import math
import random

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.defense import GUARD_DISTANCE, goal_side, switches
from rogue_ball.sim.offscreens import read_spot
from rogue_ball.sim.profile import AVERAGE, tilt
from rogue_ball.sim.screens import set_ball_screen
from rogue_ball.sim.state import BallHeld, Coverage, GameState, Player
from rogue_ball.sim.vision import plays_man

log = logging.getLogger(__name__)

TECHNIQUES = ("trail", "under", "lock")
BALL_TECHNIQUES = ("trail", "under")  # a ball screen: over the top or under it
UNDER_COVERAGES = (Coverage.DROP, Coverage.HEDGE)  # the calls that leave him the read
UNDER_DEPTH = 3.0  # feet goal side of the screener a guard going under it steps. Placeholder
PICK_TEMP = 0.1  # softmax temperature over what each technique gives up, for an average
PICK_K = 3.0  # read of the game (awareness and discipline): x2.5 hotter at 0.2, x0.4 at 0.8
TRAIL_EDGE = 0.3  # what trailing gives up, less this x (on_ball_d - 0.5): legs to stay attached
LOCK_GAP = 2.5  # feet off his man on the high side, top-locking
TRAIL_HIGH = 2.0  # feet a trailer rides on his man's high side, over the top of the screen
LEAD = 0.4  # seconds: a trailer runs at where his man will be this far ahead, for an
TRAIL_K = 1.0  # average on-ball defender; farther ahead (on his hip) the better his on_ball_d
CUTTING_COS = 0.7  # his run within 45 degrees of the rim: a basket cut
SETTLED = 3.0  # feet per second: a man running slower than this has finished his cut


def gives_up(defender: Player, man: Player) -> dict[str, float]:
    """What each technique concedes to `man`, as his threat at the read it leaves open, on
    the 0..1 rating scale: under, the jumper off the screen (fade or straight: his three and
    shooting on the move); lock, the curl and the back-cut (his finishing and moving); trail,
    a little of both, the less the better his own legs (on_ball_d)."""
    jumper = (man.profile.three + man.profile.moving) / 2
    downhill = (man.profile.finishing + man.profile.moving) / 2
    trail = (jumper + downhill) / 2 - TRAIL_EDGE * (defender.profile.on_ball_d - 0.5)
    return {"trail": trail, "under": jumper, "lock": downhill}


def pick(defender: Player, man: Player, rng: random.Random,
         techniques: tuple[str, ...] = TECHNIQUES) -> str:
    """His technique for this screen, of `techniques`, reading the shooter: by softmax
    over what each gives up (`gives_up`), sharper the better he reads the game (awareness
    and discipline). A poor reader gambles near at random; a good one goes under a man who
    cannot shoot and top-locks one who cannot finish."""
    read = (defender.profile.awareness + defender.profile.discipline) / 2
    temp = PICK_TEMP / tilt(read, PICK_K)
    cost = gives_up(defender, man)
    low = min(cost[t] for t in techniques)
    weights = [math.exp(-(cost[t] - low) / temp) for t in techniques]
    draw = rng.random() * sum(weights)
    for technique, w in zip(techniques, weights, strict=True):
        draw -= w
        if draw < 0:
            return technique
    return techniques[-1]


def ball_screen_read(state: GameState, defender: Player, man: Player) -> Player | None:
    """The set ball screen `defender` reads over or under: his man has the ball off it
    (`set_ball_screen`), in the half court, under a drop or a hedge it does not switch."""
    if state.transition or state.calls.coverage(defender.team) not in UNDER_COVERAGES:
        return None
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.holder != man.id:
        return None
    screener = set_ball_screen(state, man)
    return None if screener is None or switches(state, screener) else screener


def under_spot(state: GameState, screener: Player) -> Point:
    """Beneath the screener: UNDER_DEPTH feet goal side of him."""
    return goal_side(screener.position, state.basket, UNDER_DEPTH)


def _screener(state: GameState, man: Player) -> Player | None:
    """The nearest teammate of `man` set at a spot to screen for him."""
    screeners = [p for p in state.team(man.team)
                 if p.screen_for == man.id and p.screen_at is not None and p.screen_set]
    return min(screeners, key=lambda s: s.position.distance_to(man.position), default=None)


def chase_target(state: GameState, defender: Player, man_at: Point, screener: Player) -> Point:
    """Where his technique takes him, with his man at `man_at`: attached to him, trailing
    or locking, he has him in view (he is playing him, not the ball). `u`, the way the
    screen sends his man (screen spot to its straight read), says which side is which:
    a locker sits above both his man and the screen (ahead of him on it)."""
    at = screener.screen_at or screener.position
    spot = read_spot(state, screener, "straight")
    d = at.distance_to(spot) or 1.0
    ux, uy = (spot.x - at.x) / d, (spot.y - at.y) / d
    along = (man_at.x - at.x) * ux + (man_at.y - at.y) * uy
    if defender.chase == "under":  # beneath the screen, at the curl, until his man is past it
        curl = read_spot(state, screener, "curl")
        return goal_side(curl, state.basket, GUARD_DISTANCE) if along < 0 else _pursue(
            defender, state.player(defender.assignment), man_at, state.basket)
    if defender.chase == "lock":
        ahead = man_at if along >= 0 else at  # the farther up the run: his man or the screen
        return Point(ahead.x + ux * LOCK_GAP, ahead.y + uy * LOCK_GAP)
    on = _pursue(defender, state.player(defender.assignment), man_at, state.basket)
    if along < 0:  # on his heels up to the screen
        return on
    return Point(on.x + ux * TRAIL_HIGH, on.y + uy * TRAIL_HIGH)  # over the top, on his hip


def _pursue(defender: Player, man: Player, man_at: Point | None, rim: Point) -> Point:
    """Where his man is going: LEAD seconds ahead, farther the better his on_ball_d; goal
    side of it if he is cutting at the rim (he does not trail a basket cut)."""
    at = man.position if man_at is None else man_at
    lead = LEAD * tilt(defender.profile.on_ball_d, TRAIL_K)
    ahead = Point(at.x + man.velocity.x * lead, at.y + man.velocity.y * lead)
    speed = math.hypot(man.velocity.x, man.velocity.y)
    to_rim = at.distance_to(rim) or 1.0
    toward = (man.velocity.x * (rim.x - at.x) + man.velocity.y * (rim.y - at.y)) / to_rim
    if speed > SETTLED and toward > CUTTING_COS * speed:
        return goal_side(ahead, rim, GUARD_DISTANCE)
    return ahead


def still_running(state: GameState, man: Player | None) -> bool:
    """His man is still running his cut off the screen: off the ball and not yet settled."""
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    return (man is not None and man.id != holder
            and math.hypot(man.velocity.x, man.velocity.y) > SETTLED)


def chase_screens(state: GameState, rng: random.Random) -> GameState:
    """Defenders whose man has an off-ball screen set for him pick their technique (once
    per screen) and play it; once it is gone, they trail him until he settles; the rest
    forget theirs."""
    players = []
    for d in state.players:
        man = state.player(d.assignment) if plays_man(state, d) else None
        ball_screener = ball_screen_read(state, d, man) if man is not None else None
        if ball_screener is not None:
            players.append(_play_ball_screen(state, d, man, ball_screener, rng))
            continue
        screener = _screener(state, man) if man is not None else None
        if screener is None:
            if d.chase is not None and still_running(state, man):
                d = replace(d, chase="trail", target=_pursue(d, man, None, state.basket))  # on him to the end
            elif d.chase is not None:
                d = replace(d, chase=None)
            players.append(d)
            continue
        if d.chase is None:
            d = replace(d, chase=pick(d, man, rng))
            log.debug("tick %d %s plays %s's screen for %s: %s", state.tick, d.id,
                      screener.id, man.id, d.chase)
        if d.held_until <= state.tick:
            d = replace(d, target=chase_target(state, d, man.position, screener))
        players.append(d)
    return replace(state, players=tuple(players))



def _play_ball_screen(state: GameState, d: Player, man: Player, screener: Player,
                      rng: random.Random) -> Player:
    """Over or under his man's ball screen, picked once per screen: over a man whose
    jumper is average or better, else read (`pick`); under, he heads beneath the screener
    (over, the coverage already has him on the ball, and he goes round the screener's body
    on the way: screens.round_screen)."""
    if d.chase is None and gives_up(d, man)["under"] >= AVERAGE:
        d = replace(d, chase="trail")  # nobody goes under a man who can shoot
    elif d.chase is None:
        d = replace(d, chase=pick(d, man, rng, BALL_TECHNIQUES))
        log.debug("tick %d %s plays %s's ball screen for %s: %s", state.tick, d.id,
                  screener.id, man.id, d.chase)
    if d.chase == "under" and d.held_until <= state.tick:
        d = replace(d, target=under_spot(state, screener))
    return d

