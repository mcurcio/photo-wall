import { useRef } from "react";
import type * as React from "react";

import type { Action, Asked, FramePlace, HomeView, Override, Problem, SkipKind, WallView } from "../generated/contract";
import { WideOnly } from "../patterns/app-shell";
import { EmptyState } from "../patterns/entity-page";
import { Note } from "../patterns/fact-row";
import { HealthBadge } from "../patterns/health-badge";
import { OverrideBanner } from "../patterns/override-banner";
import { ProblemCard } from "../patterns/problem-card";
import { StatusRows } from "../patterns/status-rows";
import { WallActions } from "../patterns/wall-actions";
import { NowNextStrip, WallMap } from "../patterns/wall-map";
import { WallTile } from "../patterns/wall-tile";
import { POWER } from "../powerWords.js";
import { formatRoute } from "../routes.js";
import { instantWords } from "../timeWords.js";
import { Button } from "../ui/button";
import { Link } from "../ui/link";
import type { MenuItem } from "../ui/menu";
import { HeadingLevel } from "../ui/section";
import { Skeleton } from "../ui/skeleton";
import { Inline, Stack } from "../ui/stack";
import { ASKED_WORDS, lateWords, WALL_ACTION_WORDS } from "./everyday-words";
import { CAUSE_PAGE_WORDS, causeHref, FindTheCause } from "./find-the-cause";
import {
  ACTION_WORDS, frameChip, frameHref, framePlaces, houseCounts, houseProblemView, houseVerdict, laterNote, nowNextWords,
  offeredActions, overrideView, sinceWords, statusVerdict, tileLine,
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
  /** An everyday action from a tile's menu (decision 0036, slice 3): Skip, Previous, Pause or Never show. */
  onAction?: (place: FramePlace, action: Action) => void;
  /** A takeover's **Back to normal** or a pause's **Carry on**: its way back. */
  onEnd?: (override: Override) => void;
  /** Skip or Previous on every Frame of a wall. */
  onWallAction?: (wall: WallView, kind: SkipKind) => void;
  /** Retry an action Central asked and its Frame has not shown by its deadline. */
  onRetry?: (place: FramePlace, asked: Asked) => void;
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

/** One wall's tiles: each Frame's name, its chip, what it is doing, the everyday actions it offers now and
 * where else it leads. Nothing is asked of a Node from a Frame view (decision 0038). */
function wallFrames(wall: WallView, props: HomeBoardProps, stale: string | undefined) {
  const { now, onAction, onOpenFrame, menuAs } = props;
  return wall.frames.map((place) => {
    const { status } = place;
    // What Central says was asked of the Frame and it has not shown yet (`asked`, read from Central:
    // acknowledged, never optimistic).
    const asked = status.asked?.state === "requested" ? ASKED_WORDS[status.asked.action] : undefined;
    // An action is offered only when Central's `can` holds it, and never from a document that is not
    // current: what may be asked now is then not known. A second Skip or Previous while the first is
    // requested is a further step.
    const actions: MenuItem[] = onAction === undefined || stale !== undefined ? []
      : offeredActions(status).map((action) => ({ label: ACTION_WORDS[action], onAction: () => onAction(place, action) }));
    const items: MenuItem[] = [...actions, { label: "Why is this playing?", href: overview(place.frame_id) },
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
          line={tileLine(place, now)} stale={stale} requested={asked}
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
 * about it, is one press away); an everyday action its Frame did not show in time; a display power hold with
 * **Resume schedule**; each wall with **Skip** and **Previous** where Central offers them, its Frames as tiles
 * (each with the everyday actions it offers behind "More") and now and next under it; what plays over the
 * schedule, a Show now with **Back to normal** and a pause with **Carry on**; the quick actions. It
 * judges nothing: every word and severity is domain/frame-status.ts's reading of Central's codes.
 */
export function HomeBoard(props: HomeBoardProps) {
  const { state, now, busy, said, onHold, onResume, onEnd, onWallAction, onRetry, more, showNowIn = "auto" } = props;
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
  // An everyday action its Frame has not shown by its deadline: a card each, from a current read only.
  const late = staleSince !== null ? [] : places.filter((place) => place.status.asked?.state === "late");
  // What a person put over the schedule, each with its way back: a takeover's and a pause's need their callback,
  // and from a read that is not current the banner says what is in force and offers nothing. A banner is named
  // by its kind; where two of a kind stand, each also by its Frames (no two overrides of a kind share a Frame).
  const banners = (overrides: readonly Override[]) => overrides.map((override) => {
    const view = overrideView(override, names, now);
    const twin = home.overrides.filter((other) => other.kind === override.kind).length > 1;
    const back = override.kind === "power-hold" ? () => onResume(override)
      : onEnd === undefined || staleSince !== null ? null : () => onEnd(override);
    return (
      <OverrideBanner key={`${override.kind}:${override.id}`} kind={view.kind} label={twin ? `${view.label}: ${view.frames}` : view.label}
        title={view.title} action={back === null ? undefined : { label: view.back, onAction: back, busy }}>
        <Note>{view.frames}</Note>
      </OverrideBanner>
    );
  });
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
      {late.length > 0 && (
        <Stack label="Actions that did not happen">
          {late.map((place) => <LateAction key={place.frame_id} place={place} busy={busy} onRetry={onRetry} />)}
        </Stack>
      )}
      {/* Each is a part of the page, as a wall is. */}
      <HeadingLevel level={2}>
        <StatusRows title="Frames that need a look" rows={rows} onEmptied={() => word.current?.focus({ preventScroll: true })} />
        {/* Display power holds, each with Resume schedule. */}
        {banners(home.overrides.filter((override) => override.kind === "power-hold"))}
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
            actions={onWallAction === undefined || stale !== undefined ? undefined : (
              <WallActions wall={wall.name} busy={busy} actions={wallKinds(wall).map((kind) => ({
                key: kind, label: WALL_ACTION_WORDS[kind].label, name: WALL_ACTION_WORDS[kind].name(wall.name),
                onAction: () => onWallAction(wall, kind),
              }))} />
            )}
            below={<NowNextStrip now={strip.now} next={strip.next} />} />
        );
      })}
      {/* What plays over the schedule (slice 3): a Show now and a pause, each with its way back, after the walls
          they play on, so the house word and the Frames that need a look stay above the first wall on a phone. */}
      <HeadingLevel level={2}>
        {banners(home.overrides.filter((override) => override.kind !== "power-hold"))}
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
    </Stack>
  );
}

