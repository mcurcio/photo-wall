import { useRef } from "react";
import type * as React from "react";

import type { FramePlace, HomeView, Problem, WallView } from "../generated/contract";
import { WideOnly } from "../patterns/app-shell";
import { EmptyState } from "../patterns/entity-page";
import { Note } from "../patterns/fact-row";
import { HealthBadge } from "../patterns/health-badge";
import { ProblemCard } from "../patterns/problem-card";
import { StatusRows } from "../patterns/status-rows";
import { UndoToast } from "../patterns/undo-toast";
import { NowNextStrip, WallMap } from "../patterns/wall-map";
import { WallTile } from "../patterns/wall-tile";
import { POWER } from "../powerWords.js";
import { formatRoute } from "../routes.js";
import { instantWords } from "../timeWords.js";
import { Button } from "../ui/button";
import { Link } from "../ui/link";
import { HeadingLevel } from "../ui/section";
import { Skeleton } from "../ui/skeleton";
import { Inline, Stack } from "../ui/stack";
import type { WallAsk } from "./everyday-words";
import { frameActions } from "./frame-actions";
import { FrameAskSlot } from "./frame-ask-slot";
import type { FrameAsk } from "./frame-asks";
import { CAUSE_PAGE_WORDS, causeHref, FindTheCause } from "./find-the-cause";
import {
  frameChip, frameHref, framePlaces, houseCounts, houseProblemView, houseVerdict, laterNote, nowNextWords,
  sinceWords, tileLine,
} from "./frame-status";
import type { Toast } from "./never-show-list";
import { OverrideBanners, type OverrideWays } from "./override-banners";
import { PresentedPicture, presentedState, shapeOf } from "./presented-picture";

/** What Home has of its read: none yet, none at all, or a document (with since when it is not current). */
export type HomeState =
  | { kind: "loading" }
  /** Central did not answer and there is no document to show. */
  | { kind: "error" }
  /** `staleSince`: Central's time of the last read that answered, when the newest one did not. */
  | { kind: "ready"; home: HomeView; staleSince: number | null };

export interface HomeBoardProps {
  state: HomeState;
  /** Central's time of the read: every "since" and "until" is said from it. */
  now: number | null;
  /** A press is on its way to Central: the buttons wait. */
  busy: boolean;
  /** What the last press came to, in words. */
  said: string | null;
  /** The Nodes a press of All off or All on did not reach, under what it said. */
  unreached?: React.ReactNode;
  /** All off or All on. */
  onHold: (power: "on" | "off") => void;
  /** Each banner's way back: Resume schedule, Carry on, Back to normal (domain/override-banners.tsx). */
  ways: OverrideWays;
  /** A way back was answered: read Home again. */
  onPressed?: () => void;
  /** The everyday actions (decision 0036, slice 3): what is asked of each Frame now, and how long a pause lasts. */
  everyday?: Everyday;
  /** The toast over the page: after Never show, its Undo. */
  toast?: Toast | null;
  /** A tile was tapped: its Frame's page takes focus. */
  onOpenFrame?: (frameId: string, event: React.MouseEvent<HTMLAnchorElement>) => void;
  /** What other reads found wrong with the house (a room light in doubt, the photo library), after Central's own. */
  more?: React.ReactNode;
  /** How a tile's menu opens (the catalogue fixes it; the app follows the screen). */
  menuAs?: "auto" | "popup" | "sheet";
  /** Where **Show now** is: "auto", a quick action above the phone switch and the bottom tab below
   * it, by the screen; "tab", the bottom tab alone (the catalogue's phone box in a wide view). */
  showNowIn?: "auto" | "tab";
  /** A photo's picture address: Central's own (the default, domain/thumbnail.ts); the catalogue draws its own. */
  thumbnail?: (assetId: string) => string;
}

