"""Interactive window: input -> commands -> fixed-step sim -> interpolated render."""

import argparse
import json
import logging
import random
from collections import deque
from pathlib import Path

import pygame

from rogue_ball import alignment_search, defense_search, handler_search
from rogue_ball.alignment_search import AlignmentSearch
from rogue_ball.box_score import BoxScore, box_table
from rogue_ball.clock import FixedStepClock, MenuPause
from rogue_ball.defense_search import DefenseSearch
from rogue_ball.drills import Drills, drill_computer, drill_state, drills_for
from rogue_ball.handler_search import HandlerSearch
from rogue_ball.input import (
    DEFAULT_KEYMAP,
    DEFAULT_PLAYBOOK,
    DoubleTap,
    PickHandlers,
    Quit,
    SearchAlignments,
    SearchDefense,
    SearchPlays,
    ToggleBoxScore,
    ToggleCallouts,
    TogglePause,
    ToggleRatings,
    action_to_command,
)
from rogue_ball.intent import coach_lines, intent
from rogue_ball.options import (
    alignment_options,
    command_label,
    defense_options,
    glass_options,
    handler_options,
    hint_line,
    inbounder_options,
    key_for,
    on_ball_options,
    pace_options,
    play_options,
)
from rogue_ball.play_search import PlaySearch, handler_slot, press, search_panel
from rogue_ball.playbyplay import describe
from rogue_ball.ratings import legend, ratings_table
from rogue_ball.render.camera import Camera, look_at
from rogue_ball.render.draw import Hud, draw_frame
from rogue_ball.render.effects import Effects
from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.commands import Command, Steer
from rogue_ball.sim.events import EventLog
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import (
    five_out_vs_man,
    roster_lines,
    with_sampled_bodies,
    with_sampled_profiles,
)
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import DT, TICK_HZ, step
from rogue_ball.snapshot import SNAPSHOT_EVERY, roster, snapshot
from rogue_ball.steering import STEER_KEYS, steer_command

