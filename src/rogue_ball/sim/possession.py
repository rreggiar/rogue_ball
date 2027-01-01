"""Changing possession on a continuous court.

Nobody is teleported: the ball changes hands where it is, and both teams play on from
where they stand. The new offense heads for its alignment's spots at the other end (the
bring-up); the new defense starts from its natural matchups (slot i on slot i) and is in
transition (sim/transition.py) until the offense settles.
"""

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.commands import SetAlignment
from rogue_ball.sim.events import AlignmentSet, CommandRejected, Event
from rogue_ball.sim.setup import BASKETS, spot_from_rim
from rogue_ball.sim.state import BallHeld, GameState, Player, Team

SETTLED_WITHIN = 30.0  # feet: a handler this close to the rim has brought the ball up


def _slot(p: Player) -> int:
    return int(p.id.split("-")[1])


def fresh(p: Player) -> Player:
    """A player with nothing left over from the last possession (screens, routes, reads)."""
    return replace(p, route=(), screen_for=None, screen_set=False, rolling=False,
                   held_until=0, aloft_until=0, drop_step=None, spin_read=None,
                   closing=None, closeout=None, screened_by=(), man_seen=None, unseen_ticks=0,
                   man_run=Point(0.0, 0.0), fronted_by=(),
                   assignment=None, posting=False, sent=False, inside=None)


def slot_spot(state: GameState, team: Team, slot: int) -> Point:
    """Where slot `slot` stands in `team`'s current alignment."""
    distance, angle = ALIGNMENTS[state.alignment[team]][slot - 1]
    return spot_from_rim(BASKETS[team], distance, angle)


def spot_for(state: GameState, p: Player) -> Point:
    """The spot a player spreads to in his team's alignment (slot i -> spot i)."""
    return slot_spot(state, p.team, _slot(p))


def _free(state: GameState, p: Player) -> bool:
    """Not busy with anything of his own: no ball, screen, roll or cut route."""
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    return p.id != holder and p.screen_for is None and not p.rolling and not p.route


def to_spots(state: GameState, team: Team, sent: bool = False) -> GameState:
    """`team`'s free players head for their alignment spots. `sent`: the run is a job
    till each gets there (sim/spacing.py), so a teammate's re-read does not undo it."""
    return replace(state, players=tuple(
        replace(p, target=spot_for(state, p), sent=sent) if p.team is team and _free(state, p)
        else p for p in state.players))


def apply_alignment_call(state: GameState, cmd: SetAlignment) -> tuple[GameState, Event]:
    """Set a team's alignment. If that team has the ball and no play is running, its free
    players head for their new spots now, a job till each gets there: the corner men leave
    the corners a new set does not have (user log overnight.jsonl, 2026-12-22: horns
    called from five out, the 4 and 5 held the corners and the set never formed).
    Otherwise the alignment waits for them."""
    if cmd.name not in ALIGNMENTS:
        return state, CommandRejected(state.tick, repr(cmd), f"no alignment named {cmd.name!r}")
    state = replace(state, alignment=state.alignment.set(cmd.team, cmd.name))
    if cmd.team is state.offense and state.play is None:
        state = to_spots(state, cmd.team, sent=True)
    return state, AlignmentSet(state.tick, str(cmd.team), cmd.name)


def change_possession(state: GameState, offense: Team, holder: str) -> GameState:
    """`offense` now has the ball, held by `holder` where he stands: his teammates head
    for their spots; he goes where his handler takes him (sim/carrying.py)."""
    basket = BASKETS[offense]
    players = []
    for p in state.players:
        p = fresh(p)
        if p.id == holder:
            p = replace(p, target=p.pull_up)
        elif p.team is offense:
            p = replace(p, target=spot_for(state, p))
        players.append(p)  # the defense starts the break without men: get_back deals them
    return replace(state, players=tuple(players), ball=BallHeld(holder), offense=offense,
                   basket=basket, possession=state.possession + 1, play=None,
                   transition=True, shot_clock_ends=None, shot_clock_next=None)


def in_frontcourt(state: GameState, p: Player) -> bool:
    """On the offense's half of the floor."""
    return (p.position.x < court.HALF_LENGTH) == (state.basket.x < court.HALF_LENGTH)


def settled(state: GameState) -> bool:
    """The ball has been brought up: its handler is within SETTLED_WITHIN of the rim."""
    if not isinstance(state.ball, BallHeld):
        return False
    return state.player(state.ball.holder).position.distance_to(state.basket) <= SETTLED_WITHIN
