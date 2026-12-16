---
name: calls-incidence-profiles-success
description: rogue_ball design rule — tactical calls change how often a contest happens; player/coach profiles change who wins it
metadata:
  node_type: memory
  type: feedback
  originSessionId: 7948f196-9671-4952-88f9-cdf63dc6776c
  modified: 2026-12-15T19:17:25.402Z
---

Team calls (press, pressure, pace, etc.) raise or lower the *incidence* of a contest (e.g. how often an on-ball duel fires). Player and coach stat profiles set the *success rate* (strip vs beaten vs contained). Do not bake success odds into a call.

**Why:** user correction on the on-ball duel (2026-12-15): "press should raise incidence rate, player and coach stat profiles should raise success rate".

**How to apply:** when adding any probabilistic mechanic, split it into an incidence knob driven by calls and an odds function that takes the players (and later the coach) as its inputs, with placeholder constants until ratings exist. Related: [[keyboard-input-over-mouse]].