/** The wall-wide actions Central offers on a wall now, Skip first. */
function wallKinds(wall: WallView): SkipKind[] {
  const can = wall.can ?? [];
  return (["next", "previous"] as const).filter((kind) => can.includes(kind === "next" ? "skip" : "previous"));
}

/** An action asked of a Frame that it has not shown by its deadline (`asked` is `late`): a card saying what
 * did not happen, with **Retry** (a new request, which Central takes as that step again) where the action is
 * one a Frame's menu asks again and Central's `can` offers it now; else a link to the Frame (a late Pause,
 * whose pause still stands, or a Frame that stopped answering). */
function LateAction({ place, busy, onRetry }: { place: FramePlace; busy: boolean; onRetry: HomeBoardProps["onRetry"] }) {
  const asked = place.status.asked;
  if (asked == null) return null;
  const again = onRetry !== undefined && (asked.action === "skip" || asked.action === "previous" || asked.action === "pause")
    && (place.status.can ?? []).includes(asked.action);
  return (
    <ProblemCard scope="action" subject={place.name} verdict={statusVerdict(place.status)}
      what={lateWords(asked.action, place.name)} doing={null}
      action={again ? { label: "Retry", onAction: () => { if (!busy) onRetry(place, asked); } }
        : { label: "Open the Frame", href: overview(place.frame_id) }} />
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
