# Slice C: the console's live map, on Home's tiles and the Frame page's header (frozen page)

Specialty: the operator console (React 19, TypeScript, Tailwind, Storybook catalog, Playwright).
Branch `feat/live-map`, shared checkout; edit only the files below. Starts at once against the committed contract; its browser test needs slice N landed, so C lands after N.
Read first: **the UX spec, `.claude/runs/live-map/UX.md`** (layout, states, copy, stories, screenshot checks: build what it says except the departures below), [decision 0039](../../../docs/decisions/0039-the-live-map.md), `docs/design-language.md` (§4 members, §5 save models and polled reads, §6), the project skill `.claude/skills/console-ux/SKILL.md`, and 3b-i's console (`domain/home-board.tsx`, `patterns/wall-tile.tsx`, `patterns/wall-map.tsx`, `useSnapshot.js`, `homeApi.js`).

## Committed interfaces (do not change them; an erratum if you must)

`central/console/src/generated/contract.ts` as committed (do not regenerate it): `FramePlace.presenting?: Presenting | null` with `Presenting {assignment_id, asset_id, since, window: [l, t, r, b], aspect}`; `FramePhoto.presented` (now: the served `presenting` names this layer); `CONSTANTS.HOME_CHANGES_PATH` ("/v1/operator/home/changes"), `CONSTANTS.HOME_CHANGE_EVENT` ("home"), `CONSTANTS.LIBRARY_THUMBNAIL_PATH` ("/v1/operator/library/thumbnails/{asset_id}").

What Central guarantees (slice N): `presenting` is served only while the Frame shows (never for an unreached Node, a Player not Running or a port off on purpose); `since` is show time, Central's clock as the Player carries it; `window` is the part of the photo the Player draws, in fractions of the photo, at the Frame's shape `aspect`. The changes stream sends `home` with no data each time a commit says Home may have changed (a Frame's presented layer, a Frame's word kept), and opens with `retry: 1000`.

## Departures from UX.md (decided; do not reopen)

