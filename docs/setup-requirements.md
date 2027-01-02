<!-- page-kind: knowledge -->
# What setting up a Frame must do

The one home of what setting a Frame up must achieve: the display's own settings, what Hearth corrects after that, and the match to the room's light. **Read it before you change a setup step, a test picture, or how a picture is corrected, and check the change against it row by row.** The records [0041](decisions/0041-display-setup.md), [0048](decisions/0048-setup-by-eye.md) and [0066](decisions/0066-setup-as-a-toolbox.md) say how each is met today. Where a record and this page differ, this page wins, and the record has a fault to report.

| Part | What it holds | Whose words |
|---|---|---|
| [1. The owner's rules](#1-the-owners-rules) | how a setup must work | his, quoted, with dates |
| [2. What a good result is](#2-what-a-good-result-is) | what is true of the display, the picture and the evening when a setup went well, each with a pass and a fail | a panel's proposal. **Proposed**, until he agrees to a row (so far: S1's limits) |
| [3. What no setup can fix](#3-what-no-setup-can-fix) | what nobody may be told to fix, or test against | the panel's |

His words are the requirements. Part 2 is how we tell they are met: a **proposed** row that fails is a finding to report; an **agreed** one blocks, and one he agreed to as guidance stays open to better evidence. Where a rule of part 1 points to a proposed row, the rule is his and the number is not.

## 1. The owner's rules

**Must**: he put it as something that has to hold. **Guidance**: his direction, open to better evidence. The last column is ours.

### The display

| # | The owner's words | Kind | How to check it |
|---|---|---|---|
| D1 | "the display should be calibrated first, before any software calibrations are applied" (2026-12-16); hardware calibration "needs to precede any software adjustments" (2027-01-01) | Must | Every display tool comes before every Hearth tool on the guided path (a tool opened by itself may come earlier: P7). A display setting changed later marks every match made before it. Test: the path's order, and the marks. |
| D2 | "the display hardware calibrations should run without any software adjustments. I can't tweak the brightness and black levels if the picture drawn to the screen is being manipulated by software adjustments" (2027-01-01) | Must | At every step of a display tool, the pixels the Pi puts out are the reference picture's own codes, whatever the picture settings, correction, paper, mat and lights are. One exception, which belongs to the display: the HDMI signal range, tried only in the tool that sets it. Test: on the pixels (`tests/test_frame_setup_reference.py`, `tests/native_fit_pass_harness.py`). The range is checked at the HDMI connector, since it is applied after the pixels. |
| D3 | "The TVs menu settings cannot be set in a vacuum — they must be tuned against some reference imagery that the player draws on the screen" (2027-01-01) | Must | Every display setting the setup names is listed with the reference picture that judges it, and that picture is up while the setting is being changed. The picture looks plainly different when that setting is wrong. A setting no picture can judge says so, and why. Test: the list has no blank, and each picture tells a simulated wrong display from a right one. |
| D4 | "a high quality display hopefully doesnt need any software calibrations" (2026-12-16) | Guidance | A display already right (power 2.2, neutral white) gets no correction *of the display*; it is still matched to the room. Row [S7](#the-picture-after-hearths-adjustments). |
| D5 | On full brightness: "Won't that wash out blacks and make whites brighter than paper?" (2027-01-01) | Guidance | His question is about the result: rows [H7 and H8](#the-display-by-its-own-settings). |

### References and arithmetic

| # | The owner's words | Kind | How to check it |
|---|---|---|---|
| A1 | "I don't like the idea of "matching displays to displays". That will just accumulate error" (2026-12-16) | Must | Each step names its reference: paper, a meter, or a picture judged against itself. A picture against itself can't show overall light, slow dimming or the color of white. Review. |
| A2 | "any proposal cannot rely on me printing reference materials" (2026-12-16) | Must | The only thing a person is asked to bring is plain white paper, folded to at least four layers (one sheet lets the dark screen show through), and something to hold it up, such as tape that lifts off: nobody can hold it, sit in the seat and use the remote. Review of the steps' words. |
| A3 | "any automated calibration must use pure math and avoid LLM inference so that it can reliably run on Central or a node" (2026-12-16) | Must | Nothing the setup's arithmetic calls, in any folder, uses a model. Test: its imports. |

### The room's light

| # | The owner's words | Kind | How to check it |
|---|---|---|---|
| L1 | "a half dozen different lights (including windows) that might be in various configurations" (2026-12-16) | Must | No mix needs a match of its own. Rows [S2 and S10](#the-picture-after-hearths-adjustments). |
| L2 | "Every light has a different effect on the canvas, so we can't tune to just one light" (2026-12-31) | Guidance | Each lamp alone meets row [S1](#the-picture-after-hearths-adjustments). |
| L3 | "Assume that there is no light sensor at all. The calibration needs to be strong enough to configure on missing/bad data" (2026-12-17) | Must | Every step works with no sensor. Missing, late, stuck and wild reports: row [S9](#the-picture-after-hearths-adjustments). |
| L4 | "I shouldn't have to think about cloud cover in order to get a basic calibration done" (2026-12-17) | Must | No step asks about weather or sky. The price is row [S10](#the-picture-after-hearths-adjustments). |

### The person

| # | The owner's words | Kind | How to check it |
|---|---|---|---|
| P1 | "there should be a simple way for some to calibrate by eye and get 90+% of the quality goals" (2026-12-29) | Guidance | [What "90 %" is taken to mean](#what-90--is-taken-to-mean), proposed. |
| P2 | "both simple to use and optionally powerful"; of the questions he was asked: "this is an annoying amount" (2026-12-17) | Guidance | No step asks what Hearth can find out. Each further tool is optional. Row [U3](#the-person-at-the-display). |
| P3 | "The "simple" calibration should still be effective. It should make a reasonable attempt to tune the display brightness/contrast first, consider the various room lights, and work out the software tunings" (2026-12-17) | Must | The guided path alone, with no further tool, meets the rows of part 2 that an eye can check. |
| P4 | "properly guide [me] through the display calibration and software calibration, effectively" (2026-12-31) | Guidance | At each step a first-time reader can say what to look at, from where, which control, what right looks like, when to stop, and what to do if they can't. A control is named by what it does to the picture, and the maker's name for it is help: "Brightness" is the light behind the picture on one make and the black level on another. Review. |
| P5 | "All of these calibration pages need to show some visual map in the browser of "this is what the screen should look like" and maybe a "here's what a badly calibrated display might show instead"" (2027-01-01) | Must | Every step with something to judge has a right picture, and a wrong one. A phone shows a pattern or which squares vanish, never the right brightness or color. Test: the setup file's check. |
| P6 | Of a setup that ended early: "It didn't even ask me to adjust anything" (2027-01-01) | Guidance | No answer ends the setup before something could be adjusted, and no question is asked more than twice. Test: every answer at every step. |
| P7 | "It provided a set of tools that could be chosen at random at any time" (2027-01-01, of a calibration disc) | Guidance | Every tool opens by itself. |
| P8 | Of fetching the setup's words from a code host: "a new self-update mechanism that I don't like" (2027-01-01) | Guidance | Changes come only with a release. |
| P9 | Of a match that starts again when a lamp changes: "does [it] report that it restarted and why? That could get very annoying, and it would be desirable for a user to have the option to disable this auto restart and "don't care" about the changes" (2027-01-01) | Guidance | The step says which lamp changed and how, where it is seen, and stays until the new match is made. One press goes back to where the match was and stops the restarts on this Frame; the list of tools undoes that. A match that carried on still ends by the light it is kept under (S1), or is kept as a rough one; what it costs stands beside the button. |

## 2. What a good result is

**Where it comes from.** The owner asked that this page "hold requirements for what makes a good display hardware config and what good software adjustments should achieve", to "form the basis of future verification of the process" (2027-01-01). Five reviewers proposed these rows and attacked each other's: a display engineer, a vision scientist, a lighting expert, a print expert and a first-time user's advocate. They were Claude reviewers working from published sources. **No person and no display was tested.** All rows are **proposed**, but for S1's limits, which he agreed to.

The owner need only judge five things: how bright the display is set (H7 with H8), how close to paper counts (S1: **agreed**), lamps never matched together (S2), daylight (S10), and the time and questions it takes (U3). The other rows are tests that serve these.

**One fault, one owner.** A fault that stays the same when the lamps change is the display's: fix it with the display's own settings, and only what is left with a correction. What changes with the lamps belongs to the match to the room, and never hides a fault of the display. The photo is never "improved".

**Words used.** *Paper*: a plain white sheet folded to at least four layers, touching the picture at its middle unless a row says otherwise, in the same light, seen from the usual seat; for these checks the picture's own paper is set to match that sheet. *Code*: one of a display's 256 drive levels, 0 black and 255 white. *Power*: how steeply light rises with the code (2.2 is usual). *u'v'*: a distance between two colors; about .001 is just visible side by side. *D65*: daylight white.

**Three ways to check, and how a result is written down.**

- **Eye**: a person at the display. Recorded "passed by eye", with the smallest fault an eye sees there; never as meeting a finer limit.
- **Code**: a test against a simulated display or room. It shows that the arithmetic is right, never that the wall is.
- **Meter**: a light meter or colorimeter. Nobody is required to own one; a limit only a meter reaches is otherwise "not checked".

A result names the row, the date, the display, the light and the way of checking, and says passed, failed or not checked. A row with several claims is recorded claim by claim.

**How well an eye does it.** A careful person lands within about 8 %, and an untrained one may be 25 % out. Beside the Frame instead of on it, 20 to 30 %, and near a lamp far more, since the light differs over a hand's width. In code, a person is simulated twice: matches scattered by 4 % (one standard deviation) must pass, and the same run at 12 % is reported beside it.

### The display, by its own settings

In this order: a display that fails H1 to H3 makes every later row worthless. Judge after 20 minutes on, with the usual evening lamps.

| # | True of a well-set display | Aim; what still passes | Fails when | How to check | Why |
|---|---|---|---|---|---|
| H1 | The picture's light doesn't change with what else is on the screen | no change; ±5 % | a patch lightens or darkens against paper while the rest goes black, then white | Eye: the patch touching paper, never in a dark room, where the screen itself lights the paper; shows about 10 %. Again after H7. Meter | every later match assumes it |
| H2 | Nor by itself: over an hour, when the room's lights change, or after a night off | as H1 | the same patch, paper and lamps get another answer | Eye: H1's patch after an hour and the next day. Until then: "steady, not yet checked". Meter | light sensors, energy savers and timers undo a match unseen |
| H3 | One pixel of the picture is one pixel of the screen, with nothing cropped or added | exact | a border line is missing, fine checks show bands, or a dark line has a bright rim | Eye: lines within 0.5 m, evenness from the seat | rescaling and sharpening also make the grey pictures read wrong |
| H4 | The signal's black and white are the screen's black and white | exact | codes 0 to 16 are all black; or black is grey and white is dull together | Eye: H5 and H6 in one range setting. Code: the range sent at the HDMI connector | a mismatch costs the darkest 16 codes one way, 16 % of white's light the other |
| H5 | Black is as dark as the screen goes, and the darkest details still show | code 5 shows; code 8 at most | code 8 doesn't show, or code 0 gets darker when the display's black control goes down one notch | Eye: within 1 m, lamps low; try the notch, then put it back. Again after H7. Meter | lost shadows can't be brought back, and lifted black can't be taken away |
| H6 | The brightest details still show, in grey and in red, green and blue | code 250 apart from 255; in blue, 245 | a lighter square melts into white, or one color's row ends sooner | Eye: within 1 m | one color can be cut off while white is not |
| H7 | It can get as bright as paper *in the lamps' own color* in the brightest light it is set for | white of that color 1.2 times paper or more; 1.0 | paper on the picture is lighter than the brightest white of that color | Eye: paper against one fixed warm patch of a third of full light, after dark, with every usual evening lamp on: equally light, whatever its tint (made by day, it is "seen right, to be looked at again"). That leaves room for a person 25 % out, at any lamp color. Meter: screen and paper | software can only take light away. Warm light costs most: at 2700 K a display keeps about 54 % of its white's light, at 2200 K 45 %, so full white must be 2.2 and 2.7 times paper's |
| H8 | It is no brighter than that, so evening black stays a print's black | full white three times paper's in that light; four at most | it is over four times: the patch of H7 is a third lighter than paper or more, plain at a glance | Eye: as H7. If the display's control ends first, its lowest setting stands, and the row is recorded "failed: the display's limit". Meter: also black's own glow, 1.5 % of paper's white in the dimmest evening; more is recorded as the panel's limit | an LCD's black rises with its light. Matt ink is 2.5 % of paper, and the glass alone takes more than half of that |
| H9 | Greys go from dark to light along one smooth curve | power 2.2; 2.0 to 2.5 from 10 to 90 % signal, and always rising | outside that, or a flat or backward step | Eye: a grey against fine black-and-white lines of the same light, from where the lines blur; sees about .15 of power at half light and .05 at an eighth. Meter: ten greys | the correction is made for one curve |
| H10 | White has no tint, and no grey has one either | D65 within .010 u'v'; greys within .005 of white from 10 % signal up | a tint comes and goes along the grey steps | Meter. Eye: only a tint that *changes*; nobody can judge white alone, so the warm film setting is taken: "set, not seen" | warmth for the lamps is the room match's job, or it is done twice |
| H11 | Colors are as strong as the photo's and no stronger | BT.709 red, green and blue within .020 u'v'; .030 | skin looks sunburnt and grass neon | Meter. Eye: can't; the standard color setting is taken: "set, not seen" | a wide-color display exaggerates ordinary photos |

### The picture, after Hearth's adjustments

"Share" is the picture's light as a share of paper's.

| # | True of a well-set-up picture | Aim; what still passes | How to check | Why |
|---|---|---|---|---|
| S1 | In the light it was matched in, the picture's white is as bright as paper | 95 %; 80 to 110 % (**agreed**, 2027-01-01, guidance) | Eye: show the white at 0.9 times what was set, then at 1.25 times, in no stated order. It fails if the first looks brighter than paper (over 110 %) or the second dimmer (under 80 %), and is passed by eye if the first looks dimmer and the second brighter. Any other answer: not checked. Where the display can't reach 1.25 times, its brightest white of that color stands in, and can only leave the dim side "not checked". Meter: both | too bright gives a screen away; a little dim reads as paper in shade. A surface looks lit from inside at about 1.7 times white, and trouble starts well before |
| S2 | It still is with lamps on together that were never matched together, at any dimmer level | S1, in 95 of 100 mixes | Code: at least 200 rooms of 3 to 16 lamps that do **not** share the software's formulas: other curves and dimmers, bounced light, one unlisted lamp giving at most 5 % of the light. Eye: two unmatched mixes | a simulated room built from the same formulas always adds up and proves nothing |
| S3 | The light falls across the picture as on the wall | 70 to 110 % at each edge when the middle passes; a drawn shadow on the side where the real one falls | Code: the middle and each edge, with a lamp to the side, above and across, and exact answers; the worst point anywhere and a run with scattered answers are reported. Eye: paper at both edges with the strongest side lamp on. Up to 125 % on the side of a lamp within 1 m is reported, not passed | one glowing edge gives the screen away |
| S4 | White is the paper's color, and so is every grey down to 5 % of white | .004 u'v'; .008 | Eye: white only, by lamplight (many papers turn bluish by day): neither looks pinker, greener, yellower or bluer; good to about .005, for that person. Code: mixes of 2200 to 5000 K. Meter | beside a mat, "looks white by itself" is the wrong question |
| S5 | The middle and dark parts of a photo are as light as they should be | ±5 %; ±10 % from full to 5 % of white, ±20 % below that | Code: displays of power 2.0 to 2.5, sRGB and BT.1886, with a glowing black and glass that returns 1.5 % of the room's light (assumed). Eye: squares vanish again through the correction, one of them near 5 % | white can match while the dark end, where evening pictures live, is wrong |
| S6 | No detail is lost by the corrections | no step goes backwards; no two codes more than 2 apart merge while the room match is off; no bands from the seat | Code: every code, each channel; averaged over 4 × 4 pixels, within 1 % or a sixteenth of a code. Eye: H5 and H6 again with everything on | a fault corrected by cutting off has only moved |
| S7 | A good screen is left alone | no correction | Code: power exactly 2.2 and neutral white, with exact answers, gives none; with grey answers scattered by 2.5 % (one standard deviation, the panel's estimate; greys are judged more finely than paper), 95 of 100 runs stay inside S5 | a person's scatter must not do harm |
| S8 | Nothing is corrected twice | 5 % | Code: a second setup with the same answers changes nothing; a changed lamp leaves the display's correction alone; a changed display leaves each lamp's share alone | the two halves must not fight |
| S9 | What is missing makes the picture dim, never bright | once a report is known to be missing (its source says so, or is silent past its limit), never over 110 %; a report shows within 2 s of arriving; one lamp matched 50 % wrong moves the others 5 % at most | Code: reports dropped, late and out of order; an unmatched lamp; "can't tell" | a dull picture still reads as a print. Until then the old picture stays and may be too bright: recorded, not failed. A wrong report can't be noticed without a sensor |
| S10 | By day it rarely glows | over 110 % in at most 1 daylight hour in 10, over 170 % in 1 in 50 | Code: a year of sky the software never sees. Eye: ten looks on different days, as samples | without a sensor no setting passes S1 by day more than about 3 hours in 10. Leaning as dim as this row asks leaves 2 in 10, with nearly 3 in 10 under half of paper (the panel's estimate, from [0041](decisions/0041-display-setup.md)'s simulated error) |
| S11 | In light too bright for the screen, the picture only goes dull | no steps merge, no color shift over .004, at up to 4 times its reach, over the whole picture or one edge | Code | sun on the wall is always brighter |
| S12 | It ends like a print under a mat | no lit pixel outside the opening while photos show | Code: every pixel outside is 0. Eye: in the dimmest evening, nothing there but the panel's own even glow | a lit edge gives the screen away |
| S13 | The photo's own colors and bright detail survive | within .010 u'v' of that color on paper in that light; nothing bright cut off | Code: a color chart and a bright sky, on a true display | the photo owns its look |

### The person at the display

| # | True of a good setup | Passes when | How to check |
|---|---|---|---|
| U1 | Every setting ends in one honest state: seen right · seen right, to be looked at again · set, not seen · not on this display · couldn't tell | no setting reads as right that was not seen right | Code: every answer to every step |
| U2 | A missing control, a slip or a "can't tell" leaves the result inside this part, or names what is now off and how it shows | always | Code: simulated displays that each lack one control; each answer wrong once |
| U3 | It fits an evening and asks little | display and tonight's room: 30 minutes, 45 at most, after the 20 minutes' warm-up. With six lamps: 45, 60 at most, in one evening or two. At most 25 judgements (the presses of one match count once), 4 answers each, 2 trips into the display's menu | a first-timer and a clock. Code: every path, its steps and waits added up |
| U4 | Stopping or a slip costs little | one match at most; what was said of the TV's settings is kept as it is said; a tool that closed by itself says why; the last answer can be undone; lamps and photos are back within 2 minutes, or within the 10 of a lease when the phone dies | Code |
| U5 | A later change has one named way back | new bulb, moved lamp, new seat: 5 minutes each. Display reset: 10, from the noted values, a look and one match | Code. **Nothing notices the remote:** the person starts it |
| U6 | The display can be put back, either way | each changed setting's old and new value was noted | Eye: the notes |
| U7 | The person can tell the result from a bad one | four views, each accepted or refused by itself: they refuse the one 35 % brighter and the one bluer by .020 u'v', and accept the two real ones | Eye: their own photos, from the seat, ten seconds of grey between, in a light where the display can show the brighter one. They are not told how many are spoiled. A guess passes 1 time in 16 |
| U8 | The end is honest | the last screen says what was seen right, what is a guess, and which limits of part 3 show here; a first-timer can repeat it | Code: presence. Review: the words |

### What "90 %" is taken to mean

**Proposed:** in nine of ten evening scenes, paper laid on the middle of the picture passes S1 and S4. The ten are named before the setup starts: the three strongest lamps each alone; one lamp at its lowest usual level; every lamp on; the usual evening, early and late; three mixes never matched. Code runs the same ten in S2's rooms, and nine rooms in ten must pass. Daylight is scored apart, by S10.

**By eye this finds a bad setup; it can't certify a good one.** A scene fails only when the same clear fault is seen twice. Nine of ten catches a setup that gets half its scenes wrong, and often misses one that gets a fifth wrong. It is a careful person's result: with an untrained eye's scatter, about 8 single matches in 10 land inside S1, unless a match is repeated.

### The owner's to choose

Taste and cost, not expertise.

| Choice | Where it stands |
|---|---|
| **Which light matters most**, since one setting of the display can't serve dark evenings and bright days | **Answered** (2026-12-31, guidance): "Yes, evenings first", with days that lean dull ([0048](decisions/0048-setup-by-eye.md)). The exact target, the brightest usual evening (H7), is the panel's and proposed. The alternative, ordinary daylight of about 500 lux, gives better days and blacks that glow more every evening. The room that warm lamps need also carries the picture about three times as far in neutral daylight |
| **How close to paper is close enough** | **Answered** (2027-01-01, guidance): "the 10-20% reference is good to start", of from 20 % dimmer than paper to 10 % brighter: 80 to 110 %. To start: it may be tightened once a real setup was judged. 90 to 110 % is finer than one match by eye can deliver; 70 to 110 % is plainly grey beside the mat at the dim end |

## 3. What no setup can fix

Never ask a person to fix these, and never test against them. The last step of a setup says which of them they may see.

- Lamps and windows mirrored in the glass. Only moving the lamp or the Frame helps.
- Black that glows in a nearly dark room, and blacks deeper than the glass's own haze.
- Light beyond the display's full white: 300 cd/m² is paper at about 1,050 lux of daylight, or 570 lux of 2700 K lamps. Sun through a window is many times that.
- Paper in daylight, hour by hour, without a sensor; clouds and blinds.
- The view from the side: an LCD can lose two thirds of its light at 45°.
- One white that is exact for two people, and a real print's inks under a poor lamp.
- An uneven panel (note it: it explains a match that is off at an edge), paper's texture close up, and dimming a display won't switch off.

## Sources and doubts

| Figure | Rows | From |
|---|---|---|
| Near-black steps, code 5 | H5 | [ITU-R BT.814](https://itu.int/dms_pubrec/itu-r/rec/bt/R-REC-BT.814-3-201712-I!!PDF-E.pdf), converted |
| Steady light, warm-up, no added processing | H1 to H3 | [EBU Tech 3320](https://knowledgehub.ebu.ch/files/live/sites/tech/files/shared/tech/tech3320v4_0.pdf), written for studio monitors: a yardstick, not a promise about televisions |
| Curve 2.0 to 2.4 (2.5 is ours) | H9 | ISO 12646:2004, public sample |
| White looks lit from within at about 1.7 times | S1, S10 | [Bonato and Gilchrist](https://pubmed.ncbi.nlm.nih.gov/7899052) |
| One just visible step of white, .0013 u'v' | S4 | [CIE TN 001](https://files.cie.co.at/738_CIE_TN_001-2014.pdf) |
| What warm light costs a display | H7, H8 | `contracts/light_physics.py` `colour_light` |
| One sheet of paper reads 6 to 9 % dark | A2 | the panel's estimate |
| The pass limits of S1, S3, S4, S13, H11, U3 to U7, and how well an eye does | | the reviewers' judgement |

**Where they still differ:** the patch of H7 (a third of full light; the vision scientist would take 40 %, for slightly darker blacks and less room for error).

Only a real display and people can settle: how finely a person matches from the seat (match one lamp ten times), whether a tint throws that off, whether 110 % is where people object, how low each display's light goes, its dimming, the real times, and whether the picture is still liked after two weeks when nobody thinks about it.

## Changing this page

Add the owner's words with their date when he says something new about the setup, and say which row it changes. Never write a design choice, or a number of part 2, here as his. When he agrees to a row of part 2, write **agreed** and the date in it. This repository is public: leave out his rooms, names and addresses.