WINDOW = (1280, 720)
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
    parser.add_argument("--steer", action="store_true",
                        help="experimental: steer your ball-handler with h/j/k/l "
                             "(those keys stop making their calls; rogue_ball/steering.py)")
    parser.add_argument("--drills", nargs="?", const="all", metavar="DEFENSES",
                        help="defense drills: one half-court trip against each defense and "
                             "big (rogue_ball/drills.py), looping; optionally a comma list "
                             "of defenses, e.g. --drills hedge,blitz")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    pygame.init()
    screen = pygame.display.set_mode(WINDOW)
    pygame.display.set_caption("rogue_ball")
    font = pygame.font.Font(None, 22)
    frame_clock = pygame.time.Clock()
    sim_clock = FixedStepClock(step_seconds=DT)
    menu_pause = MenuPause(sim_clock)  # the game stands still while a call menu is open

    rng = random.Random(args.seed)
    computer = Computer(USER_TEAM.opponent)  # the user's team has no autopilot
    show_callouts = True  # debug: what each player is doing (toggle in the keymap)
    show_ratings = True  # the ratings overview while paused (toggle in the keymap)
    show_box = True  # the box score, bottom right (toggle in the keymap)
    box = BoxScore()  # folded from every event the sim emits
    roster_seed = pick_roster_seed(args.seed, args.roster_seed, args.random_roster)
    roster_rng = random.Random(roster_seed)  # ratings, then bodies
    state = prev = with_sampled_bodies(with_sampled_profiles(five_out_vs_man(), roster_rng),
                                       roster_rng)
    opening = state  # the sampled rosters, five out: every drill starts from it
    state = prev = start_game(state, TICK_HZ)  # four quarters (sim/periods.py); not in drills
    drills = None
    if args.drills is not None:
        names = None if args.drills == "all" else [n.strip() for n in args.drills.split(",")]
        drills = Drills(drills_for(names))
    if drills is not None:
        state = prev = drill_state(opening, drills.drill)
        computer = drill_computer(drills.drill)
    camera = Camera(look_at(state))
    effects = Effects()  # the renderer's animation memory (strides, flashes)
    pending: list[Command] = []
    search: PlaySearch | AlignmentSearch | DefenseSearch | HandlerSearch | None = None
    keymap = DEFAULT_KEYMAP
    feed: deque[str] = deque(maxlen=FEED_LINES)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    log.info("seed=%d roster seed=%d event log -> %s", args.seed, roster_seed, args.log)
    for line in roster_lines(state):
        log.info("roster: %s", line)

    frames = 0
    with args.log.open("w") as f:
        event_log = EventLog(f)
        f.write(json.dumps(roster(state) | {"roster_seed": roster_seed}) + "\n")
        if drills is not None:
            f.write(json.dumps(drills.start(state)) + "\n")
            log.info("%s", drills.label)
        running = True
        taps = DoubleTap()
        steering = False  # the user's handler is running where the keys point him
        while running:
            elapsed = frame_clock.tick(FPS) / 1000.0
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    running = False
                if ev.type != pygame.KEYDOWN:
                    continue
                name = ":" if ev.unicode == ":" else pygame.key.name(ev.key)
                if isinstance(search, DefenseSearch):
                    picked = defense_search.press(search, name, ev.unicode, state.calls,
                                                  USER_TEAM)
                    search, action = picked.search, picked.call
                    if action is None:
                        continue
                elif isinstance(search, HandlerSearch):
                    picked = handler_search.press(search, name, state.handlers[USER_TEAM])
                    search, action = picked.search, picked.call
                    if action is None:
                        continue
                elif isinstance(search, AlignmentSearch):  # an open search takes every key
                    picked = alignment_search.press(search, name, ev.unicode, list(ALIGNMENTS))
                    search, action = picked.search, picked.call
                    if action is None:
                        continue
                elif search is not None:
                    pressed = press(search, name, ev.unicode, DEFAULT_PLAYBOOK,
                                    handler_slot(state, USER_TEAM))
                    search, action = pressed.search, pressed.call
                    if action is None:
                        continue
                elif args.steer and name in STEER_KEYS:
                    continue  # held keys, read below
                elif name in keymap:
                    action = taps.read(keymap[name], pygame.time.get_ticks() / 1000.0)
                else:
                    continue
                if isinstance(action, SearchPlays):
                    if state.offense is USER_TEAM:
                        search = PlaySearch()
                elif isinstance(action, SearchAlignments):
                    search = AlignmentSearch()
                elif isinstance(action, SearchDefense):
                    search = DefenseSearch()
                elif isinstance(action, PickHandlers):
                    search = HandlerSearch()
                elif isinstance(action, Quit):
                    running = False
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
                    cmd = action_to_command(state, action, USER_TEAM)
                    if cmd is None:
                        log.info("ignored %s at tick %d", action, state.tick)
                    else:
                        pending.append(cmd)
                        log.info("queued %s for tick %d", command_label(cmd), state.tick + 1)

            if args.steer and search is None:
                pressed_keys = pygame.key.get_pressed()
                held = {k for k in STEER_KEYS if pressed_keys[pygame.key.key_code(k)]}
                cmd = steer_command(state, USER_TEAM, held, steering)
                steering = bool(held) and cmd is not None
                if cmd is not None and not any(isinstance(c, Steer) for c in pending):
                    pending.append(cmd)
            menu_pause.menu(search is not None)
            for _ in range(sim_clock.advance(elapsed)):
                commands = pending + computer.commands(state, rng)
                pending = []
                result = step(state, commands, rng)
                prev = state
                state = result.state
                event_log.write(computer.take_reads())  # read before this step
                event_log.write(result.events)
                box = box.record_all(result.events)
                if state.tick % SNAPSHOT_EVERY == 0:
                    f.write(json.dumps(snapshot(state)) + "\n")
                for e in result.events:
                    log.info("%s", e)
                    line = describe(e)
                    if line is not None:
                        feed.append(line)
                if drills is not None and drills.watch(state, result.events):
                    f.write(json.dumps(drills.end_record(state)) + "\n")
                    drills.advance()
                    state = prev = drill_state(opening, drills.drill, state)
                    computer = drill_computer(drills.drill)
                    pending = []
                    f.write(json.dumps(drills.start(state)) + "\n")
                    log.info("%s", drills.label)
                    feed.append(drills.label)

            on_defense = state.offense is not USER_TEAM
            if on_defense and isinstance(search, PlaySearch):
                search = None  # the ball changed hands: no play to call
            options = (defense_options(state, keymap, USER_TEAM) if on_defense else
                       on_ball_options(state, keymap, USER_TEAM)
                       + play_options(state, keymap, USER_TEAM)
                       + glass_options(state, keymap, USER_TEAM))
            options += alignment_options(state, keymap, USER_TEAM)
            options += pace_options(state, keymap, USER_TEAM)
            options += inbounder_options(state, keymap, USER_TEAM)
            options += handler_options(state, keymap, USER_TEAM)
            title = "on defense" if on_defense else "on ball"
            if isinstance(search, DefenseSearch):
                title, options = defense_search.search_panel(search, state.calls, USER_TEAM)
            elif isinstance(search, HandlerSearch):
                title, options = handler_search.search_panel(search, state.handlers[USER_TEAM])
            elif isinstance(search, AlignmentSearch):
                title, options = alignment_search.search_panel(
                    search, list(ALIGNMENTS), state.alignment[USER_TEAM])
            elif search is not None:
                title, options = search_panel(search, DEFAULT_PLAYBOOK,
                                              handler_slot(state, USER_TEAM))
            ratings_key = key_for(keymap, ToggleRatings())
            overview = sim_clock.paused and search is None  # a menu keeps the screen
            hud = Hud(options=options,
                      title=title,
                      queued=[command_label(c) for c in pending],
                      feed=list(feed), hint=hint_line(keymap),
                      callouts=({p.id: intent(state, p) for p in state.players}
                                if show_callouts else {}),
                      coach=((drills.hud_lines() if drills is not None else [])
                             + coach_lines(state, USER_TEAM.opponent)),
                      pause_hint=(f"{ratings_key.upper()} ratings"
                                  if overview and not show_ratings and ratings_key else ""),
                      ratings=(ratings_table(state, USER_TEAM)
                               if overview and show_ratings else None),
                      ratings_legend=legend(ratings_key),
                      box_score=box_table(box, state) if show_box else ())
            camera = camera.follow(look_at(state), elapsed)
            effects.observe(prev, state, sim_clock.alpha)
            draw_frame(screen, camera.projection(*WINDOW), font, prev, state, sim_clock.alpha,
                       sim_clock.paused, hud, effects)
            pygame.display.flip()

            frames += 1
            if args.screenshot and frames >= FPS:
                args.screenshot.parent.mkdir(parents=True, exist_ok=True)
                pygame.image.save(screen, args.screenshot)
                log.info("screenshot -> %s", args.screenshot)
                running = False
    pygame.quit()
