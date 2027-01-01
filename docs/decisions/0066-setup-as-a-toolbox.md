<!-- page-kind: decision -->
# 0066 — A Frame's setup as a toolbox, its words in one file

**Date:** 2027-01-01 · **Page kind:** decision · **Status:** built. **Layer:** module (the tools, what is data and what is code). **Builds on and amends:** [0048](0048-setup-by-eye.md) §2 (skipping Greys), §4 (when the glass is taken as shiny), §5 (the parts and their asks, replaced), §6 (a TV that changes its own light).

**Decision owner:** the owner, who said "Yes" (2027-01-01, guidance) to building [A toolbox, with the TV first](https://claude.ai/artifact/PbtNwwEaxkociEQFz8drok).

## The owner's words

| Words (2027-01-01, guidance) | Taken as |
|---|---|
| "look at the Disney wow calibration dvd for prior art. It provided a set of tools that could be chosen at random at any time." | every part is a tool that opens at any time |
| "does it make sense to model calibration tools/screens as data rather than code" | words, TV names, the checklist, sample pictures and the order are data; what an answer leads to is code |
| setting the TV up "needs to precede any software adjustments" | the TV's tools come first, in the list and on the first evening |
| "All of these calibration pages need to show some visual map in the browser of "this is what the screen should look like"" | every step with a test picture has one that is right, and one that is not where there is something to judge |
| of a setup that ended after one answer: "It didn't even ask me to adjust anything" | no answer ends the setup |

## Decision

### 1. Tools

`central/frame_setup/tools.py` lists them in three groups: **The TV** (its settings, Black, The grey band, Does it hold?, Brightness against paper), **Photo Wall** (Greys, Tonight's room, Each lamp, Daylight, Shadows), **Look and check** (See the difference, Look from your seat, The brightest steps, Something changed). A tool that works better after another offers that one first, with "Do this anyway". Only the dark or daylight can make one unavailable. **First evening** is a path through the same tools.

How each tool stands is worked out from the matches kept (`facts.py`), never from a list of which tool rests on which: a match made in a display state that no card match ties to today's is out of date, and its line says what brings it back. Old values stay in use until then.

| What changed | What is asked again |
|---|---|
| Brightness | one card match; every lamp follows |
| The TV's mode, settings or input ("Something changed") | its looks, then one card match |
| One lamp | that lamp and tonight's room |
| The card or the seat | tonight's room |

### 2. Answers that used to stop

- **The grey band, twice patchy:** kept as seen; Greys is skipped and its curve worked out from the lamps (0048 §2). A later look that finds the band even brings Greys back.
- **The TV changes its own light:** the matches count and say they may drift. They used to stop counting.
- **"Can't tell":** the standard setting stays, and the setup goes on.
- **The glass** is taken as shiny when a lamp is seen in it ("Look from your seat"), no longer when blacks glow: that is the TV's own light, which Brightness lowers.

### 3. Brightness replaces "its light fully up" and "Deeper evenings"

The screen round the card is drawn at the paper's share of full in the lamps' colour, and the person lowers the TV's own control until the two match, then the phone does the fine part. A new display state opens, tied to the one before by that match. With no lamp left that was matched before, the match starts over as an ordinary evening's. Photo Wall's own contrast, gamma and colour temperature go back to neutral once the match is kept, not before.

A signal range that Black tries belongs to the tool while it is open: the display's own changes only when Black is answered, and a page that goes away changes nothing.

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

### 6. A newer file, without a release

| Step | What happens | Where |
|---|---|---|
| Written | A pull request changes `setup.json`, raises its `number` and says in `news` what is new. A change to that file alone makes no release | `scripts/check_setup_file.py`, `scripts/release_plan.py` `DIGESTED` |
| Found | Every 15 minutes the media worker reads the file on the default branch of the repository the releases come from, and keeps it as written. One that is no setup file is logged, and the one found before stays | job `setup_file.sync`, `frame_setup/sync.py` |
| Offered | The setup shows its `news` and **Use the new steps**, once its number is higher and something in it differs | `infra/setup_file_store.py` |
| Used | From that press, at every Frame. **Go back** undoes the newest press | `setup_file_uses` |

- **Each entry stands or falls by itself** (`newer.py`): one that this Central does not know, or that fails a check, leaves the built-in entry in place (not the one of the file in use), and the setup says that some of it needs a newer Central. A step whose meaning changes gets a new id. The checklist is one entry, and so are the TV names.
- **The higher number wins,** so after an upgrade an old file never covers newer built-in words.
- **A tool in use keeps the file it opened with,** and its matches record that one.
- **Nobody is asked to trust it blindly:** a file changes words and their order only. No value, no test picture and no consequence of an answer is in it.

## What it gives up, leaves uncovered and defers

- **The compiler no longer proves that a step has words;** the checks above do. A file can pass them and read badly.
- **A newer file is taken by a person,** never by itself: the words under somebody's hands do not change unasked.
- **The news is the newest file's only.** Someone who skipped two files reads what the last one brought.
- **Two pull requests that both change the file** conflict on its number, which is the point: the second takes the next one.
- **A Central with no way to GitHub** keeps the file it has, and a failed look shows only in the worker's log and its failed jobs.
- **Shadows and See the difference use the photo that is showing,** not pictures chosen for the purpose: a Scene with no dark photo tells little.
- **Sample pictures exaggerate.** A phone can't show a 1 % step; they show the shape of a fault, never its size.
- **English only.**
- **Seen only with a pretend Frame.** On a real TV: NOT RUN.

## Alternatives not taken

| Alternative | Why not |
|---|---|
| Steps and branches in the file too | tried in a draft: 9 of 11 tools still needed code, and each missing case wanted another rule in the file |
| A list of which tool makes which out of date | one room match would have marked every lamp; the working out already knows |
| A question about the exact TV model | the names by make, and "Not on my TV", do without it |
