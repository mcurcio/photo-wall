---
name: frame-setup
description: The rules for setting a Frame up by eye or by meter. Load before designing, building or reviewing anything that touches the setup's tools, steps or words (central/frame_setup/, setup.json, the console's frame-setup folder), a test or reference picture on the Frame, the display's own settings (brightness, black, contrast, sharpness, signal range), a picture correction, or a match to the room's light. Also before telling a person how to set a display up.
---

# frame-setup

1. **Read [docs/setup-requirements.md](../../../docs/setup-requirements.md) first.** It holds the owner's own words, what a good result is (the display's own settings, the software's adjustments, the person's evening), each row with its pass, fail and check, and what no setup can fix. Nothing here restates it.
2. **Check your change row by row** (D, A, L and P; then H, S and U) and write in the pull request what it does to each row it touches: passed, failed or not checked, and how. A "must" or an **agreed** row it would break is a question for the owner, never a trade to make quietly. A **proposed** row it fails is reported, with the reason in the decision record. Never call a row agreed unless it says so with a date.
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
