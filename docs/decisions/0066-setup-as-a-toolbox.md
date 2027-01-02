<!-- page-kind: decision -->
# 0066 — A Frame's setup as a toolbox, its words in one file

**Date:** 2027-01-01 · **Page kind:** decision · **Status:** built. **Layer:** module (the tools, what is data and what is code). **Builds on and amends:** [0048](0048-setup-by-eye.md) §2 (skipping Greys), §4 (when the glass is taken as shiny), §5 (the parts and their asks, replaced), §6 (a TV that changes its own light).

**Decision owner:** the owner, who said "Yes" (2027-01-01, guidance) to building [A toolbox, with the TV first](https://claude.ai/artifact/PbtNwwEaxkociEQFz8drok).

## The owner's words

The current list, with each one's check, is [setup requirements](../setup-requirements.md); it wins over this table.

| Words (2027-01-01, guidance) | Taken as |
|---|---|
| "look at the Disney wow calibration dvd for prior art. It provided a set of tools that could be chosen at random at any time." | every part is a tool that opens at any time |
| "does it make sense to model calibration tools/screens as data rather than code" | words, TV names, the checklist, sample pictures and the order are data; what an answer leads to is code |
| setting the TV up "needs to precede any software adjustments" | the TV's tools come first, in the list and on the first evening |
| "All of these calibration pages need to show some visual map in the browser of "this is what the screen should look like"" | every step with a test picture has one that is right, and one that is not where there is something to judge |
| of a setup that ended after one answer: "It didn't even ask me to adjust anything" | no answer ends the setup |

## Decision

### 1. Tools

`central/frame_setup/tools.py` lists them in three groups: **The TV** (its settings, Does it hold?, Black, Fine detail, Contrast and color, Brightness against paper), **Photo Wall** (Greys, Tonight's room, Each lamp, Daylight, Shadows), **Look and check** (See the difference, Look from your seat, Something changed). A tool that works better after another offers that one first, with "Do this anyway". Only the dark or daylight can make one unavailable. **First evening** is a path through the same tools.

How each tool stands is worked out from the matches kept (`facts.py`), never from a list of which tool rests on which: a match made in a display state that no card match ties to today's is out of date, and its line says what brings it back. Old values stay in use until then.

| What changed | What is asked again |
|---|---|
| Brightness | one card match (Tonight's room); every lamp follows |
| The TV's mode or input ("Something changed") | its list, its looks and Greys, then one card match |
| A setting every look rests on (the list, Does it hold?) | its looks and Greys, then one card match |
| A setting that moves its greys (contrast, color, sharpness, shadow detail, the signal range) | Greys, and one card match where its light may have moved too |
| One lamp | that lamp and tonight's room |
| The card or the seat | tonight's room |

### 2. Answers that used to stop

- **Fine detail, twice patchy:** kept as seen; Greys is skipped and its curve worked out from the lamps (0048 §2). A later look that finds the band even brings Greys back.
- **The TV changes its own light:** the matches count and say they may drift. They used to stop counting.
- **"Can't tell":** the setting stays as it was, and the setup goes on. At Black that is the signal range the display had.
- **A fault that stays** is named as the TV's limit in the list, never as done. A match the screen could not reach, or one kept as "Close enough", does not say that white matches paper.
- **The glass** is taken as shiny when a lamp is seen in it ("Look from your seat"), no longer when blacks glow: that is the TV's own light, which Brightness lowers.

### 3. The TV's tools: one picture for each setting, which nothing adjusts

Amended 2027-01-01. The first version drew Brightness in the lamps' color, dimmed by Photo Wall, and broke [D2](../setup-requirements.md#the-display): "the display hardware calibrations should run without any software adjustments".

**One place draws them.** `central/frame_setup/reference.py` is told the step and the screen's size, and nothing else: no lamp, match, correction or answer can reach a TV picture. Every color is a whole 8-bit code, which the Player puts out as it is. Tests hold both halves: every step of every TV tool, and every one of their boxes through the Pi's reference arithmetic with all of Photo Wall's settings far from neutral. The shader is held to the same for every whole 8-bit code in each channel; a fine pattern's pixels go through the reference arithmetic alone.

| Tool | Picture | The person decides | The setting, turned with the picture up | Row |
|---|---|---|---|---|
| The TV's settings | grey steps, nothing to judge | is each line of the list set | only the settings no still picture can judge; each says why | D3 |
| Does it hold? | the grey of Brightness in a ring round the card, the rest black, then white, every 8 s | does the ring drift? | what lets the TV change its light, turned off while the ring is up | H1 |
| Black | sixteen dark squares, the first row codes 1 to 8 | any square in the first row? | the HDMI signal range, which Photo Wall tries; it is the one thing of Photo Wall's a TV tool may set | H4, H5 |
| Fine detail | single-pixel patterns; thin black lines | patches? a glow along the line? | picture size, sharpness, noise reduction, when a fault shows | H3 |
| Contrast and color | six faint squares in white, red, green and blue | four or more in each? | contrast, color, when a fault shows | H6 |
| Brightness, against paper | one warm grey, a third of full light, round the card | equally light, every evening lamp on | the TV's own light; then the dark squares again, with the HDMI black level and shadow detail; then whether it holds at this light | H1, H5, H7, H8 |

**Why a third.** Warm lamps cost a display much of its light: at 2700 K its white keeps 54 %. A third leaves 1.6 times paper there and 1.35 times at 2200 K, so a person who is 25 % out still has enough; more would only lift black.

**The match moved to Tonight's room.** Brightness opens a display state and ties it to nothing. Tonight's room then matches with the lamps Photo Wall knows, if an unmatched one is on, and then the room as it is. Photo Wall's own contrast, gamma and colour temperature go back to neutral with that first match, not before. "First match" is whatever tool makes it.

**Each setting is turned in one place.** A line of the checklist has a fault a picture shows, or the reason none can; the file's check refuses both and neither. The first kind is asked for only by the tool that has that picture up, the second only by the list. So no setting is turned over another's picture.

**What is said of the list is kept as it is said** (`frame_setup_said`, one row a Frame and display, migration 177), not with the button alone: going through a TV's menus takes minutes, and a page that closed lost it all. The button still hands the list in, and only that marks the settings gone through. Any phone that has the list open shows it within a second or two, and carries on from there.

**What every look rests on comes first.** Turning off what dims the picture changes blacks, whites and light, so Does it hold? follows the list, before any look is taken. Brightness asks it again at the light it set, because a TV may dim at one light and not at another.

**A setting gone through is marked at once,** and "No, it was all set" takes the mark back: who stops at that question is not told that all is as it was. Who stops with the remote in hand, before pressing "Look again", is not noticed.

**A fault is turned for once.** If it is still there at the second look it is kept as seen and the setup goes on. A signal range that Black tries belongs to the tool while it is open: the display's own changes only when Black is answered, and a page that goes away changes nothing.

**Against the [requirements](../setup-requirements.md), not met yet:** H2 is a sentence ("once more tomorrow"), not a state the list keeps. H5's one-notch check of black is not asked. H10 and H11 can't be seen: the list says so. S1's check by two looks is not built.

### 4. By eye, on a photo

Shadows and See the difference move the result by small steps (`TRIM_KELVIN`, and gamma by `TRIM_GAMMA`). A step is kept as a `trim` row like any match, applied last; a value typed by hand before it keeps its place, moved by the same step; one typed after it ends that step. A step that a limit would cut short is not taken. "Show before" sends the picture as the TV makes it, and stores nothing.

### 5. The setup file

`central/frame_setup/setup.json`, read by `setup_file.py`: a number that goes up with every change; each step's words, buttons and sample pictures; what each make of TV calls a control; the checklist; what each ending means; the paths.

| Data | Code |
|---|---|
| What a step, a button and an ending say | Which steps, answers and endings exist, and which tool an ending leads to |
| Names and menu paths by make of TV | What each answer leads to |
| Which parts of a test picture a sample shades | The test pictures, drawn on the phone from the same places as on the Frame (`samples.py`) |
| The checklist, and which fault each line can cause | The arithmetic, and what a change affects |

Each entry is checked by itself (every answer has a button, every slot can be filled, every test picture has a right sample, a path starts with the TV). The tests refuse a built-in file that fails. Each match records the tool, Central's version and the file's number. The Pi never sees the file.

## What it gives up, leaves uncovered and defers

- **The compiler no longer proves that a step has words;** the checks above do. A file can pass them and read badly.
- **A newer file without a release** is the next change. Until then the file ships inside Central.
- **Shadows and See the difference use the photo that is showing,** not pictures chosen for the purpose: a Scene with no dark photo tells little.
- **Sample pictures exaggerate.** A phone can't show a 1 % step; they show the shape of a fault, never its size.
- **English only.**
- **No picture can judge** the input type, Game Mode, the picture mode, Eye Comfort, energy saving, motion, color tone or color space; gamma is left to Greys.
- **The warm grey is not every lamp's color.** At 2200 K it looks paler than the paper, and the person is told to compare light only. Whether people can is not known.
- **Seen only with a pretend Frame.** On a real TV: NOT RUN.

## Alternatives not taken

| Alternative | Why not |
|---|---|
| Steps and branches in the file too | tried in a draft: 9 of 11 tools still needed code, and each missing case wanted another rule in the file |
| A list of which tool makes which out of date | one room match would have marked every lamp; the working out already knows |
| A question about the exact TV model | the names by make, and "Not on my TV", do without it |
