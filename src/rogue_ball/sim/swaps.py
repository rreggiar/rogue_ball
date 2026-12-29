"""Swap-backs: defenders trading back to better matchups in the half court.

A scramble (a late get-back, a switch on a screen) leaves defenders on men who suit them
badly: a guard on a big, a big on a guard. Three ways back, none while help is on
(sim/help.py: that scramble settles first):

- The match-up call. In the half court, and in the break once their men are over half
  court with the ball held, the defenders who are back and whose men are out of the action
  (at least AWAY from the ball, or from a pass's receiver while it is in the air, and not
  cutting at the rim: `transition.running_at_rim`; user log onethru3.jsonl, 2026-12-24, a
  call handed a cutter from the man 10 ft behind him to one 24 ft off, for a dunk) call out
  the natural matchup among themselves: the deal of those men that fits them best
  (`matchups.fit`: `mismatch.misfit`, so the big takes the big, and any called matchup
  first, sim/matchups.py). When it beats the current deal by at least
  CROSSED they all take their new men at once, whatever the run (in the break, not to a man
  already past him: that one is the rim's). Stopping the ball and protecting the rim come
  first: the ball's stopper keeps the ball, and the break picks its low man after the call
  (sim/transition.py). The run is paid once, and
  readiness (sim/readiness.py) charges for it if the ball swings their way mid-trade, while
  the mismatch would be paid every touch for the rest of the trip. The call comes at
  CALL_RATE a second for an average group: sooner the more aware they are (they see it)
  and the more disciplined (they talk and follow through instead of ball-watching). The
  ball's defender and the man at the action keep their men; their mismatch waits for a
  screen (a crossed pair switches it, sim/defense.py) or for the ball to move on.
- In the half court only, a crossed pair (sim/mismatch.py) whose men's paths cross (within CROSS_GAP of each other)
  switches on the spot, as on a screen.
- Two defenders who would each reach the other's man sooner, by at least SWAP_MIN of
  matchup cost (sim/transition.py `matchup_cost`: lateness plus mismatch), trade at
  SWAP_RATE a second, faster for an aware pair, unless the trade fits them worse: it
  would undo the call on the run it ordered.
"""

import math
import random
import statistics
from itertools import combinations, permutations

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import Event, MatchedUp, SwappedBack, Switched
from rogue_ball.sim.exposure import exposure, pass_time
from rogue_ball.sim.gait import chase_speed
from rogue_ball.sim.gather import READY_GATHER
from rogue_ball.sim.matchups import called_man, fit, fits_crossed
from rogue_ball.sim.mismatch import CROSSED
from rogue_ball.sim.possession import in_frontcourt
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallHeld,
    BallInFlight,
    BallOut,
    GameState,
    Player,
    Scheme,
)
from rogue_ball.sim.transition import (
    behind_the_play,
    driving_at_rim,
    matchup_cost,
    passed,
    running_at_rim,
)

SWAP_MIN = 0.5  # seconds of matchup cost a trade must save to be worth calling
SWAP_RATE = 0.5  # trades per second for an average pair that has one (about 2 s)
AWARENESS_K = 1.0  # rate: x0.61 for the least aware, x1.65 for the most
CROSS_GAP = 6.0  # feet between a crossed pair's men: their paths cross, and they switch
AWAY = 10.0  # placeholder feet from the ball (or receiver): a man this far is out of the action
CALL_RATE = 0.5  # placeholder match-up calls per second for an average group (about 2 s)
CALLED_RATE = 2.0  # placeholder: a trade onto a standing call, talked through before the trip
DISCIPLINE_K = 1.0  # call rate: x0.61 for the least disciplined, x1.65 for the most


def saving(state: GameState, a: Player, b: Player) -> float:
    """Seconds of matchup cost saved if `a` and `b` trade men."""
    x, y = state.player(a.assignment), state.player(b.assignment)
    return (matchup_cost(state, a, x) + matchup_cost(state, b, y)
            - matchup_cost(state, a, y) - matchup_cost(state, b, x))


def swap_back(state: GameState, rng: random.Random, hz: int) -> tuple[GameState, list[Event]]:
    """Man to man, with no help on: maybe one match-up call or trade."""
    defense = state.offense.opponent
    if state.calls[defense] is not Scheme.MAN or state.helping is not None:
        return state, []
    if state.transition:
        return call_match_up(state, rng, hz) if isinstance(state.ball, BallHeld) else (state, [])
    if not isinstance(state.ball, BallHeld):
        return call_match_up(state, rng, hz)
    holder = state.ball.holder
    matched = [d for d in state.team(defense) if d.assignment not in (None, holder)]
    for a, b in combinations(matched, 2):
        x, y = state.player(a.assignment), state.player(b.assignment)
        if fits_crossed(state, a, x, b, y) and x.position.distance_to(y.position) <= CROSS_GAP:
            return _trade(state, {a.id: b.assignment, b.id: a.assignment}), \
                [Switched(state.tick, a.id, b.id)]
    state, events = call_match_up(state, rng, hz)
    if events:
        return state, events
    for a, b in combinations(matched, 2):
        if saving(state, a, b) < SWAP_MIN or _worse_fit(state, a, b):
            continue
        aware = statistics.mean((a.profile.awareness, b.profile.awareness))
        if rng.random() >= SWAP_RATE * tilt(aware, AWARENESS_K) / hz:
            continue
        return _trade(state, {a.id: b.assignment, b.id: a.assignment}), \
            [SwappedBack(state.tick, a.id, b.id)]
    return state, []


