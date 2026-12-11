import React, { useEffect, useId, useRef, useState } from "react";

import { equipmentWrites } from "./equipmentApi.js";
import { FactLine } from "./domain/fact-line.tsx";
import {
  BIND_TAKEN,
  DisconnectDialog,
  disconnected,
  disconnectRequest,
  IDENTIFY,
  SET_POSITION,
  useBind,
  useIdentify,
} from "./domain/hdmi-port.tsx";
import { FactRow, Note } from "./patterns/fact-row.tsx";
import { Button } from "./ui/button.tsx";
import { Disclosure } from "./ui/disclosure.tsx";
import { Link } from "./ui/link.tsx";
import { Section } from "./ui/section.tsx";
import {
  bindableOutputs,
  isBound,
  outputLabel,
  playerHandle,
  playerLiveness,
  portName,
} from "./health.js";
import { boundOutput } from "./join.js";
import { BOOT_FACTS_UNAVAILABLE, identifyOffer, panelAtEnrollment, piHref, playerOfNode } from "./players.js";
import { pixelSize } from "./timeWords.js";
import { useSnapshot } from "./useSnapshot.js";

/** Whether `snapshot` still offers a chosen HDMI port: it is still a free one (health.js `bindableOutputs`). */
function stillOffered(choice, snapshot) {
  return bindableOutputs(snapshot).some(
    (option) => option.deviceId === choice.deviceId && option.outputId === choice.outputId,
  );
}

/**
 * Binding facet (Bead 9; slice 2 §6): read the current Player/Output and WRITE
 * bind/unbind. The page says "Pi" and "HDMI port", "connect" and "disconnect"; Central's
 * words (Player, Output, Panel, enrollment) are under Details.
 *
 * Read state comes straight from the Frame's FrameInventory row
 * (`device_id`/`output_id`); the console never invents a Player or Output that
 * the inventory does not carry (design R1). A bound Frame also shows when Central
 * last accepted a report from its Player app (health.js `playerLiveness`), links the Player to its home
 * (the Pi page) and shows the Panel at the Player app's last enrollment (players.js
 * `panelAtEnrollment`, the one wording fleet and Wall share; console DDD §19).
 *
 * Bind, Identify and Disconnect are written once in domain/hdmi-port.tsx: this
 * facet keeps its markup and hands them the one write port (equipmentApi.js `equipmentWrites`)
 * and the snapshot's `refresh`, which follows every write.
 *
 * FRAME-FIRST BINDING. An unbound Frame offers a radiogroup of every bindable
 * Output (health.js `bindableOutputs`: free Outputs only — never bound,
 * no-display or retired ones), Players in registration order. NOTHING is
 * pre-selected, even with one option: the operator chooses. Each candidate offers
 * Identify by the one rule (players.js `identifyOffer`). Choosing captures the Frame
 * generation seen at that moment, and the bind carries exactly that pair and generation
 * (`useBind`). A poll that removes the chosen Output clears the choice and announces it.
 *
 * On success the facet shows "Set its position", which switches the Frame page to its
 * Position tab (pending -> bind -> position). It is the Frame page's Hardware tab
 * (pages/frame-page.tsx).
 *
 * DISCONNECT opens the one confirm (`DisconnectDialog`), which captures the Frame's
 * generation, its Scenes and the Pi's other Frames when it opens. When it closes, focus moves
 * to the output chooser, or to "Disconnect from this Pi" when the refresh failed and the Frame
 * still reads bound.
 *
 * Options are worded by health.js `outputLabel`, whose handle is the device's
 * serial suffix when the App-level boot facts know it (bootFacts.js).
 *
 * @param {{snapshot: object|null, bootFacts?: object|null, frameId: string,
 *          onTab?: (tab: string) => void}} props
 */
