"""Interactive window: input -> commands -> fixed-step sim -> interpolated render."""

import argparse
import logging
import random
from collections import deque
from pathlib import Path

import pygame

from rogue_ball.clock import FixedStepClock
from rogue_ball.input import DEFAULT_KEYMAP, Quit, TogglePause, action_to_command
from rogue_ball.options import (
    command_label,
    defense_options,
    hint_line,
    on_ball_options,
    play_options,
)
from rogue_ball.playbyplay import describe
from rogue_ball.render.draw import Hud, draw_frame
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.autopilot import run_offense
from rogue_ball.sim.commands import Command
from rogue_ball.sim.events import EventLog
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import DT, step

WINDOW = (1280, 720)
FPS = 60
FEED_LINES = 10
USER_TEAM = Team.HOME

log = logging.getLogger("rogue_ball.app")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--log", type=Path, default=Path("runs/play.jsonl"))
    parser.add_argument("--screenshot", type=Path, help="save one frame after ~1 s and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    pygame.init()
    screen = pygame.display.set_mode(WINDOW)
    pygame.display.set_caption("rogue_ball")
    font = pygame.font.Font(None, 22)
    proj = IsoProjection.fit(*WINDOW)
    frame_clock = pygame.time.Clock()
    sim_clock = FixedStepClock(step_seconds=DT)

    rng = random.Random(args.seed)
    state = prev = five_out_vs_man()
    pending: list[Command] = []
    keymap = DEFAULT_KEYMAP
    feed: deque[str] = deque(maxlen=FEED_LINES)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    log.info("seed=%d event log -> %s", args.seed, args.log)

    frames = 0
    with args.log.open("w") as f:
        event_log = EventLog(f)
        running = True
        while running:
            elapsed = frame_clock.tick(FPS) / 1000.0
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    running = False
                if ev.type != pygame.KEYDOWN or pygame.key.name(ev.key) not in keymap:
                    continue
                action = keymap[pygame.key.name(ev.key)]
                if isinstance(action, Quit):
                    running = False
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

            for _ in range(sim_clock.advance(elapsed)):
                commands = pending + run_offense(state, rng, USER_TEAM.opponent)
                pending = []
                result = step(state, commands, rng)
                # a new possession teleports everyone: don't interpolate across it
                prev = result.state if result.state.possession != state.possession else state
                state = result.state
                event_log.write(result.events)
                for e in result.events:
                    log.info("%s", e)
                    line = describe(e)
                    if line is not None:
                        feed.append(line)

            on_defense = state.offense is not USER_TEAM
            options = (defense_options(state, keymap, USER_TEAM) if on_defense else
                       on_ball_options(state, keymap, USER_TEAM)
                       + play_options(state, keymap, USER_TEAM))
            hud = Hud(options=options,
                      title="on defense" if on_defense else "on ball",
                      queued=[command_label(c) for c in pending],
                      feed=list(feed), hint=hint_line(keymap))
            draw_frame(screen, proj, font, prev, state, sim_clock.alpha, sim_clock.paused, hud)
            pygame.display.flip()

            frames += 1
            if args.screenshot and frames >= FPS:
                args.screenshot.parent.mkdir(parents=True, exist_ok=True)
                pygame.image.save(screen, args.screenshot)
                log.info("screenshot -> %s", args.screenshot)
                running = False
    pygame.quit()
