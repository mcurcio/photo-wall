---
name: frame-setup
description: The rules for setting a Frame up by eye or by meter. Load before designing, building or reviewing anything that touches the setup's tools, steps or words (central/frame_setup/, setup.json, the console's frame-setup folder), a test or reference picture on the Frame, the display's own settings (brightness, black, contrast, sharpness, signal range), a picture correction, or a match to the room's light. Also before telling a person how to set a display up.
---

# frame-setup

1. **Read [docs/setup-requirements.md](../../../docs/setup-requirements.md) first.** It holds the owner's own words, each with its kind and its check, and the experts' advice. Nothing here restates it.
2. **Write down what your change does to each row it touches** (D1 to D5, A1 to A3, L1 to L4, P1 to P8, E1 to E8), in the pull request. A "must" a change would break is a question for the owner, never a trade to make quietly. Advice you drop needs its reason in the decision record.
3. **Walk it as the person at the display,** remote in one hand and phone in the other, one step at a time: what is on the screen, what am I told to look at, what do I turn, how do I know I am done, and what if I can't? Ask that of a reviewer who has not read the code, too.
4. **Trace the picture to the pixels** before saying a step is untouched: Central's drawing (`central/frame_setup/`), the picture document, then `player/geometry.py` `final_pixel` and its shader `player/pattern_pass.py`. What is skipped there is not the same as what Central already worked into the drawing.
5. **Where a row can be a test, it is one.** Say which row in the test's docstring.
6. Say what was never tried on a real display.

| For | Go to |
|---|---|
| How it is built today | [0048](../../../docs/decisions/0048-setup-by-eye.md) (matches, arithmetic), [0066](../../../docs/decisions/0066-setup-as-a-toolbox.md) (tools, the setup file), [0041](../../../docs/decisions/0041-display-setup.md) (the metered run) |
| The console page's look and words | the `console-ux` skill |
| Driving a display from a Pi, reading its signal | the `display-control` skill |
| When a setup goes wrong | [runbook](../../../docs/runbook.md) |