export function BindingFacet({ snapshot, bootFacts = null, frameId, onTab }) {
  const { refresh } = useSnapshot();
  const ids = useId();
  const binding = useBind({ writes: equipmentWrites, refresh, snapshot, offered: stillOffered });
  const identifier = useIdentify({ writes: equipmentWrites, refresh });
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
  // A silent Player app links to its box's Pi page, which reads its node layers; the
  // Wall itself makes no node read.
  const silentHref = liveness?.state === "silent" ? piHref(snapshot, frame.device_id) : null;
  const options = bound ? [] : bindableOutputs(snapshot);
  const playerHref = bound ? piHref(snapshot, frame.device_id) : null;
  const output = bound ? boundOutput(snapshot, frameId) : null;
  const observation = output?.observation ?? null;
  const reportedAt = output?.reported_at ?? null;   // the Pi's own report of the Display, once there is one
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
      label: outputLabel(snapshot, bootFacts, option.deviceId, option.outputId, { port: true }),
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

  const busy = binding.busy || identifier.busy;
  const said = binding.said ?? done;
  const identified = identifier.said;
  const display = observation?.connected === true
    ? `Connected, ${pixelSize(observation.width_px, observation.height_px)}`
    : observation?.connected === false ? "None connected" : "Not reported";
  const heard = liveness === null ? "Not known to Photo Wall"
    : liveness.state === "heard" ? "Reporting"
      : liveness.state === "silent" ? "Not heard from lately" : "Started, no report yet";
  return (
    <Section title="Pi and HDMI port">
      {bound ? (
        <>
          <FactRow label="Fed by" tone="set">
            {playerHref === null
              ? `Pi ${playerHandle(bootFacts, frame.device_id)}`
              : <Link href={playerHref}>{`Pi ${playerHandle(bootFacts, frame.device_id)}`}</Link>}
            {` · ${portName(frame.output_id)}`}
          </FactRow>
          <FactRow label="The Pi" tone="reported">
            {heard}
            {liveness?.state === "silent" && silentHref !== null && (
              <>
                {" · "}
                <Link href={silentHref}>See why on its page</Link>
              </>
            )}
          </FactRow>
          <FactRow label={reportedAt === null ? "Display, when the Pi last started" : "Display now"} tone="reported">{display}</FactRow>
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
            <Button ref={headingRef} onClick={openDisconnect}>Disconnect from this Pi</Button>
          </span>
        </>
      ) : (
        <>
          <p className="facet__empty">No Pi feeds this Frame yet.</p>
          <div
            ref={chooserRef}
            className="chooser"
            role="radiogroup"
            aria-label="Choose a Pi and HDMI port"
            tabIndex={-1}
          >
            <p className="chooser__title" aria-hidden="true">
              Choose a Pi and HDMI port
            </p>
            {bootFacts?.unavailable && (
              <p className="chooser__note">
                {`${BOOT_FACTS_UNAVAILABLE}; serials may be out of date.`}
              </p>
            )}
            {options.length === 0 ? (
              <p className="chooser__empty">
                No free HDMI port has a Display connected. Turn on a Pi with its Display plugged
                in; it appears under Hardware.
              </p>
            ) : (
              options.map((option, index) => {
                const livenessId = `${ids}-liveness-${index}`;
                const identifyReasonId = `${ids}-identify-${index}`;
                const identify = identifyOffer(snapshot, option.deviceId, option.outputId);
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
                        aria-describedby={livenessId}
                      />
                      {outputLabel(snapshot, bootFacts, option.deviceId, option.outputId, { port: true })}
                    </label>
                    <span id={livenessId} className="chooser__liveness">
                      {playerLiveness(snapshot, playerOfNode(snapshot, option.deviceId)?.id)?.label}
                    </span>
                    {identify.absent !== true && (
                      <span className="chooser__identify">
                        <button
                          type="button"
                          disabled={!identify.offer || busy}
                          aria-describedby={identify.offer ? undefined : identifyReasonId}
                          onClick={() => identifier.identify(option.deviceId, option.outputId)}
                        >
                          {IDENTIFY}<span className="visually-hidden">{` ${portName(option.outputId)}`}</span>
                        </button>
                        {!identify.offer && (
                          <span id={identifyReasonId} className="chooser__note">{identify.reason}</span>
                        )}
                      </span>
                    )}
                  </div>
                );
              })
            )}
          </div>
          <button
            type="button"
            className="facet__bind"
            onClick={doBind}
            disabled={choice === null || busy}
          >
            {`Connect Frame ${frameId}`}
          </button>
        </>
      )}

      {identified !== null && (
        <p className={identified.tone === "alert" ? "facet__conflict" : "chooser__note"} role={identified.tone}>
          {identified.text}
        </p>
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
