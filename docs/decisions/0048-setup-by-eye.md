<!-- page-kind: decision -->
# 0048 — Setting up a Frame by eye: matches kept as seen, values worked out

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** built. **Layer:** system and module (what is stored, what a Pi is sent, who works out what). **Builds on:** [0041](0041-display-setup.md) (the correction, lamp asks, Found), [0047](0047-a-simpler-look.md) (the look), [0028](0028-room-light.md), [0024](0024-display-tuning.md) (test patterns). **Amends:** 0041 §1 (the Player's starting curve), §4 (how lamps are handed back), §7 (the by-eye pass, replaced); 0024 (which pictures a test pattern can be).

**Amended 2027-01-01** by [0066](0066-setup-as-a-toolbox.md): the parts are tools that open at any time, the TV's first; no answer ends the setup; a TV that changes its own light no longer stops matches from counting. Where the two differ, 0066 stands.

**Decision owner:** the owner. The method (what a person does, in what order, against what) is settled on [Setting up a Frame by eye](https://claude.ai/artifact/5QpjZbneiyeiMrJc81dFrE). This page is the layer under it, all of it design choices.

## The owner's words

The current list, with each one's check, is [setup requirements](../setup-requirements.md); it wins over this table.

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "there should be a simple way for some to calibrate by eye and get 90+% of the quality goals" | owner, 2026-12-29 | guidance | one guided setup, no number typed |
| "Every light has a different effect on the canvas, so we can't tune to just one light" | owner, 2026-12-31 | guidance | each light matched alone |
| "The calibration also needs to properly guide my through the display calibration and software calibration, effectively" | owner, 2026-12-31 | guidance | the display's own menu first, then what software corrects |
| picked "Build the whole flow", not a trial first | owner, 2026-12-31 | guidance | the flow's own checks find out what this TV does, and stop rather than keep wrong numbers |
| picked "Yes, evenings first" | owner, 2026-12-31 | guidance | no light sensor; the daylight guess leans dull; only a card match by day raises it |
| the rules in 0041's table (never display to display, nothing printed, plain arithmetic, the display first, no question about the sky) | owner, 2026-12-16 and 17 | rules | unchanged |

## The whole thing in one picture

```
 console (a thin page)          Central                                              the Pi
 ─────────────────────          ───────                                              ──────
 GET  …/setup        ◄──  SetupView: the list, and the live sitting's one ask
 POST …/setup/answer ──►  sitting (one row a Frame, a 10 min lease)
                            flow.answered(sitting, answer, house) ──► next ask
                              │ drawing ───────────► picture document ─────────────►  Player draws the boxes
                              │ lamp asks ─────────► Galleria (0041 §4)               as given, raw
                              └ kept match ──► setup_matches (append, withdraw)
                                                 │
                                 work_out(matches, house) ─► the values' own owners:
                                   the Display: correction, matched light
                                   the Frame: its lights ──────────────────────────►  the look (0047)
                                   the house: a lamp's dimming
```

## Decision

### 1. A match is a fact; everything else is worked out from it

`setup_matches` is append-only: one row is what a person saw. A row is never edited; Undo and Again withdraw it (`withdrawn_at`, `withdrawn_by`). `central/frame_setup/work_out.py` turns the standing rows into values, always from all of them, and writes them to the owners those values already have. No value has a second home.

| A row holds | |
|---|---|
| `kind` | card matches: `light`, `rest`, `room`, `together`, `daylight`, `anchor` (after the display's settings changed); looks at the screen alone: `plainest`, `black`, `own-light`, `white`, `greys`, `steady` (does it still match); answers: `reaches` (which lights reach the Frame), `print` (the paper, and what looked off); `state`, which opens a display state; `typed`, a value changed by hand |
| who, when, `frame_id`, `display_id`, `display_state` | the state counts up when the person says the display's own settings changed; a match is read through the curve of its own state. The first state's row freezes the matched light and the panel's black as they were, so working out never reads a value it wrote |
| `seen` (JSON, one typed model per kind) | the drive value that matched at each card (three 16-bit numbers), how close, the lights on with stated level and colour, the sun's place, where the card hung |

The drive value is what the panel was sent, before any correction, so redoing Greys reworks every light and re-matches none.

### 2. The display's curve

- **Starting curve:** the Player encodes with a plain power, `DISPLAY_GAMMA` 2.2 (`contracts/display_curve.py`), where it encoded with sRGB's curve (a paper profile's table keeps sRGB). A film-mode TV follows a power curve; against one the sRGB start drew light at 2 % of white 21 % too dark. Every pattern that goes through Photo Wall's steps is decoded with the same curve, so an identity correction still sends a pattern's own codes. 0041's metered fit aims at it too. **Photos change:** parts darker than 10 % of white get lighter (8 % at 5 % of white, 27 % at 2 %). A stored correction was fitted to the old curve, so the migration clears it; none could have reached a Player (§3).
- **Greys** fits two numbers: light(d) = ((d + b) / (1 + b))^g with its value at 0 taken off and full kept at 1 (BT.1886's form; b = 0 is a plain power). The correction's 33 knots are that curve's inverse applied to the starting curve.
- **The plainest picture is asked twice at most each time it is reached:** patches that still differ bring advice on what else to switch off and one more look; differing again is kept as seen and the part goes on by the fallback below. So one answer given again and again always leads on, except a grey square's Darker, which goes on towards black until Gone or Lighter is pressed (amended 2027-01-01: the plainest picture used to be asked for ever).
- **Fallback:** when the TV does not show fine patterns truly, Greys is skipped (in every part: no glance, no squares, until the plainest picture is found) and g is solved from lights matched alone and then together (their light must add up). The first together match sets it and the last one checks it; with only one, the page says it was not checked.

### 3. One new test picture: a drawing

`TestPattern.DRAWING` carries a `Drawing` (`contracts/drawing.py`): at most 32 boxes, each a list of eight whole numbers, in whole screen pixels as the screen hangs, each one flat drive value (16 bits a channel, dithered) or a fine pattern of two 8-bit values (`rows` and `checker` half lit, made two ways; `quarter` one pixel in four); black everywhere else. It is raw: no correction, no light, no mat. It may draw outside the picture, because cards hang in the strips beside it (every other pattern stays inside the opening).

Central composes every setup picture from it (`central/frame_setup/drawings.py`, and `reference.py` for the TV's own settings), so a new screen is Central's change alone and the Pi holds no setup knowledge. Paper beside a card is a flat box: Central works out its value; the Pi's light maps are not involved.

Operations grow to 3,500 bytes in Python and in both C programs (a Wayland message holds 4,096). The C programs were left at 1,024 when 0041 raised Python's cap to 2,048, so a real correction could never have reached a Player: fixed here, with a test that reads all three.

### 4. What a Pi is sent besides

| Fact | Owner | Wire | Default |
|---|---|---|---|
| `tint`: a light's colour here against the colour it states, three gains; the Player scales the tinted colour back to luminance 1 | the Frame's light | `FrameLight.tint` | none |
| `glass`: the share of the room's light the screen's surface throws back | the Display | `DisplayLight.glass`, 0..0.05 | 0; 0.015 once the person says blacks glow (`print`) |

The Player takes the glass off the paper's reflectance, white and ink alike, so the light the surface adds makes the sum right; a matching lamp's strength is read back with the same term.

The display line's schema major goes to 14. **Every Pi first, then Central:** an old Pi refuses the whole lighting of a Frame. Between the two a new Pi refuses the old Central's picture document and draws with neutral picture settings.

### 5. The sitting

A sitting is one part of the setup under way at one Frame: `frame_setup_sittings`, one row a Frame, holding the part, the current ask, its pad's state, the drawing, the lamps it holds, a sequence and a lease as long as a test picture's (`TEST_PATTERN_SECONDS`, 10 min), renewed by each answer and by the open page, so a locked phone or a trip through the TV's menu costs nothing. `central/frame_setup/flow.py` is a pure state machine: `opened(part, house)` and `answered(sitting, answer, house)` return the next sitting and the matches to keep. The console draws the ask it is given and posts the answer with the sequence it saw.

- **A lapsed lease** takes the drawing off and hands the lamps back. Nothing is lost: what was matched is kept, and the next opening asks for the first thing not matched.
- **A part that ended says how.** Its row stays, its lease over, until the next opening replaces it (`ended`, migration 177): the tool's own ending, `stopped`, `left` (the page was left, by the page's own word) or `display-gone`; a lease that ran out with no word is `silent`. For a day the list, and a page that still followed the tool, say when one closed with nobody's Stop, and why. Only the last ending of a Frame is kept, and a page that is closed outright sends no word, so it reads as `silent` after the lease.
- **The drawing and the lamp asks end with the lease**, each on its own device's clock; a renewal asks both again. One holder of the lamps in the house at a time (`lamps_busy`), a metered run included, and so is a match made by the lamps as they are.
- **A lamp that changes under a match begins it again.** Where the lamps are left as they are (Tonight's room, daylight, and the room again after Each lamp), the lamps at the match's first answer are kept with the sitting. An answer given after one went on or off, or moved its level by more than 3% of full or its colour by more than .01 in u'v' (about 250 K at 2700 K), is not taken: the match starts over and says what the lamp did ("Sofa lamp went from 80 % to 30 %"). A match seen under two lights would be stored as if it were seen under the last. It covers only what the lights state, and when they state it: a lamp colored behind Photo Wall's back, or one Home Assistant reports after the last answer, is not noticed. Daylight is no lamp: it never stands still.
- **That can be turned off** (the owner, 2027-01-01: "it would be desirable for a user to have the option to disable this auto restart and 'don't care' about the changes"). Where the step says what changed, **Carry on where I was** puts the match back to the ask it was at, with everything answered so far, and from then on no lamp begins a match again at this Frame. The choice is kept per Frame (`frame_setup_choices`, migration 176) and changed back in the list of tools. The word and the way back stay until the new match's pad ends, since a pad is pressed without looking. A match that carries on does not ask again what was settled, but its pad, if still open, closes in anew from where it stands (its turns in the old light do not count), so it ends by the light it is kept under. The cost: what was settled before the lamp changed (the brightness, when it changed at the color question; the cards matched first) stays as it was seen in the old light, and the match is then kept as a rough one. A lamp that never stops changing keeps the pad from ending by itself; **Close enough** ends it.
- **A lamp that does not follow** within 30 s is named, with three ways on: I switched it · Skip it · They go together (one switch: matched as one, the split a guess that says so). Galleria sets a `switch` through its own domain.
- **One live editor:** a sitting and a picture session or Position trial at the same Frame refuse each other (`setup_open`, `session_open`, `trial_open`).
- **Not in the history of what was sent:** a sitting's pictures are not recorded there; what it keeps is, as `kept-set-up`, on Position's and the picture's history.
- **The page** (console: `domain/frame-setup/`): the list stands on Frame › Overview; while a step is followed it is alone on the tab and dark, whatever the console's colours, so the phone lights neither the card nor the eyes. Leaving the tab stops the part, so the photos and the lamps come back.
- **Buttons wait for the Frame:** the view's `shown` is true once the Pi's report presents this drawing and Home Assistant states every asked lamp. The console enables its buttons and plays its sound on that. After a hand-back it waits for the lamps to state what they were, their level too, 30 s at most.

| Part | Asks, in order |
|---|---|
| `display` | (Photo Wall's contrast, gamma and colour temperature go back to neutral, and the page says so) plainest picture · black · its own light · the greys glance |
| `room` | which lights reach it · hang card 1 · pad · colour · does it still match (once per display state, so after a `changed` match too) |
| `greys` | up to four squares · cross-check · do they all vanish |
| `lights` | cards 2 and 3 · everything off · then for each light: where is it · pad at card 1 · same/brighter at 2 and 3 (a short pad when not) · colour (first of its kind) · its low level (once a kind of bulb: the others of the kind take it) · next; together after the third and the last · your room again |
| `print` | paper · does it look like a print · what is off |
| `white`, `daylight`, `deeper`, `check`, `changed` | one short pass each. `changed` by day keeps the new state and says to match the card after dark (`match-tonight`); until then the state is not tied to the one before, and any part opened after dark makes that match first |

A **kind of bulb** is what Home Assistant says of it: its domain, and that it states its own colour, or the colour typed for it, or the Sensor that states it.

**The pad** (`pad.py`): 40 % steps, halving at each turn to 5 %; ends after two turns at the smallest step and keeps their geometric middle, or at the screen's own black when the card is darker still; rough when it took more than 17 presses. Starts at 0.4 of the expected value; the daylight one at full white.

### 6. Working out

With m the state's matched light, c(d) its curve, B the panel's black, g the glass, a card match says the light on the card is E = m × (B + (1 − B) c(d)) / (1 − g / 0.9), a channel each.

| Value | From |
|---|---|
| **a light's strength** at the Frame's centre, at full | its own match at card 1, less the rest |
| **its fall** | cards 1 to 3 and the tapped direction: the gentlest close light that fits (least squares on the logs, a penalty on nearness). All within 8 %: a far light from that direction, or a wash when across the room |
| **its tint** | its own colour answer; else its kind of bulb's; else the middle of the Frame's (the only one, while there is one) |
| **its dimming** | its two levels: share = level^p through the lower match; one fact of the house for each kind of bulb, the newest finding at any Frame; kept in `lamp_dimming`, one row a lamp, and read after a metered table (0041's `lamp_tables`). When it changes, every Frame set up by eye is worked out again |
| **lights not matched** | the room match less the matched lights and the rest, never below nothing, shared by stated level |
| **m after a display change** | the anchor match: m = the known light / the share seen |
| **daylight** | card matches by day, read as samples beside 0041's (`daylight_samples`), never copied; today's moves with the sun until sunset (one made under 10° is raised only by what the sky gains above that); before the first one a guess that leans dull (0.5 of a typical window). It becomes one of the Frame's lights once the room is matched: a Sensor the house works out from the sun, not one anybody installs |

What a screen shows as paper, and what a match says of a light, use the arithmetic the Player draws with: `contracts/light_physics.py` is its one home.

**A number set by hand wins until a newer match.** Position's Save and the picture's Done append a `typed` row naming what they changed (a Restore is one too); working out leaves that value alone until a match newer than the row.

**What a failed check does.** `steady: no` (the TV dims dark pictures): the card matches of that display state stop counting, so the values go back to what they were before them, and matching stops. Lights together more than 10 % off their sum: no value changes, since each light alone is still right; the page names the greys. A newer check of the same kind replaces the older one.

### 7. The hold

"Just for now": the whole picture a quarter stop brighter or dimmer (at most two steps), or a step warmer or cooler, until the next sunrise or sunset. `frame_holds`, one row a Frame, applied where the picture document is composed (matched light and colour temperature), never stored in a setting; whether the Pi presents a kept picture is judged against the composed one. The document source wakes at a hold's end and at a sitting's. (Since [0060](0060-picture-settings-live-on-the-pi.md) the Pi keeps the hold and its end too, and ends it itself.) A hold never applies while the picture is being edited, and opening a sitting ends it: both judge the picture as set up.

### 8. Lamps go back to what drove them

Galleria restores its snapshot, then tells Adaptive Lighting, when that integration is there, that each light it touched and that was not already manual is no longer manual (`adaptive_lighting.set_manual_control`, `manual_control: false`). Its switches name their lights only when "include config in attributes" is on; when one does not, every light touched is handed back. Before, its own restore read as a person's change and the lamp stayed at that level.

## What it gives up, leaves uncovered and defers

- **Photo Wall's contrast, gamma and colour temperature are reset** by the display part: matches are raw, photos pass through those three, and contrast at 110 % alone draws 2 % of white 38 % too dark. The picture's history can restore them.
- **Nothing here was seen on a wall.** Two TV behaviours decide whether it works (fine patterns shown truly; dark pictures not dimmed); the flow asks about both and stops.
- **The display's settings can change unseen.** Only the person or a failed check says so.
- **A lamp's lowest evening level is a guess** (25 %, or its level when the sitting began if lower than 40 %), shown and not yet changeable. Adaptive Lighting's own floor is not read.
- **At most 16 lights a Frame:** with more, daylight and the fixed light stay, then the brightest.
- **The 5 s lamp read:** Galleria polls Central's asks, so a lamp change can take 5 s and more.
- **Without Home Assistant** the person switches lamps; the page says which, and `shown` needs the picture alone.
- **Cloud cover, a light that makes a small pool** stay for later.

## Alternatives not taken

| Alternative | Why not |
|---|---|
| Keep one strength per light | redoing Greys would spoil every one of them (6 to 59 % off) |
| A pattern per screen in the Player | ten new shapes and codes on the Pi, and a Pi release for each wording of a screen |
| Drive the pass through the picture session and Position's trial | two leases and two Dones around one sitting; each match is kept when made, which neither does |
| Keep the flow's state in the console | a locked phone loses the pass; the rules could not be tested without a browser |
