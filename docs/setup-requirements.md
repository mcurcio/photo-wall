<!-- page-kind: knowledge -->
# What setting up a Frame must do

The one home of the requirements for setting a Frame up: the display's own settings, what Photo Wall corrects, and the match to the room's light. **Read it before you change a setup step, a test picture, or how a picture is corrected.** The records [0041](decisions/0041-display-setup.md), [0048](decisions/0048-setup-by-eye.md) and [0066](decisions/0066-setup-as-a-toolbox.md) say how each is met today. Where a record and this page differ, this page wins, and the record has a fault to report.

**Must**: the owner put it as something that has to hold. **Guidance**: his direction, open to better evidence. Only his quoted words are requirements; the other columns are ours.

## The display

| # | The owner's words | Kind | How to check it |
|---|---|---|---|
| D1 | "the display should be calibrated first, before any software calibrations are applied" (2026-12-16); hardware calibration "needs to precede any software adjustments" (2027-01-01) | Must | Every display tool comes before every Photo Wall tool on the guided path. Test: the path's order. |
| D2 | "the display hardware calibrations should run without any software adjustments. I can't tweak the brightness and black levels if the picture drawn to the screen is being manipulated by software adjustments" (2027-01-01) | Must | At every step of a display tool, the pixels the Pi puts out are the reference picture's own codes, whatever the picture settings, correction, paper, mat and lights are, and no answer changes them. Test: on the pixels. |
| D3 | "The TVs menu settings cannot be set in a vacuum — they must be tuned against some reference imagery that the player draws on the screen" (2027-01-01) | Must | Every display setting the setup names is listed with the reference picture that judges it, and that picture is up while the setting is being changed. A setting no picture can judge says so, and why. Test: the list has no blank. |
| D4 | "a high quality display hopefully doesnt need any software calibrations" (2026-12-16) | Guidance | A display already right ends with no correction stored. Test: a true display through the greys gives the identity. |
| D5 | On full brightness: "Won't that wash out blacks and make whites brighter than paper?" (2027-01-01) | Guidance | The display's light is set against paper, never left at full. |

## References and arithmetic

| # | The owner's words | Kind | How to check it |
|---|---|---|---|
| A1 | "I don't like the idea of "matching displays to displays". That will just accumulate error" (2026-12-16) | Must | Each step's reference is paper, a meter, or a picture judged against itself. Review. |
| A2 | "any proposal cannot rely on me printing reference materials" (2026-12-16) | Must | The only thing a person is asked to bring is plain white paper. Review of the steps' words. |
| A3 | "any automated calibration must use pure math and avoid LLM inference so that it can reliably run on Central or a node" (2026-12-16) | Must | `central/frame_setup/` and `central/display_setup/` import no model and no network client. |

## The room's light

| # | The owner's words | Kind | How to check it |
|---|---|---|---|
| L1 | "a half dozen different lights (including windows) that might be in various configurations" (2026-12-16) | Must | Any mix of matched lights is worked out from single matches. Test: a mix nobody matched, against the simulated room. |
| L2 | "Every light has a different effect on the canvas, so we can't tune to just one light" (2026-12-31) | Guidance | Each lamp has a match of its own. |
| L3 | "Assume that there is no light sensor at all. The calibration needs to be strong enough to configure on missing/bad data" (2026-12-17) | Must | Every step works with no sensor. |
| L4 | "I shouldn't have to think about cloud cover in order to get a basic calibration done" (2026-12-17) | Must | No step asks about weather or sky. |

## The person

| # | The owner's words | Kind | How to check it |
|---|---|---|---|
| P1 | "there should be a simple way for some to calibrate by eye and get 90+% of the quality goals" (2026-12-29) | Guidance | **Open:** the goals were never given numbers. See below. |
| P2 | "both simple to use and optionally powerful"; of the questions he was asked: "this is an annoying amount" (2026-12-17) | Guidance | No step asks what Photo Wall can find out. Each further tool is optional. |
| P3 | "The "simple" calibration should still be effective. It should make a reasonable attempt to tune the display brightness/contrast first, consider the various room lights, and work out the software tunings" (2026-12-17) | Must | The guided path holds all three. Test: the path's tools. |
| P4 | "properly guide [me] through the display calibration and software calibration, effectively" (2026-12-31) | Guidance | A first-time reader walks each tool and can say what to look at, what to turn, and when to stop. Review. |
| P5 | "All of these calibration pages need to show some visual map in the browser of "this is what the screen should look like" and maybe a "here's what a badly calibrated display might show instead"" (2027-01-01) | Must | Every step with something to judge has a right picture, and a wrong one. Test: the setup file's check. |
| P6 | Of a setup that ended early: "It didn't even ask me to adjust anything" (2027-01-01) | Guidance | No answer ends the setup before something could be adjusted, and no question repeats for ever. Test: every answer at every step. |
| P7 | "It provided a set of tools that could be chosen at random at any time" (2027-01-01, of a calibration disc) | Guidance | Every tool opens by itself. |
| P8 | Of fetching the setup's words from a code host: "a new self-update mechanism that I don't like" (2027-01-01) | Guidance | Changes come only with a release. |

## What the experts asked for

The owner asked for experts to "really challenge and pressure test the ideas" (2026-12-31). The panel was Claude reviewers working from published sources; no person, and no display, was consulted. Its advice is not a requirement. **Dropping any of it needs a reason in the record that drops it.**

| # | Advice | Why |
|---|---|---|
| E1 | The display's light is judged on a raw picture | the picture must not move while the control does |
| E2 | A dark and a light surround are compared **against paper**, not by looking at the patch alone | a patch always looks lighter on black, so a steady display would fail |
| E3 | White steps are shown in grey, red, green and blue | one color can be cut off while white is not |
| E4 | Single-pixel patterns and thin lines come before the greys | a display that rescales or sharpens makes the greys read wrong |
| E5 | A control is named by what it does to the picture; the maker's name for it is help | "Brightness" is the light behind the picture on one make and the black level on another |
| E6 | Each setting ends in something seen; a tick in a list proves nothing | |
| E7 | After an update or a new picture mode, the display's looks are taken again, about a minute | nothing tells Photo Wall that the remote was used |
| E8 | Say what no setup can fix: reflections, the glow in a dark room, the view from the side, direct sun | |

## Open: what "90 %" means

The panel's proposal, which the owner has not agreed: the picture's white is never more than 10 % brighter than paper beside it, nor more than 30 % dimmer, in nine of every ten hours. Its own estimate was 60 to 70 % of evening hours and under 10 % of daytime hours, because by day nothing senses the light. Nobody has measured it.

## Changing this page

Add the owner's words with their date when he says something new about the setup, and say which row it changes. Never write a design choice here as his. This repository is public: leave out his rooms, names and addresses.
