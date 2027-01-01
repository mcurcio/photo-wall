<!-- page-kind: decision -->
# 0041 — Display setup: one measured session per Frame, the display first

**Date:** 2026-12-17 · **Page kind:** decision · **Status:** built in [#176](https://github.com/mcurcio/photo-wall/pull/176), awaiting the owner's review. **Layer:** system (the picture document and the Player, a meter on a Node's host line, a lamp ask to Home Assistant through Galleria, a setup run in Central, the console's Picture tab). **Builds on:** [0022](0022-picture-hardware-and-software-apart.md) (hardware and software apart), [0024](0024-display-tuning.md) (the picture session, test patterns), [0028](0028-room-light.md) (room light, the Display's light; amended below), [0037](0037-each-layer-states-itself.md) (each device states itself on its own bus). **Supersedes in part:** [0026](0026-calibration-targets.md) and [0027](0027-calibration-targets-v2.md) (printed boards and the agent-read reader are no longer the way a Display is set; they stay for the bench).

**Amended 2026-12-31** by [0048](0048-setup-by-eye.md): the by-eye pass and its route are replaced by Overview's Set up this Frame; the Player's starting curve is a plain 2.2 power, so corrections kept before it were cleared; lamps go back to Adaptive Lighting. The metered run stands.

**Decision owner:** the owner. His words are quoted; everything else here is a design choice, revisable.

**Pages:** research and validation, [phase 1](https://claude.ai/artifact/WepjQPodNvvKq5S4Z2K6Nh) (its "Validation" and "Revision" sections hold the simulations every number below comes from); the design, [Display setup: simple first, powerful when wanted](https://claude.ai/artifact/5JDTsi28m1myS4UsiB3gag); the mockups, [canvas](https://claude.ai/artifact/NfaQi8iUm1fhD8o7TfTDi3).

## The owner's words

The current list, with each one's check, is [setup requirements](../setup-requirements.md); it wins over this table.

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "I need both a simpler process, and more control and flexibility to finely tune cheap displays" | owner, 2026-12-16 | goal | one simple path, every part reachable in All settings |
| "I don't like the idea of "matching displays to displays". That will just accumulate error" | owner, 2026-12-16 | rule | every part is set against an absolute reference, never another Display |
| "any proposal cannot rely on me printing reference materials" | owner, 2026-12-16 | rule | references are a bought grey card, the meter and a colorimeter; the screen draws every target |
| "any automated calibration must use pure math and avoid LLM inference so that it can reliably run on Central or a node" | owner, 2026-12-16 | rule | `central/display_setup/` is numpy and the standard library; no model reads a picture |
| "the display should be calibrated first, before any software calibrations are applied ... a high quality display hopefully doesnt need any software calibrations" | owner, 2026-12-16 | rule | the run sets the display's own settings first; software corrects only what is left, identity when within the spread |
| "my family room has a half dozen different lights (including windows) that might be in various configurations" | owner, 2026-12-16 | requirement | every lamp is learned alone; any combination is predicted as the sum and checked |
| "Assume that there is no light sensor at all. The calibration needs to be strong enough to configure on missing/bad data" | owner, 2026-12-17 | requirement | daylight is modelled (a virtual sun) with a spread, and the effect shrinks as the spread grows |
| "I shouldn't have to think about cloud cover in order to get a basic calibration done" | owner, 2026-12-17 | rule | no question about weather, sensors or clouds in the flow; defaults on |
| "The "simple" calibration should still be effective. It should make a reasonable attempt to tune the display brightness/contrast first, consider the various room lights, and work out the software tunings" | owner, 2026-12-17 | requirement | one session: display, then lamps, then software, then daylight |
| "Build the COMPLETE end to end in the one PR" | owner, 2026-12-17 | guidance | all seven pieces in #176, simulated meter and lamps where the hardware is not bought yet |

## The whole thing in one picture

```
 Meter Pi (any Node + Camera Module 3)    Central                                          Home Assistant
 ─────────────────────────────────────    ───────                                          ──────────────
 host line state `meter`:                 SetupRun (central/display_setup/run.py)          Galleria reads
   a 24 x 18 grid of linear camera   ──►    1 steady?   reads the grid twice, 20 s apart     `lamp-asks` every 5 s,
   RGB, merged from 3 exposures,            2 display   DDC brightness, contrast, gains      sets each lamp it names,
   with the time it was taken               3 lamps     off, steps, off per lamp   ──────►   restores them all when
                                            4 software  33-knot tone curves, white           the ask ends or expires
 Colorimeter on the meter Pi                5 daylight  the grey card's light, kept
   (Exact colour): `spotread` XYZ    ──►   writes: picture document (correction), the
   on the same state key                    Frame's lighting (measured lux), room lights
                                            (each lamp's response), Found records, run log
 Display Host ◄── picture document: hardware, software, correction (tone, matrix)
 Player: matrix ─ gains ─ encode ─ contrast ─ gamma ─ tone curve ─ dither
```

## Decision

### 1. The picture gains a correction, applied last

`contracts/display_correction.py` `DisplayCorrection` is what software does for what the display's own settings could not fix:

- `tone`: three curves (red, green, blue) of `TONE_KNOTS` = 33 knots each, uniform in the encoded (sRGB) signal, each knot a whole number 0..65535 of the drive value. Knot 0 is 0 (black pinned), each curve never falls, and its last knot is that channel's white: the largest of the three exactly 65535, none under half. So what the display's own gains leave of the white balance rides the curves, and no channel is ever driven past full. Between knots the Player interpolates linearly: the validation found linear on 33 knots within 0.03 % of a smooth spline.
- `matrix`: a 3 x 3 matrix on linear RGB, each row summing to 1 (white is the gains' job), each entry in -1..2. Only Exact colour sets it; otherwise it is the identity.

It rides the picture document (`correction`, schema major 13 of the display line) and the Player's operations (v9). Identity changes nothing, and the Player skips both steps when they are identity.

**Order in the Player** (`player/geometry.py` `display_steps`, the shader's `displayed`): the matrix on the linear signal, then white balance, encode, contrast, gamma, clamp, then the tone curve, then dither. The tone curve is the display's inverse, so it comes after the person's taste (contrast and gamma, the Shadows slider), on the value that should reach the panel. The matrix comes first because it is linear in light; with a non-neutral gamma it does not commute exactly with the taste steps, and for the near-identity matrices a colorimeter finds on real panels (off-diagonals under 0.1) the difference is under the dither step.

Test patterns: BLACK_LEVEL and TARGET_PRE_SOFTWARE stay raw (no correction), the others go through it, so the run measures the bare panel and checks the corrected one.

### 2. Each part says how it was set (Found)

Central keeps, per Display and per part (display settings, signal range, white, tone, shadows, colour, each lamp, daylight), a **Found** record: `how` (by eye, measured, colorimeter, typed, default), `against` (the grey card, the colorimeter, the person, nothing), `spread` (the part's own uncertainty, in its own unit), the run that set it and when. The one-line status on the Picture tab is built from these records alone (`central/display_setup/status.py`), for example "Measured · display needed no correction · 6 lamps learned · daylight learning". A change made by hand in All settings sets that part's record to by eye.

### 3. The meter is a Node's camera, stating what it sees

Any Node with a camera (a spare Pi 5 with Camera Module 3, on a tripod) states a `meter` key on its host line, beside the wired light sensor's key, as the host component already does ([0037](0037-each-layer-states-itself.md): "each hardware device has its own NATS and is responsible for its own API ... Central is a mere consumer"). The value (`contracts/meter.py` `MeterReading`): a 24 x 18 grid of linear camera RGB, each cell the mean of its pixels from the raw Bayer data, merged from three fixed exposures (no auto exposure, no white balance, no processing), in units per second of exposure, with the time it was taken and the camera's model. It is put when any cell moves by more than 0.5 % and at least every 30 s. Central asks nothing of the meter: it reads the newest reading taken after the pattern was presented plus a settle time.

Which cells are the screen is found by the run (white minus black); which cells are the grey card the person shows once, by tapping it on the meter's picture in the console. Colour from camera RGB is the meter's model's matrix (`central/display_setup/meter_colour.py`, IMX708 from the Raspberry Pi tuning file); the validation found the camera alone not accurate enough for colour, so Exact colour adds a colorimeter.

**Exact colour:** a colorimeter (Calibrite Display Pro HL, through ArgyllCMS `spotread`) on the meter Pi states an XYZ reading under the same key. The run measures red, green, blue and white with it and fits the matrix, and keeps the camera's correction for that display model so later camera-only runs on the same model use it.

### 4. Room lights may be driven during a setup run (amends 0028)

0028 decided "Room lights, observed, never driven". That stays true outside a run. **During a setup run** Central asks Home Assistant to set lamps: `contracts/central_api.py` `LAMP_ASKS_KEY` on Central's state bucket holds `LampAsks` (the run, an expiry, each lamp entity with on/off and a brightness percent). Galleria reads it every 5 s with Central's other keys, saves each named lamp's state the first time it sees the run, sets the lamps, and restores every saved state when the ask is gone or past its expiry, so a Central that dies mid-run leaves the room as it was within the expiry (`LAMP_ASK_SECONDS`, 120 s, renewed by every step). Central believes a lamp's state only from Home Assistant's own state report (the room-light path it already has), never from its ask.

Each lamp is learned alone: off, then 25, 50, 75 and 100 %, then off, reading the grey card and the screen showing black (glare) at each. Daylight that drifts during a step is cancelled by the off-on-off bracket (linear in time). The lamp's **table** is its light on the card at each level (not a power law), its colour, and its glare share; the validation put one lamp at 1.5 % at night and, against daylight, 3 % when daylight equals the lamp and 8 % at four times (95th percentile). A lamp whose bracket's spread is past 5 % of its own light is marked "check after dark" and the run measures it again by itself once the sun is 6 degrees below the horizon.

Light adds: any combination is predicted as the sum of the tables. The run ends the lamps with an **additivity check**: two random combinations, measured and predicted; past 3 % the status says so.

What the run writes: each lamp's **response** (its share of full light at each ask level, `contracts/room_light.py` `LampResponse`) on the room light, which the Player uses in place of the linear dimmer; and the measured lux at full on each Frame light of the Frame's lighting. FRAME_LIGHTS_MAX stays 4 for now (see As built): raising it is bound by the display host's lighting and trial buffers and the shader's per-pixel cost, so it waits for the render bench.

### 5. Software corrects only what is left

After the display's own settings, the run measures 17 grey levels and each channel's 17 levels through the Player with the correction at identity, and fits each channel's 33-knot curve so the panel follows the sRGB curve (`central/display_setup/tone.py`: monotone, black and white pinned). If every level is within the measurement's own spread the curve stays identity, and the status says "display needed no correction". White: the display's own gains first (VCP 16, 18, 1A) when it offers them; whatever is left is each curve's last knot. The person's colour temperature (`rgb_multipliers`) stays theirs, a taste on top of a neutral display.

The display's own settings, in order: signal range (black level pattern: Full when the display shows step 1 above black, else Limited), contrast (the highest that keeps the top steps apart in every channel), brightness (the highest that keeps black at the panel's own black, R7: "configured for the maximum lighting scenario"), then gains. Each write is read back (`WriteResult`); a display that offers none of them is left as it is, and software does the rest.

### 6. Daylight is a virtual sun, with a spread

No light sensor is assumed. Every reading the run takes with every lamp off is a daylight sample (the grey card's light and colour, the time, the sun's position from the house's place, and the weather's cloud cover when Home Assistant states a weather entity). `central/display_setup/daylight.py` fits, from samples on clear stretches only (cloud cover under 20 %, or the card's light within 5 % of the clear-sky model over 30 min), a window gain per sun direction bin; the estimate for now is that times the clear-sky ratio the weather implies, with a spread in stops. The validation: about 0.04 stops with two clear days a season apart and the sky known; with no weather data 1.2 stops at the 95th percentile, 0.7 with it.

The run writes daylight as a **modelled** room light reporter: Central states its lux on the room-lights document like a Sensor's reading. The estimate shrinks toward the typical daylight for that hour (in stops: weight = 1 / (1 + (spread / 0.5)^2)), so a wild guess moves the picture little. A real sensor, when one is ever added, replaces the model by the existing measured-light path.

### 7. One session, then All settings

The console's **Set up this display** (slice 1 built the by-eye pass) gains **Start**: with a meter on the network, the run does steps 1 to 6 by itself while the person watches a task list, then asks for Shadows (the gamma slider) and a before and after check, and Done keeps everything (the picture session's Done). Without a meter it is the by-eye pass. **Exact colour** appears when a colorimeter reading exists. **All settings** shows every part with its Found record, and editing one marks it by eye.

## What it gives up, leaves uncovered and defers

- **Camera colour is approximate** until a colorimeter has read that display model once (validation: camera-only ΔE 3 to 6 on saturated colours).
- **The meter is temporary equipment:** a Node on a tripod, removed after the run. Daylight learns only while a meter is out (or from Home Assistant's lux, if one is added later).
- **A lamp Home Assistant cannot dim** is a two-level table (off and on).
- **More than four lights per Frame** came with [0047](0047-a-simpler-look.md): up to 16.
- **The Player's shader change needs render-bench evidence on the Pi** before merge; this environment cannot reach the test Pi.
- **Not chosen:** a meter reached over HTTP (0037 makes each device state itself on its bus); a power-law dimmer (the validation found tables twice as accurate); a cloud-cover question in the flow (the owner's rule).

## Slices

All in #176, per the owner.

| Slice | Holds |
|---|---|
| 1 | The by-eye Set up pass on the Picture tab (console) |
| 2 | `DisplayCorrection` in the picture document and the Player's operations; the shader and its scalar reference |
| 3 | The meter: `MeterReading` on the host line, the camera's merge on the Pi, the simulated meter |
| 4 | The setup run: steadiness, display settings, tone and white, Found records, the run log |
| 5 | Lamps: `LampAsks`, Galleria's executor and restore, lamp tables, the additivity check, the after-dark re-check, `LampResponse` |
| 6 | Daylight: the virtual sun, clear stretches, weather, spread and shrink, the modelled reporter |
| 7 | Exact colour: the colorimeter reading, the matrix fit, the per-model camera correction |

## As built (#176)

Where the build differs from the decision above, and what it leaves for the bench:

| Area | As built |
|---|---|
| Run host | A run is a thread in Central's web process (`central/infra/display_setup_ports.py` `DisplaySetupRunner`) over the pure `central/display_setup` package and its ports (Picture, Meter, Lamps, Sky, Clock). One open run per Display (a partial unique index). A restart fails any run left open (`fail_orphans`), and Galleria puts the lamps back when the ask expires. |
| Storage | Migration 143: `displays.correction`, `display_setup_runs` (steps, result, the card's cells, the lamp ask), `display_found`, `lamp_tables`, `daylight_samples`, `camera_corrections`. The house's facts (lamp tables, daylight samples, the camera correction, the lamp and daylight Found records) are kept when the measured steps end; the Display's own records only at Keep (the person's Done). |
| Routes | `GET /v1/operator/frames/{id}/display-setup`; `POST …/display-setup/runs`, `…/runs/{id}/stop`, `/keep`, `/revert`; `POST …/display-setup/by-eye`; `POST /picture-sessions/{id}/correction-edits`. |
| Lamp responses | Kept in `lamp_tables`; the room-lights document applies each light's response to its stated dimmer level (`central/room_light/policy.py` `entry_of`), so every Player gets the measured share. One extra small read per room-light report. |
| Daylight | A modelled Sensor (source `daylight-model`, address the Frame's id) on the room-lights document, recorded every 5 min by the scheduler step `daylight-model` with the shrunk estimate. No weather source is wired yet: the cloud cover is always unknown, so the estimate carries the wider spread (1.2 stops at the 95th percentile) and shrinks more. |
| After dark | A lamp whose bracket is too noisy is marked "check after dark" in its Found record and the status; the person runs setup again after dark. The automatic re-check at sun -6 degrees is not built. |
| All settings | The existing Picture sections stay the place to change each part by hand; a hand change through the by-eye pass records the parts it touched as by eye. A per-part Found view is not built. |
| FRAME_LIGHTS_MAX | Stays 4 (the display host's 1536-byte lighting and 4096-byte trial buffers, and the shader cost). Raising it is a follow-up that needs the render bench. Raised to 16 by [0047](0047-a-simpler-look.md). |
| Simulated hardware | `central/display_setup/simulated.py` (a panel, a meter, lamps and a sky) drives the run end to end in the tests. |

Not proven here (bench): the Player's shader change on the Pi (render bench), the camera stack (Picamera2) in the Node image, the IMX708 colour constants against a colorimeter, `spotread` with the Display Pro HL, a whole run against a real display and Home Assistant.
