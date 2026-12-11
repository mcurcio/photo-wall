import React from "react";

import { useSourcesInDoubt } from "./domain/room-lights/use-sources-in-doubt.ts";
import { homeCommands } from "./homeCommands.js";
import { useLibraryConnections } from "./libraryApi.js";
import { HomePage } from "./pages/home-page.tsx";
import { readinessRecoveryFrames } from "./readinessRecovery.js";
import SAMPLES from "./routeSamples.json";

// How often Home re-reads the photo library connections while it is shown.
const LIBRARY_CADENCE_MS = 15000;

/**
 * Home with what it lists beside Central's own problems (decision 0036, "What Home replaces"): the
 * photo library connections that need a look, the room lights Central is in doubt of and the photo
 * app's reports, read here, and Home's writes (homeCommands.js), handed in here, so the page and
 * its domain components name neither a legacy read nor a write of another owner.
 */
function HomeWithReads({ snapshot, refresh, refreshFailed, wall, hosts, bootFacts }) {
  const library = useLibraryConnections({ cadenceMs: LIBRARY_CADENCE_MS });
  const sources = useSourcesInDoubt();
  return (
    <HomePage snapshot={snapshot} refresh={refresh} refreshFailed={refreshFailed} commands={homeCommands}
      hosts={hosts} bootFacts={bootFacts} library={library} sources={sources} lightNames={sources.names}
      readiness={readinessRecoveryFrames(snapshot)} onVisitFrame={wall.prepareVisit} />
  );
}

/**
 * The neutral section (flow design §6): Home, which belongs to neither side. It shows every Frame's
 * status and links to the Wall; like the Show sections it never imports the Frame page or its live
 * adjustment (R4; tests/test_console_routes_r4.py). The shell mounts it only while it is current.
 *
 * @type {ReadonlyArray<import("./Shell.jsx").RouteEntry>}
 */
export const neutralRoutes = Object.freeze(
  [
    {
      section: "home",
      label: "Home",
      render: ({ snapshot, refresh, refreshFailed, wall, hosts, bootFacts }) => (
        <HomeWithReads snapshot={snapshot} refresh={refresh} refreshFailed={refreshFailed} wall={wall} hosts={hosts}
          bootFacts={bootFacts} />
      ),
      samplePaths: SAMPLES.neutral.home,
    },
  ].map(Object.freeze),
);
