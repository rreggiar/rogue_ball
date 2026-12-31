"""Interactive window: input -> commands -> fixed-step sim -> interpolated render."""

import argparse
import json
import logging
import random
import subprocess
from collections import deque
from pathlib import Path

import pygame

from rogue_ball import alignment_search, command_menu, quit_confirm
from rogue_ball.alignment_search import AlignmentSearch
from rogue_ball.box_score import BoxScore, box_table
from rogue_ball.clock import FixedStepClock, MenuPause, pause_on_timeout
from rogue_ball.command_menu import OpenMenu
from rogue_ball.drills import Drills, drill_computer, drill_state, drills_for
from rogue_ball.input import (
    DEFAULT_KEYMAP,
    DEFAULT_PLAYBOOK,
    DoubleTap,
    OpenCalls,
    OpenPlays,
    Quit,
    SearchAlignments,
    ToggleBoxScore,
    ToggleCallouts,
    TogglePause,
    ToggleRatings,
    key_name,
)
from rogue_ball.intent import coach_lines, intent
from rogue_ball.options import (
    calls_options,
    command_label,
    hint_line,
    key_for,
    on_ball_options,
    play_options,
)
from rogue_ball.playbyplay import describe
from rogue_ball.quit_confirm import QUESTION, ConfirmQuit
from rogue_ball.ratings import legend, ratings_table
from rogue_ball.render.camera import Camera, look_at
from rogue_ball.render.clock_hud import game_clock_text
from rogue_ball.render.draw import Hud, draw_frame
from rogue_ball.render.effects import Effects
from rogue_ball.session import Session, Steering
from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.commands import Steer
from rogue_ball.sim.events import EventLog
from rogue_ball.sim.periods import game_seconds_left, start_game
from rogue_ball.sim.setup import (
    five_out_vs_man,
    roster_lines,
    with_sampled_bodies,
    with_sampled_profiles,
)
from rogue_ball.sim.state import GameState, Team
from rogue_ball.sim.step import DT, TICK_HZ
from rogue_ball.snapshot import SNAPSHOT_EVERY, roster
from rogue_ball.steering import STEER_KEYS, steer_direction

WINDOW = (1280, 720)  # the window before it is maximized (`open_window`)
FPS = 60
FEED_LINES = 10
USER_TEAM = Team.HOME

log = logging.getLogger("rogue_ball.app")


def pick_roster_seed(seed: int, roster_seed: int | None, fresh: bool) -> int:
    """The roster seed: a fresh one drawn from the system's entropy, the one given, or the
    game seed."""
    if fresh:
        return random.SystemRandom().randrange(2 ** 31)
    return seed if roster_seed is None else roster_seed


def build_commit() -> str | None:
    """The commit this build runs, short hash with "-dirty" if the tree has local changes,
    so a game log names the code that played it. None outside a git checkout."""
    here = Path(__file__).parent
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=here,
                                capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                               cwd=here, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return commit + ("-dirty" if dirty.strip() else "")


def menu_root(menu: OpenMenu, state: GameState) -> command_menu.Menu:
    """The tree `menu` walks, rebuilt from `state` so the current calls are marked."""
    if menu.root == "plays":
        return command_menu.plays_menu(state, USER_TEAM, DEFAULT_PLAYBOOK)
    return command_menu.calls_menu(state, USER_TEAM)


