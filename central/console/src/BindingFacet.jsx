import React, { useEffect, useId, useRef, useState } from "react";

import { equipmentWrites } from "./equipmentApi.js";
import { FactLine } from "./domain/fact-line.tsx";
import {
  BIND_TAKEN,
  DisconnectDialog,
  disconnected,
  disconnectRequest,
  SET_POSITION,
  useBind,
} from "./domain/hdmi-port.tsx";
import { portChoice } from "./domain/port-choice.ts";
import { FactRow, Note } from "./patterns/fact-row.tsx";
import { Button } from "./ui/button.tsx";
import { Disclosure } from "./ui/disclosure.tsx";
import { Link } from "./ui/link.tsx";
import { Section } from "./ui/section.tsx";
import {
  bindableOutputs,
  isBound,
  playerLiveness,
  playerSerial,
  portName,
} from "./health.js";
import { boundOutput } from "./join.js";
import { BOOT_FACTS_UNAVAILABLE, nodeName, panelAtEnrollment, piHref, playerOfNode } from "./players.js";
import { pixelSize } from "./timeWords.js";
import { useSnapshot } from "./useSnapshot.js";

const CHOOSE = "Choose which Node and HDMI port feeds this Frame";

/** Whether `snapshot` still offers a chosen HDMI port: it is still a free one (health.js `bindableOutputs`). */
function stillOffered(choice, snapshot) {
  return bindableOutputs(snapshot).some(
    (option) => option.deviceId === choice.deviceId && option.outputId === choice.outputId,
  );
}

/**
 * The Frame's Hardware tab: which Node and HDMI port feed this Frame, and the one place that is
 * changed (connect, disconnect). Central's own words (Player, Output, Panel, enrollment) are under
 * Details. Bind and Disconnect are written once in domain/hdmi-port.tsx: this facet keeps its markup
 * and hands them the one write port (equipmentApi.js `equipmentWrites`) and the snapshot's `refresh`,
 * which follows every write.
 *
 * A bound Frame links to its Node's page, where the Node, its Player and the port say how they are:
 * nothing here repeats it. It also shows the Display the Node reports there.
 *
 * An unbound Frame offers a radiogroup of every bindable Output (health.js `bindableOutputs`: free
 * ones only), Players in registration order, each choice saying by itself which one it is
 * (domain/port-choice.ts). NOTHING is pre-selected, even with one option: the operator chooses.
 * Choosing captures the Frame generation seen at that moment, and the bind carries exactly that pair
 * and generation (`useBind`). A poll that removes the chosen Output clears the choice and announces it.
 * On success the facet shows "Set its position", which switches the page to its Position tab.
 *
 * DISCONNECT opens the one confirm (`DisconnectDialog`), which captures the Frame's generation, its
 * Scenes and the Node's other Frames when it opens. When it closes, focus moves to the chooser, or to
 * "Disconnect from this Node" when the refresh failed and the Frame still reads bound.
 *
 * @param {{snapshot: object|null, bootFacts?: object|null,
 *          hosts?: import("./domain/hosts-read.ts").HostsRead|null, frameId: string,
 *          onTab?: (tab: string) => void}} props
 */
