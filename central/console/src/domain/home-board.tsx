import { useRef } from "react";
import type * as React from "react";

import type { HomeView, Override, Problem, WallView } from "../generated/contract";
import { WideOnly } from "../patterns/app-shell";
import { EmptyState } from "../patterns/entity-page";
import { Note } from "../patterns/fact-row";
import { HealthBadge } from "../patterns/health-badge";
import { OverrideBanner } from "../patterns/override-banner";
import { ProblemCard } from "../patterns/problem-card";
import { StatusRows } from "../patterns/status-rows";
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
import { CAUSE_PAGE_WORDS, causeHref, FindTheCause } from "./find-the-cause";
import {
  frameChip, frameHref, framePlaces, houseCounts, houseProblemView, houseVerdict, laterNote, nowNextWords, overrideView,
  sinceWords, tileLine,
} from "./frame-status";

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
  /** All off or All on. */
  onHold: (power: "on" | "off") => void;
  /** Resume schedule on a hold's Frames. */
  onResume: (override: Override) => void;
  /** A tile was tapped: its Frame's page takes focus. */
  onOpenFrame?: (frameId: string, event: React.MouseEvent<HTMLAnchorElement>) => void;
  /** What other reads found wrong with the house (a room light in doubt, the photo library), after Central's own. */
  more?: React.ReactNode;
  /** How a tile's menu opens (the catalogue fixes it; the app follows the screen). */
  menuAs?: "auto" | "popup" | "sheet";
  /** Where **Show now** is: "auto", a quick action above the phone switch and the bottom tab below
   * it, by the screen; "tab", the bottom tab alone (the catalogue's phone box in a wide view). */
  showNowIn?: "auto" | "tab";
}

const WALL_HREF = formatRoute({ section: "wall" });
const SHOW_NOW_HREF = formatRoute({ section: "now", flow: "show", step: "scene" });
const overview = (frameId: string) => formatRoute({ section: "wall", id: frameId, tab: "overview" });

/** What a tile's menu opens: nothing is asked of a Node from a Frame view. */
function wallFrames(wall: WallView, props: HomeBoardProps, stale: string | undefined) {
  const { now, onOpenFrame, menuAs } = props;
  return wall.frames.map((place) => {
    const { status } = place;
    const items = [{ label: "Why is this playing?", href: overview(place.frame_id) },
      { label: "Open Frame", href: frameHref(place.frame_id, status) }];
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
 * about it, is one press away); what a person put over the schedule (a display power hold, with **Resume schedule**);
 * each wall, read-only, its Frames as tiles with now and next under it; the quick actions. It
 * judges nothing: every word and severity is domain/frame-status.ts's reading of Central's codes.
 */
export function HomeBoard(props: HomeBoardProps) {
  const { state, now, busy, said, onHold, onResume, more, showNowIn = "auto" } = props;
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
  const names = Object.fromEntries(places.map((place) => [place.frame_id, place.name]));
  const stale = staleSince === null ? undefined : `Can't tell since ${instantWords(staleSince, now)}`;
  const problems = home.house.problems ?? [];
  // Central's list in Central's order: the console neither picks nor sorts.
  const rows = (home.house.frames ?? []).flatMap((frameId) => places.filter((place) => place.frame_id === frameId))
    .map(({ frame_id: id, name, status }) => ({ id, name, href: frameHref(id, status), chip: frameChip(status),
      since: sinceWords(status, now), note: laterNote(status, now) ?? undefined,
      way: <FindTheCause at={status.cause_at ?? null} name={name} /> }));
  // What exists today: display power holds. A takeover and a pause have their banner kinds, and
  // nothing draws them here until their way back exists (slice 3).
  const holds = home.overrides.filter((override) => override.kind === "power-hold");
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
        {holds.map((override) => {
          const view = overrideView(override, names, now);
          return (
            <OverrideBanner key={override.id} kind={view.kind} label={view.label} title={view.title}
              action={{ label: view.back, onAction: () => onResume(override), busy }}>
              <Note>{view.frames}</Note>
            </OverrideBanner>
          );
        })}
      </HeadingLevel>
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
