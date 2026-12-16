# handoff — 2026-12-16

Where rogue_ball stands right now, for picking up on a new device. The three standing docs remain the record: `docs/overview.md` (vision), `docs/codebase_knowledge.md` (domain + code context), `docs/working_plan.md` (plan, decisions, measurements, progress log). This page is the short path into them.

## vision

An isometric 2D basketball roguelite built on **strategy and statistical simulation, not physics**. You coach a roster of synthetic players (later sampled from Basketball Reference). You make the calls in real time with pause: plays, alignments, defensive schemes and coverages, priorities like crashing the glass or getting back. On your own team you also make the passing, shooting and attacking reads. Dribbling and crossovers are not the game.

Principles the user has set, which every change should respect:

- **Calls set incidence, profiles set success.** A coach's call (press, double, deny…) changes how often a contest happens. Player and coach ratings set its odds. Mismatches show up through odds, not rules, and should wash out in the ratings.
- **A layered simulation, under the same rules for both sides.** The coach layer issues team calls. The player layer decides inside those calls. The computer uses only the levers the user has, at human speed: reads carry a reaction plus decide-time floor. Decisions live in `sim/autopilot.py`, never in `step()`.
- **The right defense doesn't always stop a play.** It makes the play less effective and pushes the other side into a tactical adjustment.
- **Tracer bullet:** end-to-end and tested first, then features. The order the user set: mechanics fundamentals → gameplay loop → AI (the biggest piece) → coaches as a layer on the mechanics → the roguelite loop that conducts them.

## state of the build

- Python 3.13 + pygame-ce, managed with `uv`. Run `uv run rogue-ball --log <path>.jsonl`. Always pass `--log`, because the default overwrites the game log. The user keeps their play logs in `runs/`, which is git-ignored; copy it by hand.
- Tests: `uv run pytest -q` (xdist `-n auto`; use `-n0` when monkeypatching). 620 pass. Lint with `uv run ruff check src tests`.
- `main` is at the latest work. Every feature/bug branch is merged and pushed to `git@github.com:rreggiar/rogue_ball.git`.
- **Already built:**
  - A headless deterministic sim at 20 Hz.
  - Court and iso camera, with the rim raised above the floor.
  - Passing with lane reads and steals; shooting with contests; dunks.
  - Drives with containment, pickups and strips.
  - Screens and PnR coverages: drop, hedge, switch, blitz.
  - Help and rotation; man and 2-3 zone; pressure levels.
  - Rebounding with glass calls; transition: get back, press, outlets, filling lanes.
  - Inbounds and throw-ins; a shot clock.
  - Alignments and plays (searchable menus); cuts and cut-throughs.
  - Handler calls; facing and vision (back-cuts).
  - Body and profile ratings sampled from a normal distribution.
  - The computer on both layers:
    - its offensive coach commits to calls;
    - its defensive coach answers repeated damage with counters;
    - its holder chooses by expected-point value.
  - Debug callouts and a coach panel.

## keys (default keymap, `src/rogue_ball/input.py`)

| key | action |
|---|---|
| 1–5 | pass to that slot |
| s / k / j | shoot / drive / pull back |
| q w e r t | cut for slot 1–5 (double-tap: cut through) |
| / | play search (then the screener's number) |
| a | alignment menu |
| : | defense menu (scheme, pressure, screens, break, help, double, **deny**) |
| , | pick handlers |
| m z / l n p | man, zone / pack, normal, press |
| b h x d | drop, hedge, switch, blitz |
| u y o | break defense: normal, get back, press |
| c v g | glass: crash, balance, back |
| f / i / . | pace / inbounder / help level |
| ` / space / esc | callouts / pause / quit |

## what we were just doing (this session, newest last)

Each item came from user playtests of the computer's offense ("a gimmicky amount of passing, open threes, crowded paint, superhuman reads").

1. **The computer reads at human speed** (`feature/catch-and-survey`).
   - On a catch, the holder waits his reaction plus `DECIDE_TIME` (0.3 s) before acting.
   - A two-stage choice: kind (hold, shoot, drive, best pass), then the receiver.
   - Median hold went 0.35 → 0.70 s.
2. **A man back-cuts only into an empty paint, one at a time** (`bug/cut-into-crowd`). Cuts per trip went 1.19 → 0.17, and men in the paint average 1.03.
3. **A pass is priced against the closeout** (`feature/price-the-closeout`).
   - `autopilot.closed_out`: defenders run at the catch spot during the flight and the receiver's read.
   - Passes per trip went 3.4 → 2.4; median hold is 1.35 s.
4. **The deny call** (`feature/deny-a-man`). The user's log showed the computer's corner shooter taking 13 of 20 shots, some wide open after a change of possession. The user asked for a defensive counter.
   - `SetDeny(team, slot)`, from `:` → deny → 1–5.
   - The denier plays full pressure in the passing lane, never helps or rotates, and is the shadow in transition: always assigned, never left for the rim.
   - Measured: the denied man's catches fall 0.59 → 0.53 per trip and his shots 0.24 → 0.20. His defender holds 3.1 ft off in the half court. Most of his touches come in transition footraces.
   - Details are in `working_plan.md` under "Deny a man".

## decisions waiting on the user

From the deny work, pick the next step:

1. **Box-and-1:** under zone the deny currently does nothing. The defense design names box-and-1, a four-man zone plus one denier.
2. **The offense's answer:** the denied man back-cuts a defender who is overplaying the lane. The user named this as the counter.
3. **The computer coach calls a deny** on the man hurting it, through the same counter-reads as its double.

Also open:
- **Pace:** trips run about 8.3 s, against about 14 s in the NBA. Watch whether the computer shoots too early.
- **Not yet read:** `runs/deny.jsonl`, the user's first game with the deny.
- **Carried from before:**
  - zone help and late weak-side help;
  - rebounding effect size;
  - stamina, which drives pace and the push/pull cost;
  - placeholder counters;
  - help-call churn (AI5).

## after that (the user's order)

1. Finish the computer-offense and defense loop above.
2. **Player model:** a one-time Basketball Reference pull cached in `data/raw/` (git-ignored, never shipped), stats → ratings, synthetic generator, calibrated to league four factors.
3. Back to mechanics fine-tuning: movement, timing, player presence, rim rates.
4. Then coaches as a layer, then the roguelite loop.

## working agreements

- Docs first: keep `overview`, `codebase_knowledge` and `working_plan` current. Log every measurement and every deliberate spec change in `working_plan`.
- **The inner loop:**
  - Read the file, then make the smallest step.
  - Run the tests and ruff.
  - Make a conventional, imperative commit ending `Co-Authored-By: Claude …`.
- One branch per change (`feature/`, `bug/`, `docs/`, `refactor/`). Claude fast-forwards it into main and branches the next change from main.
- If a test fails, change the code, not the test, unless it's a logged spec change. Never mock or skip real dependencies. Stop after two failed approaches.
- Measure behavior changes in computer-vs-computer games, pooled over seeds and parallelized. The scripts so far lived in a temporary scratchpad and are **not in the repo**, so rewrite them as needed: games via `with_sampled_profiles(five_out_vs_man(), rng)` plus two `Computer`s stepping `step()`.
- Communication: terse and evidence-based. Defer on basketball, push back on engineering.
- Agent memory notes are in `docs/agent_memory/`. Copy them to `~/.claude/projects/<repo-path-with-dashes>/memory/` on the new device.