export function BindingFacet({ snapshot, bootFacts = null, hosts = null, frameId, onTab }) {
  const { refresh } = useSnapshot();
  const ids = useId();
  const binding = useBind({ writes: equipmentWrites, refresh, snapshot, offered: stillOffered });
  // A refused bind's words.
  const [message, setMessage] = useState(/** @type {string|null} */ (null));
  // The line a taken Disconnect leaves.
  const [done, setDone] = useState(/** @type {string|null} */ (null));
  // The open Disconnect, captured when it opened.
  const [disconnecting, setDisconnecting] = useState(
    /** @type {import("./domain/hdmi-port.tsx").DisconnectRequest|null} */ (null),
  );
  // Focus after a Disconnect closes: the chooser when it rendered, else this button.
  const headingRef = useRef(/** @type {HTMLButtonElement|null} */ (null));
  const chooserRef = useRef(/** @type {HTMLDivElement|null} */ (null));

  const frames = snapshot?.inventory?.frames ?? [];
  const frame = frames.find((candidate) => candidate.id === frameId);
  const bound = isBound(frame);
  const player = bound ? playerOfNode(snapshot, frame.device_id) : null;
  const liveness = player === null ? null : playerLiveness(snapshot, player.id);
  const options = bound ? [] : bindableOutputs(snapshot);
  const nodeHref = bound ? piHref(snapshot, frame.device_id, frame.output_id) : null;
  const fedBy = bound
    ? `${nodeName(frame.device_id, playerSerial(bootFacts, frame.device_id))}, ${portName(frame.output_id)}` : null;
  const output = bound ? boundOutput(snapshot, frameId) : null;
  const observation = output?.observation ?? null;
  const reportedAt = output?.reported_at ?? null;   // the Node's own report of the Display, once there is one
  const enrolledAt = player?.last_seen ?? null;

  // A snapshot that shows the Frame bound (another operator's bind) clears the choice silently.
  const { choice, choose } = binding;
  useEffect(() => {
    if (bound && choice !== null) choose(null);
  }, [bound, choice, choose]);

  const pick = (option) => {
    if (frame == null) {
      return;
    }
    setMessage(null);
    setDone(null);
    choose({
      frameId,
      deviceId: option.deviceId,
      outputId: option.outputId,
      label: portChoice(hosts, bootFacts, option.deviceId, option.outputId).named,
      generation: frame.generation,
    });
  };

  const doBind = async () => {
    setMessage(null);
    setDone(null);
    setMessage(await binding.bind());
  };

  const openDisconnect = () => {
    const request = disconnectRequest(snapshot, bootFacts, frameId);
    if (request === null) {
      return;
    }
    setMessage(null);
    setDone(null);
    setDisconnecting(request);
  };

  const closeDisconnect = (taken) => {
    const closed = disconnecting;
    setDisconnecting(null);
    if (taken && closed !== null) {
      setDone(disconnected(closed));
      binding.forget(closed.frameId);
    }
  };

  const said = binding.said ?? done;
  const display = observation?.connected === true
    ? `Connected, ${pixelSize(observation.width_px, observation.height_px)}`
    : observation?.connected === false ? "None connected" : "Not reported";
  return (
    <Section title="Node and HDMI port">
      {bound ? (
        <>
          <FactRow label="Fed by" tone="set">
            {nodeHref === null ? fedBy : <Link href={nodeHref}>{fedBy}</Link>}
          </FactRow>
          <FactRow label={reportedAt === null ? "Display, when the Node last started" : "Display now"} tone="reported">{display}</FactRow>
          <Disclosure summary="Details">
            <FactRow label="Player" tone="set">{player?.id ?? "Not known to Photo Wall"}</FactRow>
            <FactRow label="Output" tone="set">{frame.output_id}</FactRow>
            <FactRow label="Player reports" tone="reported">{liveness?.label ?? "Player not in the inventory"}</FactRow>
            <FactLine label="Panel" fact={panelAtEnrollment(observation, snapshot?.inventory?.read_at, enrolledAt, reportedAt)} />
          </Disclosure>
          {binding.taken === frameId && (
            <div role="status">
              <Note>{BIND_TAKEN}</Note>
              <Button variant="primary" onClick={() => onTab?.("position")}>{SET_POSITION}</Button>
            </div>
          )}
          <span>
            <Button ref={headingRef} onClick={openDisconnect}>Disconnect from this Node</Button>
          </span>
        </>
      ) : (
        <>
          <p className="facet__empty">No Node feeds this Frame yet.</p>
          <div
            ref={chooserRef}
            className="chooser"
            role="radiogroup"
            aria-label={CHOOSE}
            tabIndex={-1}
          >
            <p className="chooser__title" aria-hidden="true">
              {CHOOSE}
            </p>
            {bootFacts?.unavailable && (
              <p className="chooser__note">
                {`${BOOT_FACTS_UNAVAILABLE}; serials may be out of date.`}
              </p>
            )}
            {options.length === 0 ? (
              <p className="chooser__empty">
                No free HDMI port has a Display connected. Turn on a Node with its Display plugged
                in; it appears under Hardware.
              </p>
            ) : (
              options.map((option, index) => {
                const offered = portChoice(hosts, bootFacts, option.deviceId, option.outputId);
                const reachId = `${ids}-reach-${index}`;
                const selected =
                  choice !== null &&
                  choice.deviceId === option.deviceId &&
                  choice.outputId === option.outputId;
                return (
                  <div key={`${option.deviceId}/${option.outputId}`} className="chooser__option">
                    <label className="chooser__label">
                      <input
                        type="radio"
                        name={`${ids}-output`}
                        checked={selected}
                        onChange={() => pick(option)}
                        aria-describedby={offered.reach === null ? undefined : reachId}
                      />
                      {offered.label}
                    </label>
                    {offered.reach !== null && <span id={reachId} className="chooser__reach">{offered.reach}</span>}
                  </div>
                );
              })
            )}
          </div>
          <button
            type="button"
            className="facet__bind"
            onClick={doBind}
            disabled={choice === null || binding.busy}
          >
            {`Connect Frame ${frameId}`}
          </button>
        </>
      )}

      {said !== null && <p className="chooser__status" role="status">{said}</p>}
      {message != null && (
        <p className="facet__conflict" role="alert">
          {message}
        </p>
      )}
      {disconnecting !== null && (
        <DisconnectDialog
          key={disconnecting.frameId}
          request={disconnecting}
          writes={equipmentWrites}
          refresh={refresh}
          onClose={closeDisconnect}
          finalFocus={() => chooserRef.current ?? headingRef.current}
        />
      )}
    </Section>
  );
}