/** A Frame's everyday actions as Home draws them: the request in progress on each, and the presses. */
export interface Everyday {
  /** The request in progress on the Frame (domain/frame-asks.ts `askOn`). */
  askOn: (frameId: string) => FrameAsk | undefined;
  onAsk: (place: FramePlace, action: WallAsk) => void;
  pauseSeconds: number;
}

const WALL_HREF = formatRoute({ section: "wall" });
const SHOW_NOW_HREF = formatRoute({ section: "now", flow: "show", step: "scene" });

/** Each tile: what its Frame presents (`PresentedPicture`), its chip and line, its menu (`domain/frame-actions.ts`,
 * the one list), and its request in progress. */
function wallFrames(wall: WallView, props: HomeBoardProps, stale: string | undefined) {
  const { now, onOpenFrame, menuAs, everyday, thumbnail } = props;
  return wall.frames.map((place) => {
    const { status } = place;
    const ask = everyday?.askOn(place.frame_id);
    const items = frameActions(place, ask, { stale: stale !== undefined || everyday === undefined,
      pauseSeconds: everyday?.pauseSeconds ?? 0 })
      .map((entry) => (entry.kind === "link" ? { label: entry.label, href: entry.href }
        : { label: entry.label, onAction: () => everyday?.onAsk(place, entry.action) }));
    return {
      key: place.frame_id,
      x: place.x_mm,
      y: place.y_mm,
      size: place.size_mm,
      tile: (
        <WallTile name={place.name} href={frameHref(place.frame_id, status)}
          onOpen={onOpenFrame === undefined ? undefined : (event) => onOpenFrame(place.frame_id, event)}
          chip={frameChip(status)}
          line={tileLine(place, now)} stale={stale}
          // A Frame in setup has no picture region: the tile is as without one.
          picture={presentedState(status, place.presenting) === "setup" ? undefined : (
            <PresentedPicture name={place.name} place="tile" status={status} presenting={place.presenting}
              stale={stale !== undefined} now={now} shape={shapeOf(place.size_mm)} thumbnail={thumbnail} />
          )}
          ask={everyday === undefined || ask === undefined ? undefined : (
            <FrameAskSlot ask={ask} place={place} onRetry={() => everyday.onAsk(place, ask.action)} />
          )}
          // A Frame still in setup has no menu: its tile opens its page, where setup is.
          menu={status.setup !== null ? undefined : { label: `More actions for ${place.name}`, items, as: menuAs }} />
      ),
    };
  });
}

/** One of the house's own problems as the error template, with the one link to where it is stated. */
function HouseProblem({ problem, now }: { problem: Problem; now: number | null }) {
  const { verdict, since, what } = houseProblemView(problem, now);
  const at = problem.cause_at ?? null;
  return (
    <ProblemCard scope="live" subject="The house" since={since} verdict={verdict} what={what} doing={null}
      action={at === null ? undefined : { label: CAUSE_PAGE_WORDS[at.kind], href: causeHref(at) }} />
  );
}

/**
 * Home for one read (T1; decision 0036): what a story draws. Top to bottom: the house word and its
 * counts; the troubles of the whole house, each with at most one link; the Frames that need a look, in the order
 * Central serves them, each with since when and Find the cause (owner, 2026-12-11, N3 = A: why, and what to do
 * about it, is one press away); what a person put over the schedule (a display power hold with **Resume
 * schedule**, a pause with **Carry on**, a Show now with **Back to normal**: domain/override-banners.tsx);
 * the quick actions, above the walls so All off is never a scroll away; each wall, its Frames as tiles with now and next under it, each tile showing what its Frame's Node presents
 * (domain/presented-picture.tsx; decision 0039) and its menu holding what Central accepts of that Frame now
 * (domain/frame-actions.ts); and the toast after Never show. It judges
 * nothing: every word and severity is domain/frame-status.ts's reading of Central's codes.
 */
