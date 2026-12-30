# Pi timing kit for PR 187's baked video program

A throwaway kit, not for merge. It times what each step of the baked video program costs or saves
on a Pi 5's GPU, on PR 187's head or later. Nothing here has run on a Pi yet. The picture check and
the instruction counts below were run in a container (software GL, and Mesa 25.2.8's V3D compiler
told it is V3D 7.1).

## Files

- `limits_bench.py`: patches the Player in memory, as the earlier `variants.py` did, and times each
  variant against as-built. `--check` compares every variant's picture with as-built's on software
  GL; `--dry` runs the timing loop there. Its docstring lists the variants.
- `slot.sh`: the order of the runs on the Pi; one JSONL file per step. It stops and starts nothing.
- `decode_beside.py`: keeps the HEVC decoder busy beside a bench run.
- `clock_log.sh`: temperature, GPU clock and throttle flags once a second.
- `read_only.sh`: facts about the Pi (versions, clocks, fan, memory). Changes nothing.

## Rules of a run

- Follow docs/runbook.md, "The render bench and Pi testing before merge": the same overlay and
  Python as `look_cost`, the Player and the display software stopped, never paused with a signal.
- Everything staged goes under /run and is removed at the end. No reboot and no package installs
  unless the owner approved them for that run.
- Before anything is stopped, both of these must print their help inside the overlay:
  `python3 -m scripts.render_bench.look_cost --help` and `python3 limits_bench.py --help`.
- A step that fails is reported as it failed. Clips: say where they came from, because the content
  changes the curve table's cost.

## A run

    HEAD=<repo at PR 187's head> BASE=<repo at df6813e7> KIT=<this folder> OUT=<results folder> \
    FIRE=<3000x2140 clip> UHD=<3840x2160 clip> CASTLE=<1704x1216 clip> bash slot.sh all

About 38 minutes of runs. If time runs short, the order of value is: head2995, limits2995, head3840,
limits3840, beside, two, base2995, castle, counts, trace.

## What each number is held to

Instructions the baked video program runs per pixel (offline count; `counts` gives the Pi's own):

| Program | rolloff on (3 and 4 lights) | rolloff off (2 lights) |
|---|---|---|
| df6813e7 (this morning's kind) | 143 | 143 |
| PR head 4aa10d86 | 117 | 98 |
| video_uniform | 128 | 109 |
| dither_computed (one more texture read) | 130 | 112 |
| lean_uv | 112 | 93 |
| lean_place | 115 | 96 |
| lean_map | 111 | 91 |
| lean_rest | 104 | 83 |
| shape_map (each placed light's shape in the map) | 126 | 107 |
| shape_lean (shape_map with the lean steps) | 118 | 100 |

Forecast: one instruction per pixel costs 0.104 to 0.13 ms at 2995x2140 and 0.135 to 0.165 ms at
3840x2160 (16 QPUs, 4 pixels each, 960 MHz). So at 2995x2140, three lights:

| Variant against as_built | Forecast, ms |
|---|---|
| no_invalidate | +0.5 to +4.0 |
| video_uniform | +1.1 to +1.4 |
| dither_computed | +1.35 to +1.7, plus its read |
| roll_other (other picture) | -2.0 to -2.5; at two lights +2.0 to +2.5 |
| lean_uv | -0.5 to -0.65 |
| lean_place | -0.2 to -0.26 |
| lean_map | -0.6 to -0.8 |
| lean_rest | -1.35 to -1.7; at two lights -1.6 to -2.0 |
| shape_map | +0.9 to +1.2 |
| shape_lean | +0.1 to +0.13 |
| clear_instead | 0 |

The test that decides most: `video_uniform`. If it costs under 0.6 ms, instructions are not what
limits this GPU, and every instruction row of the budget shrinks with it.
`--parity` compares each variant's picture with as-built's on the Pi's own GPU: `max_levels` above 1
on anything but roll_other at three lights means the variant is wrong there and its time does not count.