def open_window() -> pygame.Surface:
    """A resizable window, maximized to the screen it opens on: the OS keeps its menu bar
    and the title bar, and the frame is drawn at whatever size the window has."""
    pygame.display.set_mode(WINDOW, pygame.RESIZABLE)
    pygame.Window.from_display_module().maximize()
    return pygame.display.get_surface()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    rosters = parser.add_mutually_exclusive_group()
    rosters.add_argument("--roster-seed", type=int,
                         help="seed for the sampled player ratings (default: --seed)")
    rosters.add_argument("--random-roster", action="store_true",
                         help="sample new rosters every game; the seed drawn is logged, so "
                              "--roster-seed replays it")
    parser.add_argument("--log", type=Path, default=Path("runs/play.jsonl"))
    parser.add_argument("--screenshot", type=Path, help="save one frame after ~1 s and exit")
    parser.add_argument("--drills", nargs="?", const="all", metavar="DEFENSES",
                        help="defense drills: one half-court trip against each defense and "
                             "big (rogue_ball/drills.py), looping; optionally a comma list "
                             "of defenses, e.g. --drills hedge,blitz")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    pygame.init()
    open_window()
    pygame.display.set_caption("rogue_ball")

    rng = random.Random(args.seed)
    computer = Computer(USER_TEAM.opponent)  # the user's team has no autopilot
    roster_seed = pick_roster_seed(args.seed, args.roster_seed, args.random_roster)
    roster_rng = random.Random(roster_seed)  # ratings, then bodies
    opening = with_sampled_bodies(with_sampled_profiles(five_out_vs_man(), roster_rng),
                                  roster_rng)  # the sampled rosters, five out: drills start here
    state = start_game(opening, TICK_HZ)  # four quarters (sim/periods.py); not in drills
    drills = None
    if args.drills is not None:
        names = None if args.drills == "all" else [n.strip() for n in args.drills.split(",")]
        drills = Drills(drills_for(names))
    if drills is not None:
        state = drill_state(opening, drills.drill)
        computer = drill_computer(drills.drill)
    session = Session(state, rng, [computer], USER_TEAM)  # owns the game: actions in, events out
    commit = build_commit()
    log.info("seed=%d roster seed=%d commit=%s", args.seed, roster_seed, commit)
    play(session, args.log, {"roster_seed": roster_seed, "commit": commit}, drills=drills,
         opening=opening, screenshot=args.screenshot)
    pygame.quit()


