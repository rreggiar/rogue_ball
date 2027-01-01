"""Debug callouts: in a word or two, what each player is trying to do right now, and the
calls a team's coach has on. Reads the sim state, never changes it; the renderer draws
the words under each player (toggled in the app) and the coach panel.

The words name the sim's own decisions, the first that applies, so what you see is what
the code is doing, not a guess at it:

- defense: caught (held on a screen), beaten (frozen by a lost duel), help / rotate (the
  help episode, sim/help.py), trap / double / tag (the trap, sim/trap.py), tag roll / split
  (the load behind a hedge or blitz, sim/load.py), on ball (the duel's defender, `contain` while square in
  front of the handler, sim/hips.py), zone, back (no assignment: transition), the screen coverage he is playing
  (drop / hedge / show: switch), on roll (his man is rolling), nail (sim/nail.py), low
  man (sim/lowman.py), else guard N.
- offense: drive / ball (picked up, trapped, contained, triple threat: not yet dribbled) for the handler, screen N / set, roll, else space.
"""

from rogue_ball.sim.defense import screen_coverage_target
from rogue_ball.sim.hips import in_stance
from rogue_ball.sim.lowman import low_men
from rogue_ball.sim.matchups import matchups_text
from rogue_ball.sim.nail import nail_defender
from rogue_ball.sim.onball import ball_defender, trap_pair
from rogue_ball.sim.state import BallHeld, Coverage, GameState, Player, Scheme, Team
from rogue_ball.sim.transition import driving_at_rim

COVERAGE_WORD = {Coverage.DROP: "drop", Coverage.HEDGE: "hedge", Coverage.SWITCH: "show",
                 Coverage.ICE: "ice"}


def slot(player_id: str) -> str:
    return player_id.split("-")[1]


def intent(state: GameState, player: Player) -> str:
    """What `player` is trying to do, in a word or two."""
    if player.team is state.offense:
        return _offense(state, player)
    return _defense(state, player)


def _offense(state: GameState, p: Player) -> str:
    if isinstance(state.ball, BallHeld) and state.ball.holder == p.id:
        if state.ball.picked_up:
            return "picked up"
        if trap_pair(state) is not None:
            return "trapped"
        guard = ball_defender(state)
        if guard is not None and in_stance(state, guard) is not None:
            return "contained"
        if not state.ball.dribbled:
            return "triple threat"
        return "drive" if driving_at_rim(state) else "ball"
    if p.rolling:
        return "roll"
    if p.screen_for is not None:
        return "set" if p.screen_set else f"screen {slot(p.screen_for)}"
    return "space"


def _defense(state: GameState, d: Player) -> str:
    if d.held_until > state.tick:
        return "caught" if d.screened_by else "beaten"
    h = state.helping
    if h is not None and d.id == h.helper:
        return "help"
    if h is not None and d.id == h.rotator:
        left = state.player(h.helper).assignment
        return f"rotate {slot(left)}" if left else "rotate"
    if h is not None and d.id == h.backfill:
        return "backfill"
    if h is not None and d.id == h.low:
        return "rim"
    t = state.trapping
    if t is not None and d.id == t.trapper:
        return "double" if t.double else "trap"
    if t is not None and d.id == t.rotator:
        left = state.player(t.trapper).assignment
        return f"tag {slot(left)}" if left else "tag"
    loading = state.loading
    if loading is not None and d.id == loading.low:
        return "tag roll"
    if loading is not None and d.id == loading.splitter:
        return "split"
    on_ball = ball_defender(state)
    if on_ball is not None and on_ball.id == d.id:
        return "contain" if in_stance(state, d) is not None else "on ball"
    if state.calls[d.team] is Scheme.ZONE_2_3:
        return "zone"
    if d.assignment is None:
        return "back"
    man = state.player(d.assignment)
    if man.rolling:
        return "on roll"
    if screen_coverage_target(state, man) is not None:
        return COVERAGE_WORD[state.calls.coverage(d.team)]
    nailed = nail_defender(state)
    if nailed is not None and nailed.id == d.id:
        return "nail"
    if any(low.id == d.id for low in low_men(state)):
        return "low man"
    return f"guard {slot(man.id)}"


def _double(slot: int | None) -> str:
    return "-" if slot is None else str(slot)


def coach_lines(state: GameState, team: Team) -> list[str]:
    """The calls `team`'s coach has on, one per line, for the coach panel."""
    calls = state.calls
    running = state.play.play.name if state.play is not None and state.offense is team else "-"
    return [f"{team.value.upper()} coach",
            f"defense  {calls[team]}  {calls.coverage(team)}",
            f"pressure {calls.pressure(team)}",
            f"help     {calls.help(team)}",
            f"double   {_double(calls.double(team))}",
            f"deny     {_double(calls.deny(team))}",
            f"matchups {matchups_text(state.matchups[team])}",
            f"break    {calls.break_defense(team)}",
            f"offense  {state.alignment[team]}  {state.pace[team]}",
            f"glass    {state.glass[team]}",
            "handlers {}, {}".format(*state.handlers[team]),
            f"play     {running}"]