def _worse_fit(state: GameState, a: Player, b: Player) -> bool:
    """Trading men would fit `a` and `b` worse (`matchups.fit`): it would undo a match-up
    call, or take one of them off his called man."""
    x, y = state.player(a.assignment), state.player(b.assignment)
    return fit(state, a, y) + fit(state, b, x) > fit(state, a, x) + fit(state, b, y)


def action(state: GameState) -> tuple[str, Point] | None:
    """The man at the action and where he is: the holder (not while he drives at the rim),
    or a pass's receiver while it is in the air. None on a shot, a loose or a dead ball."""
    if isinstance(state.ball, BallHeld) and not driving_at_rim(state):
        man = state.player(state.ball.holder)
    elif isinstance(state.ball, BallInFlight):
        man = state.player(state.ball.receiver)
    else:
        return None
    return man.id, man.position


def deal_cost(state: GameState, defender: Player, man: Player) -> float:
    """Seconds: `defender`'s fit on `man` (`matchups.fit`: by size, a called matchup first)
    plus his run to him, by how exposed `man` is meanwhile (`exposure.exposure`): a trade far
    from the ball goes however far apart the men, but one beside it leaves them open (user
    log cutfix.jsonl, 2026-12-24: a call sent two defenders 22 and 29 ft beside the ball,
    and a cutter dunked). A new man the ball would reach before him, and before a ready
    shooter's release (`gather.READY_GATHER`), he cannot take yet: however good the fit,
    the trade waits (user log playing02.jsonl, tick 6549: two calls sent defenders 30 and
    36 ft across a live ball, and the skip beat the big to the corner)."""
    gap = defender.position.distance_to(man.position)
    run = gap / chase_speed(defender, gap)  # as he will go there (sim/gait.py)
    live = not isinstance(state.ball, BallDead | BallOut | BallAtLine)  # an inbound waits
    if live and man.id != defender.assignment and run > pass_time(state, man) + READY_GATHER:
        return math.inf
    return fit(state, defender, man) + run * exposure(state, man)


def natural(state: GameState, defenders: list[Player]) -> dict[str, str]:
    """Defender id -> man id: the deal of `defenders`' men that costs them least
    (`deal_cost`). Each pairing is priced once: up to 5! deals reuse the same 25 pairs."""
    men = [state.player(d.assignment) for d in defenders]
    cost = {(d.id, m.id): deal_cost(state, d, m) for d in defenders for m in men}
    best = min(permutations(men), key=lambda deal: sum(
        cost[d.id, m.id] for d, m in zip(defenders, deal, strict=True)))
    return {d.id: m.id for d, m in zip(defenders, best, strict=True)}


def out_of_the_action(state: GameState, man: Player, at: tuple[str, Point] | None,
                      called: set[str]) -> bool:
    """`man` can be traded for in a match-up call. At a dead ball (an inbound, between free
    throws) anyone can: there is no action. Otherwise not the man at the action (`at`), nor one
    cutting at the rim (`transition.running_at_rim`), and AWAY from the action, unless a
    defender is called on him: a standing call is talked through before the trip, so his
    defenders give him up at the first chance short of the ball itself (user log
    matchups.jsonl, 2026-12-24: a call on the other team's handler held 21% of the time
    4-8 s into the trip, as he was always near the ball)."""
    if isinstance(state.ball, BallDead | BallOut | BallAtLine):
        return True
    if at is None:
        return False
    man_id, spot = at
    return man.id != man_id and not running_at_rim(man, state.basket) \
        and (man.id in called or man.position.distance_to(spot) >= AWAY)


def call_match_up(state: GameState, rng: random.Random,
                  hz: int) -> tuple[GameState, list[Event]]:
    """The defenders whose men are out of the action maybe call out and take the natural
    matchup among themselves."""
    at = action(state)
    defense = state.team(state.offense.opponent)
    called = {called_man(state, d) for d in defense} - {None}
    free = [d for d in defense
            if d.assignment is not None
            and out_of_the_action(state, state.player(d.assignment), at, called)
            and not (state.transition and (behind_the_play(state, d) or not in_frontcourt(
                state, state.player(d.assignment))))]
    if len(free) < 2:
        return state, []
    deal = natural(state, free)
    moving = [d for d in free if deal[d.id] != d.assignment]
    if state.transition and any(passed(state, d, state.player(deal[d.id])) for d in moving):
        return state, []
    now = {d.id: state.player(d.assignment) for d in free}
    gain = sum(deal_cost(state, d, now[d.id]) - deal_cost(state, d, state.player(deal[d.id]))
               for d in moving)
    if gain < CROSSED:
        return state, []
    aware = statistics.mean(d.profile.awareness for d in moving)
    disciplined = statistics.mean(d.profile.discipline for d in moving)
    rate = CALLED_RATE if any(deal[d.id] == called_man(state, d) for d in moving) else CALL_RATE
    if rng.random() >= rate * tilt(aware, AWARENESS_K) * tilt(disciplined, DISCIPLINE_K) / hz:
        return state, []
    return _trade(state, {d.id: deal[d.id] for d in moving}), \
        [MatchedUp(state.tick, d.id, deal[d.id]) for d in moving]


def _trade(state: GameState, deal: dict[str, str]) -> GameState:
    return replace(state, players=tuple(
        replace(p, assignment=deal[p.id], man_seen=None) if p.id in deal else p
        for p in state.players))
