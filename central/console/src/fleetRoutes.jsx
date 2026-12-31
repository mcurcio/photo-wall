import React from "react";

import { equipmentWrites } from "./equipmentApi.js";
import { askReboot } from "./fleetCommands.js";
import { HardwarePage } from "./pages/hardware-page.tsx";
import { NodePage } from "./pages/node-page.tsx";
import { sendInstall, useReleaseRead } from "./releases.js";
import { ReleasesPage } from "./ReleasesPage.jsx";
import SAMPLES from "./routeSamples.json";
import { UpdateWallPage } from "./UpdateWallPage.jsx";

/**
 * One Node's page as its route hosts it: the Releases read (the version it starts next), then the page with
 * the shell's reads, the fleet's one way to ask a reboot (fleetCommands.js `askReboot`) and the
 * equipment writes (equipmentApi.js `equipmentWrites`). It composes; it computes nothing.
 *
 * @param {{deviceId: string, part?: string, snapshot: object|null, bootFacts: object|null, hosts: object|null,
 *          refresh: () => Promise<unknown>}} props
 */
function NodeRoute({ deviceId, part, snapshot, bootFacts, hosts, refresh }) {
  const releases = useReleaseRead();
  return (
    <NodePage deviceId={deviceId} part={part} snapshot={snapshot} bootFacts={bootFacts} hosts={hosts} refresh={refresh}
      askReboot={askReboot} writes={equipmentWrites} releases={releases} install={sendInstall} />
  );
}

/**
 * The fleet sections (console by domain § Fleet): Hardware (`#/hardware`: Central's own
 * state, then the Nodes; and one Node's page `#/hardware/<device-id>[/<part>]`, its name the page's own
 * heading); and Releases (`#/releases`, Part E §25), the home of the fleet-wide release
 * aggregates, with its Update the wall journey (`#/releases/update/<tag>[/skip/<player-id>…]`,
 * §25a). Like the Wall sections, the shell mounts them ONLY while current, so a Node's page's own
 * read and the release read stop when the operator leaves them. Like the Show and neutral
 * sections they never reach the Frame page or its live adjustment (R4;
 * tests/test_console_routes_r4.py): a Frame appears here only as a link to its home on the Wall.
 *
 * @type {ReadonlyArray<import("./Shell.jsx").RouteEntry>}
 */
export const fleetRoutes = Object.freeze(
  [
    {
      section: "hardware",
      label: "Hardware",
      ownsHeading: (route) => route.id !== undefined,
      render: ({ snapshot, bootFacts, route, hosts, central, refresh }) =>
        route.id === undefined ? (
          <HardwarePage snapshot={snapshot} bootFacts={bootFacts} hosts={hosts} health={central} />
        ) : (
          <NodeRoute key={route.id} deviceId={route.id} part={route.part} snapshot={snapshot}
            bootFacts={bootFacts} hosts={hosts} refresh={refresh} />
        ),
      samplePaths: SAMPLES.fleet.hardware,
    },
    {
      section: "releases",
      label: "Releases",
      render: ({ snapshot, bootFacts, hosts, route, navigate }) =>
        route.flow === "update" ? (
          <UpdateWallPage key={route.id} tag={route.id}
            skipped={route.skipped ?? []} snapshot={snapshot}
            bootFacts={bootFacts} hosts={hosts} navigate={navigate} />
        ) : (
          <ReleasesPage />
        ),
      samplePaths: SAMPLES.fleet.releases,
    },
  ].map(Object.freeze),
);