1. **"Presented since" is `presenting.since`** (show time), not a receive time: Central keeps no receive time per photo (a write per change for a minute's label; 0039 "gives up").
2. **Thumbnail servability is not extended:** a presented photo outside every wanted pool is the "Photo not available" state (0039 "gives up"). No browser cache header: operator answers stay `no-store`.
3. **Home is read at once on every `home` event; the snapshot's 5 s read stays** for every other fact. Design language §5 lists Home as "pushed for a Frame's picture and word; read every 5 s for the rest", not removed from the polled reads. The stale state stays read-failure-based (`staleSince`), as built.
4. **Adopted from the UX findings:** "Never show this photo" names the photo the person sees: `presenting.asset_id` when Home serves one, else `photo.asset_id` (finding 1); #106 is shown, never set (finding 2).
5. **The crop is drawn as stated:** the console draws the Player's `window` at `aspect` and never applies the crop rule itself (`contracts/photo_crop.py` stays the one home of it).
6. Which empty shape: the Frame's word Can't tell draws `unknown` (dashed); any other word without `presenting` draws `nothing` (solid sunken); setup draws no picture region.

## Files owned

| File | Change |
|---|---|
| `central/console/src/homeApi.js` | `watchHome` |
| `central/console/src/useSnapshot.js` | the provider opens `watchHome` while signed in and the tab is visible; each event or (re)open asks `refresh` (single flight with one follow-up read) |
| `central/console/src/domain/thumbnail.ts` | new: `thumbnailHref`, the console's one address of a photo's picture |
| `central/console/src/domain/never-show-list.tsx` | uses `thumbnailHref` (its own `centralThumbnail` goes) |
| `central/console/src/domain/presented-picture.tsx` (+ `.stories.tsx`) | new: `PresentedPicture`, `presentedState` |
| `central/console/src/ui/use-loaded-src.ts` | new: `useLoadedSrc` |
| `central/console/src/patterns/wall-tile.tsx`, `wall-map.tsx`, `crop-thumb.tsx`, `entity-header.tsx` (+ each `.stories.tsx`) | the slots and variants UX.md §Patterns names |
| `central/console/src/domain/home-board.tsx` | `wallFrames` gives each tile its `PresentedPicture` |
| `central/console/src/pages/frame-page-header.tsx` (+ `.stories.tsx`), `pages/home-page.stories.tsx` | the header's picture; the Home stories with pictures |
| `central/console/src/domain/frame-actions.ts` | Never show's asset per departure 4 |
| `central/console/src/domain/home.fixtures.ts`, the stories' local fixture images | fixtures with `presenting` |
| `tests/browser/catalog-baselines/` | the baselines of every story C adds or changes, from CI's renders (as 3b-i did) |
| `tests/browser/test_home_live_map_browser.py` | new |
| `tests/test_console_live_map.py` | new: the pure modules through the repo's console test pattern (see the existing `tests/test_console_*.py`) |

Not yours: `tests/browser/home_house.py` (N adds `presents(...)` for you; ask through an erratum if it lacks something), `contract.ts`, any Python.

## New signatures

```ts
// src/domain/thumbnail.ts
/** Central's same-origin picture of a photo (CONSTANTS.LIBRARY_THUMBNAIL_PATH): never an Immich address. */
export function thumbnailHref(assetId: string): string;
```

```js
// src/homeApi.js
/**
 * Listen to Home's changes stream (CONSTANTS.HOME_CHANGES_PATH, Server-Sent Events): `onChange` on each
 * CONSTANTS.HOME_CHANGE_EVENT and on every (re)open, since events sent while closed are lost. The browser's
 * EventSource reconnects by itself. Returns the close function.
 * @param {() => void} onChange
 * @returns {() => void}
 */
export function watchHome(onChange) {}
```

```ts
// src/ui/use-loaded-src.ts (knows no Photo Wall concept)
export interface LoadedSrc { src: string | null; failed: boolean; loading: boolean }
/** The newest `src` that has loaded and decoded (HTMLImageElement.decode), the previous one kept until then;
 * `failed` when the newest did not load (after one retry past a 503's Retry-After, as UX.md says). */
export function useLoadedSrc(src: string | null): LoadedSrc;
```

```ts
// src/domain/presented-picture.tsx
import type { FrameStatus, Presenting } from "../generated/contract";
export type PresentedState = "presenting" | "nothing" | "unknown" | "setup";
/** Which picture a Frame gets (departure 6): pure, the one place the presented fact becomes a state. */
export function presentedState(status: FrameStatus, presenting: Presenting | null | undefined): PresentedState;
export interface PresentedPictureProps {
  name: string;
  status: FrameStatus;
  presenting: Presenting | null | undefined;
  /** Home's read is not current: the last picture faded (UX.md, "Home's read not current"). */
  stale?: boolean;
  /** "tile": decorative, fills its box; "header": named ("What Hall presents now: a photo"), 96 px high, "Presented since 21:04". */
  place: "tile" | "header";
  now: number | null;
}
export function PresentedPicture(props: PresentedPictureProps): React.ReactElement | null;
```

```ts
// src/patterns/wall-tile.tsx
export interface WallTileProps { /* as built, plus: */
  /** What the Frame presents, drawn per UX.md: above the words, or filling a to-scale box behind an opaque strip. */
  picture?: React.ReactNode;
}
```

Every other prop change (`FrameTile`'s fluid width, `empty` kind and `faded`; `EntityHeader`'s `picture`; `WallMap`'s `data-scaled`) follows UX.md §Patterns; keep each existing prop and story working.

## Behaviour the tests hold

- A Frame presenting photo A: its tile's picture comes from `thumbnailHref(A)` on Central's origin; no request leaves for any other origin.
- After Skip, until the Node states the next photo: the old picture with "Sent, waiting for the Frame"; once it states B: the picture B and "Presented · …" in the same read, never a blank tile between, within 2 s of the statement.
- Can't tell: a dashed shape and no photo; Resting: the solid shape with its line; setup: no picture region.
- A thumbnail answered 404/503: "Photo not available" in the Frame's shape.
- 390 px: no sideways scroll, tiles two across, the picture above the words; every picture box has its size before the image loads.
- Never show from a tile names the presented photo while one is served.

## Acceptance tests and one mutation probe each

| Criterion | Test | Mutation probe |
|---|---|---|
| Each tile shows what its Node presents, from Central's origin, never Immich's (roadmap) | `tests/browser/test_home_live_map_browser.py::test_each_tile_shows_what_its_node_presents_from_centrals_origin` (real `create_app`, `home_house.presents`; a route guard fails the test on any request to another origin; the thumbnail bytes alone are fulfilled locally) | build the address from `photo.asset_id` (the plan's) |
| It changes within about 2 s of the Node's statement after a Skip (roadmap) | `::test_after_a_skip_the_tile_changes_within_two_seconds_of_the_statement` (`expect(...).to_have_attribute(..., timeout=2000)` timed from `presents(...)`; "Sent, waiting" until then, "Presented" with the picture after) | stop `watchHome` from asking a refresh (the 5 s read alone fails the 2 s bound) |
| Never blank between photos | `::test_the_old_picture_stays_until_the_new_one_has_loaded` (the next thumbnail held back by the route for 1 s) | swap `src` before the image decodes |
| Can't tell, Resting, setup, not available | `::test_frames_without_a_presented_photo_draw_their_empty_shape` | draw the last photo for Can't tell |
| Phone | `::test_a_390_pixel_phone_draws_pictures_above_the_words_with_no_sideways_scroll` | give the picture a fixed width |
| Frame page header (#106) | `::test_the_frame_page_header_shows_what_it_presents_and_since_when` | read `photo` in the header |
| Never show names what is seen | `tests/test_console_live_map.py::test_never_show_names_the_presented_photo` | send `photo.asset_id` always |
| One picture state rule; one thumbnail address | `tests/test_console_live_map.py::test_presented_state_table` and `::test_thumbnail_href_is_centrals_path` | map Can't tell to "nothing" |
| Catalog | `tests/browser/test_console_catalog_browser.py` over every story UX.md lists (dark, light, axe) | remove the strip's opaque background |

## Checks

`PATH=$HOME/.nvm/versions/node/v22.23.2/bin:$PATH npm --prefix central/console run typecheck` and `run lint`; ruff on the new Python tests; check_docs; the browser tier for `tests/browser/test_home_live_map_browser.py tests/browser/test_home_browser.py tests/browser/test_never_show*.py` once N has landed (else NOT RUN, with why); the catalog leg is CI's. UI PRs need before/after screenshots, dark and light, desktop and 390 px, as a PR comment on the `pr-screenshots` branch, checked against UX.md's "Screenshot review must check".

Commit: `feat(console): each Home tile and the Frame page show what its Node presents` with the trailer, paths named.