def play(session: Session, log_path: Path, header: dict, *, drills: Drills | None = None,
         opening: GameState | None = None, screenshot: Path | None = None,
         leave_when_final: bool = False) -> BoxScore:
    """Play `session` in the open window until the user quits; returns the box score.

    `header` is added to the event log's first record. Drills restart from `opening`. With
    `leave_when_final`, enter also leaves once the game is over (the tournament goes on)."""
    font = pygame.font.Font(None, 22)
    frame_clock = pygame.time.Clock()
    sim_clock = FixedStepClock(step_seconds=DT)
    menu_pause = MenuPause(sim_clock)  # the game stands still while a call menu is open
    show_callouts = True  # debug: what each player is doing (toggle in the keymap)
    show_ratings = True  # the ratings overview while paused (toggle in the keymap)
    show_box = True  # the box score, bottom right (toggle in the keymap)
    box = BoxScore()  # folded from every event the sim emits
    state = session.state
    camera = Camera(look_at(state))
    effects = Effects()  # the renderer's animation memory (strides, flashes)
    search: OpenMenu | AlignmentSearch | None = None  # an open menu takes every key
    keymap = DEFAULT_KEYMAP
    feed: deque[str] = deque(maxlen=FEED_LINES)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log.info("event log -> %s", log_path)
    for line in roster_lines(state):
        log.info("roster: %s", line)

    frames = 0
    with log_path.open("w") as f:
        event_log = EventLog(f)
        f.write(json.dumps(roster(state) | header) + "\n")
        if drills is not None:
            f.write(json.dumps(drills.start(state)) + "\n")
            log.info("%s", drills.label)
        running = True
        taps = DoubleTap()
        while running:
            elapsed = frame_clock.tick(FPS) / 1000.0
            state = session.state  # read to draw and to build the menus, never to decide
            over = leave_when_final and state.game is not None and state.game.final
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    running = False
                if ev.type != pygame.KEYDOWN:
                    continue
                name = key_name(pygame.key.name(ev.key), ev.unicode)
                if isinstance(search, ConfirmQuit):
                    answer = quit_confirm.press(search, name)
                    search, running = answer.asking, not answer.quit
                    continue
                if isinstance(search, OpenMenu):
                    pressed = command_menu.press(search, menu_root(search, state), name)
                    search, action = pressed.menu, pressed.action
                    if action is None:
                        continue
                elif isinstance(search, AlignmentSearch):
                    picked = alignment_search.press(search, name, ev.unicode, list(ALIGNMENTS))
                    search, action = picked.search, picked.call
                    if action is None:
                        continue
                elif over and name == "return":
                    running = False
                    continue
                elif name in STEER_KEYS:
                    continue  # held keys, read below
                elif name in keymap:
                    action = taps.read(keymap[name], pygame.time.get_ticks() / 1000.0)
                else:
                    continue
                if isinstance(action, OpenPlays):
                    if session.user_on_offense:
                        search = OpenMenu("plays")
                elif isinstance(action, OpenCalls):
                    search = OpenMenu("calls")
                elif isinstance(action, SearchAlignments):
                    search = AlignmentSearch()
                elif isinstance(action, Quit):
                    search = ConfirmQuit()  # asks first: escape also backs out of menus
                elif isinstance(action, ToggleCallouts):
                    show_callouts = not show_callouts
                elif isinstance(action, ToggleRatings):
                    show_ratings = not show_ratings
                    log.info("ratings overview %s", "on" if show_ratings else "off")
                elif isinstance(action, ToggleBoxScore):
                    show_box = not show_box
                elif isinstance(action, TogglePause):
                    sim_clock.toggle_pause()
                    log.info("%s at tick %d", "paused" if sim_clock.paused else "resumed", state.tick)
                else:
                    cmd = session.act(action)  # held for the catch or ignored: logged there
                    if cmd is not None:
                        log.info("queued %s for tick %d", command_label(cmd), state.tick + 1)

            if search is None:
                pressed_keys = pygame.key.get_pressed()
                held = {k for k in STEER_KEYS if pressed_keys[pygame.key.key_code(k)]}
                session.steer(Steering(*steer_direction(held), held=bool(held)))
            menu_pause.menu(search is not None)
            for _ in range(sim_clock.advance(elapsed)):
                stepped = session.advance()
                state = session.state
                event_log.write(stepped.reads)  # read before this step
                event_log.write(stepped.events)
                box = box.record_all(stepped.events)
                effects.hear(stepped.events, state)  # a referee's call to signal
                if state.tick % SNAPSHOT_EVERY == 0:
                    f.write(json.dumps(session.snapshot()) + "\n")
                stamp = None if state.game is None else game_clock_text(
                    state.game, game_seconds_left(state, TICK_HZ))
                for e in stepped.events:
                    log.info("%s", e)
                    line = describe(e, stamp)
                    if line is not None:
                        feed.append(line)
                if pause_on_timeout(sim_clock, stepped.events):
                    log.info("timeout at tick %d: paused", state.tick)
                    break
                if drills is not None and drills.watch(state, stepped.events):
                    f.write(json.dumps(drills.end_record(state)) + "\n")
                    drills.advance()
                    session.restart(drill_state(opening, drills.drill, state),
                                    [drill_computer(drills.drill)])
                    state = session.state
                    f.write(json.dumps(drills.start(state)) + "\n")
                    log.info("%s", drills.label)
                    feed.append(drills.label)

            on_defense = not session.user_on_offense
            if on_defense and isinstance(search, OpenMenu) and search.root == "plays":
                search = None  # the ball changed hands: no play to call
            options = (on_ball_options(state, keymap, USER_TEAM)
                       + play_options(state, keymap, USER_TEAM)
                       + calls_options(state, keymap, USER_TEAM))
            title = ("on defense" if on_defense
                     else "on ball: steering" if session.steering else "on ball")
            if isinstance(search, OpenMenu):
                title, options = command_menu.panel(search, menu_root(search, state))
            elif isinstance(search, AlignmentSearch):
                title, options = alignment_search.search_panel(
                    search, list(ALIGNMENTS), state.alignment[USER_TEAM])
            ratings_key = key_for(keymap, ToggleRatings())
            overview = sim_clock.paused and search is None  # a menu keeps the screen
            hud = Hud(options=options,
                      title=title,
                      queued=[command_label(c) for c in session.queued  # a steer is not a call
                              if not isinstance(c, Steer)],
                      feed=list(feed), hint="ENTER go on" if over else hint_line(keymap),
                      callouts=({p.id: intent(state, p) for p in state.players}
                                if show_callouts else {}),
                      coach=((drills.hud_lines() if drills is not None else [])
                             + (coach_lines(state, USER_TEAM.opponent)  # read while paused
                                if sim_clock.paused else [])),
                      pause_hint=(f"{ratings_key.upper()} ratings"
                                  if overview and not show_ratings and ratings_key else ""),
                      ratings=(ratings_table(state, USER_TEAM)
                               if overview and show_ratings else None),
                      ratings_legend=legend(ratings_key),
                      box_score=box_table(box, state) if show_box else (),
                      confirm=QUESTION if isinstance(search, ConfirmQuit) else "")
            camera = camera.follow(look_at(state), elapsed)
            effects.observe(session.prev, state, sim_clock.alpha)
            screen = pygame.display.get_surface()  # resized with the window
            draw_frame(screen, camera.projection(*screen.get_size()), font, session.prev, state,
                       sim_clock.alpha, sim_clock.paused, hud, effects)
            pygame.display.flip()

            frames += 1
            if screenshot and frames >= FPS:
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                pygame.image.save(screen, screenshot)
                log.info("screenshot -> %s", screenshot)
                running = False
    return box