export function HomeBoard(props: HomeBoardProps) {
  const { state, now, busy, said, unreached, onHold, ways, onPressed, toast, more, showNowIn = "auto" } = props;
  const word = useRef<HTMLDivElement | null>(null);
  if (state.kind === "loading") {
    return (
      <Stack>
        <Skeleton shape="line" />
        <WallMap name="Reading the house" loading frames={[]} />
      </Stack>
    );
  }
  if (state.kind === "error") {
    return (
      <Stack>
        <HealthBadge verdict={houseVerdict(null)} />
        <CentralDidNotAnswer since={null} />
        {more}
      </Stack>
    );
  }
  const { home, staleSince } = state;
  const places = framePlaces(home);
  const stale = staleSince === null ? undefined : `Can't tell since ${instantWords(staleSince, now)}`;
  const problems = home.house.problems ?? [];
  // Central's list in Central's order: the console neither picks nor sorts.
  const rows = (home.house.frames ?? []).flatMap((frameId) => places.filter((place) => place.frame_id === frameId))
    .map(({ frame_id: id, name, status }) => ({ id, name, href: frameHref(id, status), chip: frameChip(status),
      since: sinceWords(status, now), note: laterNote(status, now) ?? undefined,
      way: <FindTheCause at={status.cause_at ?? null} name={name} /> }));
  return (
    <Stack>
      <Stack label="House">
        <div ref={word} tabIndex={-1}>
          <HealthBadge verdict={{ ...houseVerdict(staleSince === null ? home.house : null), receipt: houseCounts(home) }} />
        </div>
      </Stack>
      {(staleSince !== null || problems.length > 0 || more != null) && (
        <Stack label="The house's problems">
          {staleSince !== null && <CentralDidNotAnswer since={instantWords(staleSince, now)} />}
          {problems.map((problem) => <HouseProblem key={`${problem.code} ${JSON.stringify(problem.cause_at)}`} problem={problem} now={now} />)}
          {more}
        </Stack>
      )}
      {/* Each is a part of the page, as a wall is. */}
      <HeadingLevel level={2}>
        <StatusRows title="Frames that need a look" rows={rows} onEmptied={() => word.current?.focus({ preventScroll: true })} />
        <OverrideBanners home={home} now={now} ways={ways} onPressed={onPressed} busy={busy} />
      </HeadingLevel>
      <Inline label="Quick actions">
        {showNowIn === "auto" && (
          <WideOnly>
            <Button variant="primary" nativeButton={false} render={<a href={SHOW_NOW_HREF} />}>Show now</Button>
          </WideOnly>
        )}
        <Button disabled={busy} onClick={() => onHold("off")}>{POWER.allOff}</Button>
        <Button disabled={busy} onClick={() => onHold("on")}>{POWER.allOn}</Button>
        {said !== null && <Note live>{said}</Note>}
      </Inline>
      {unreached !== undefined && <HeadingLevel level={2}>{unreached}</HeadingLevel>}
      {places.length === 0 ? (
        <EmptyState>
          {"No Frame yet. Each Frame you add shows here with its status. "}
          <Link href={WALL_HREF}>Add your first Frame on the Wall</Link>
        </EmptyState>
      ) : home.walls.map((wall) => {
        const strip = nowNextWords(home.now_next.find((entry) => entry.surface_id === wall.surface_id), now);
        return (
          <WallMap key={wall.surface_id} name={wall.name} room={wall.room} frames={wallFrames(wall, props, stale)}
            below={<NowNextStrip now={strip.now} next={strip.next} />} />
        );
      })}
      {toast != null && (
        <UndoToast key={toast.key} message={toast.message} onUndo={toast.onUndo} onExpire={toast.onExpire} seconds={toast.seconds} />
      )}
    </Stack>
  );
}

/** The house banner while Central does not answer: what is shown is the last read, or nothing. */
function CentralDidNotAnswer({ since }: { since: string | null }) {
  return (
    <ProblemCard scope="central" verdict={houseVerdict(null)}
      what={since === null ? "Central did not answer, so nothing can be said about the house."
        : `Central did not answer. This is the house as last read at ${since}.`}
      doing="Photo Wall keeps trying." />
  );
}
