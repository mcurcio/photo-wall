import React from "react";

import { FrameHealthBadges } from "./FrameHealthBadges.jsx";
import { homeCommands } from "./homeCommands.js";
import { MediaPipeline } from "./MediaPipeline.jsx";
import { NeverShowPage } from "./pages/never-show-page.tsx";
import { WeekPage } from "./pages/week-page.tsx";
import { ProgramsRegion } from "./ProgramsRegion.jsx";
import SAMPLES from "./routeSamples.json";
import { RunsRegion } from "./RunsRegion.jsx";
import { SceneFlow } from "./SceneFlow.jsx";
import { SHOW_KEYS } from "./showNowModel.js";
import { SourcesRegion } from "./SourcesRegion.jsx";

/**
 * The Show sections (flow design §6): what is showing and the library behind it.
 *
 * The shell keeps every Show section MOUNTED and hides the ones not current with the
 * HTML `hidden` attribute (rule 2), so a draft in any of them survives a section
 * change, a Wall visit, a poll and a session expiry.
 *
 * R4: this module, and everything it imports, never reaches the Position tab
 * or the Frame page that hosts it; frame health appears only as status badges.
 * tests/test_console_routes_r4.py walks the imports to prove it, and a browser test
 * visits every `samplePaths` entry (routeSamples.json, `show`).
 *
 * @type {ReadonlyArray<import("./Shell.jsx").RouteEntry>}
 */
export const showRoutes = Object.freeze(
  [
    {
      section: "now",
      label: "Now",
      // The Show-now flow (#/now/show/<step>) lives in the Runs region; while it shows a
      // step, the media pipeline is left out (rule 1: one question on screen).
      render: ({ snapshot, route, navigate, recentScene, markDraft }) => (
        <>
          <FrameHealthBadges snapshot={snapshot} />
          <RunsRegion
            snapshot={snapshot}
            route={route}
            navigate={navigate}
            recentScene={recentScene}
            markDraft={markDraft}
          />
          {SHOW_KEYS.fromRoute(route) === null && <MediaPipeline snapshot={snapshot} />}
        </>
      ),
      samplePaths: SAMPLES.show.now,
    },
    {
      section: "scenes",
      label: "Scenes",
      render: ({ snapshot, route, navigate, rememberScene, markDraft, handOffs }) => (
        <section className="showrunner__region" role="region" aria-label="Scenes">
          <h2 className="showrunner__region-title">Scenes</h2>
          <SceneFlow
            snapshot={snapshot}
            route={route}
            navigate={navigate}
            rememberScene={rememberScene}
            markDraft={markDraft}
            handOffs={handOffs}
          />
        </section>
      ),
      samplePaths: SAMPLES.show.scenes,
    },
    {
      // The Never show list (UX spec §4): its own section after Scenes, since `#/scenes/<id>` is a Scene's
      // address. A photo is added from a Frame's menu; here it can show again.
      section: "never-show",
      label: "Never show list",
      ownsHeading: () => true,           // its EntityHeader names it, with the line under it
      render: ({ snapshot }) => <NeverShowPage commands={homeCommands} now={snapshot?.readAt ?? null} />,
      samplePaths: SAMPLES.show["never-show"],
    },
    {
      section: "schedule",
      label: "Schedule",
      // The week page (Power and the week): the week calendar with its Power lane, the
      // Schedules under it, then the rules (the Default Scene, Night off); while the Schedule flow
      // shows a step, the week is left out (rule 1). The page is flat: no card around its cards.
      render: ({ snapshot, route, navigate, recentScene, markDraft }) => {
        const schedules = (
          <ProgramsRegion
            snapshot={snapshot}
            route={route}
            navigate={navigate}
            recentScene={recentScene}
            markDraft={markDraft}
          />
        );
        return <WeekPage snapshot={snapshot} schedules={schedules} hidden={route?.flow !== undefined} />;
      },
      samplePaths: SAMPLES.show.schedule,
    },
    {
      section: "sources",
      label: "Sources",
      render: ({ snapshot, route, navigate, markDraft, handOffs }) => (
        <SourcesRegion
          snapshot={snapshot}
          route={route}
          navigate={navigate}
          markDraft={markDraft}
          handOffs={handOffs}
        />
      ),
      samplePaths: SAMPLES.show.sources,
    },
  ].map(Object.freeze),
);
