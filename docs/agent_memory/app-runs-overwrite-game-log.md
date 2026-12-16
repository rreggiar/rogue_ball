---
name: app-runs-overwrite-game-log
description: "rogue_ball: running the app (even --screenshot) truncates runs/play.jsonl, the user's game log; pass --log to the scratchpad"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 7948f196-9671-4952-88f9-cdf63dc6776c
  modified: 2026-12-16T03:53:02.411Z
---

`rogue-ball` opens `--log` (default `runs/play.jsonl`) with mode "w". Any app run of mine, including `--screenshot`, wipes the user's last game log, which they ask me to analyse ("check the logs").

**Why:** on 2026-12-15 a screenshot run erased the log of a game the user had played.

**How to apply:** always run the app with `--log <scratchpad>/x.jsonl`. Copy `runs/play.jsonl` to the scratchpad before analysing it. Related: [[verify-user-can-do-it]].
