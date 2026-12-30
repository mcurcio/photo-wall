"""Display setup (decision 0041): one measured session per Frame, the display first.

Pure: the standard library and `contracts` only (no numpy, no database, FastAPI or `nodeapi`;
pyproject's import-linter contract "Display setup is pure"), so every fit runs on Central or a Node
(owner, 2026-12-16: "any automated calibration must use pure math and avoid LLM inference so that
it can reliably run on Central or a node").

Modules, each the one home of its rules:
- `model`: the vocabulary: parts, how each was set (`Found`), the run's steps and its record,
  a lamp's table, a daylight sample.
- `linear`: the small linear algebra the fits need (3 x 3 solves, least squares).
- `meter_colour`: a meter reading's cells as light: which cells are the screen, the grey card's
  cells, camera RGB to XYZ, luminance.
- `steadiness`: whether the room and the display hold still enough to measure.
- `display_settings`: which value of the display's own contrast, brightness and gains to keep.
- `tone`: the 33-knot tone curves from measured levels; identity within the spread.
- `lamps`: a lamp's table from its off-on-off bracket, any combination's prediction, the
  additivity check.
- `daylight`: the sun's place, the clear-sky model, the virtual sun, an estimate with its spread
  and its shrink.
- `colour`: Exact colour's matrix and the camera's correction per display model.
- `status`: the one-line status from the Found records.
- `ports`: what the run needs from the world (the meter, the picture session, the lamps, the clock).
- `run`: the setup run, step by step, over the ports.
- `simulated`: a display, a room and a meter in software, for tests and a dry run.
"""
