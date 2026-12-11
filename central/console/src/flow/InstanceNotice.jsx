import React from "react";
import { scene as sceneWords } from "../showWords.js";

/**
 * What a flow's section says when the route names an instance it cannot show as a
 * step (flow design §6; presentational), by `useFlowInstance`'s place:
 *
 *  - `blocked`: "Unsaved draft for X: Resume or Discard", then "Discarding it opens
 *    Y." with Resume and Discard (a typed or Back URL never replaces a dirty draft);
 *  - `missing`: "Y: This <noun> no longer exists.";
 *  - `unavailable`: "Y can't be edited here: <reason>", then `detail` (what the section can still say
 *    of it, such as a Scene's planning trouble).
 *
 * The last two link back to the section, and open with the target's name (capitalised:
 * it may be "an unknown Scene", routes.js `routeIdName`). Nothing renders for any other
 * place. While
 * `busy` (the draft's write in flight) Discard is disabled.
 *
 * @param {{place: import("./instance.js").Place, draftName: string, targetName: string,
 *          noun: string, unavailableReason?: string, detail?: React.ReactNode, sectionHref: string,
 *          sectionLabel: string, busy?: boolean, onResume: () => void,
 *          onDiscard: () => void}} props
 */
export function InstanceNotice({
  place,
  draftName,
  targetName,
  noun,
  unavailableReason = "",
  detail = null,
  sectionHref,
  sectionLabel,
  busy = false,
  onResume,
  onDiscard,
}) {
  if (place === "blocked") {
    return (
      <div className="notice notice--warn">
        <p>{`Unsaved draft for ${draftName}: Resume or Discard`}</p>
        <p>{`Discarding it opens ${targetName}.`}</p>
        <div className="record__actions">
          <button type="button" className="button--primary" onClick={onResume}>
            Resume
          </button>
          <button type="button" disabled={busy} onClick={onDiscard}>
            Discard
          </button>
        </div>
      </div>
    );
  }
  if (place !== "missing" && place !== "unavailable") {
    return null;
  }
  const named = targetName.charAt(0).toUpperCase() + targetName.slice(1);
  return (
    <div className="notice">
      <p>
        {place === "missing"
          ? `${named}: This ${noun} no longer exists.`
          : `${named} can't be edited here: ${unavailableReason}`}
      </p>
      {place === "unavailable" && detail}
      <a href={sectionHref}>{`Back to ${sectionLabel}`}</a>
    </div>
  );
}

/**
 * The section's way into its flow (flow design §6; presentational): with a dirty
 * draft, "Unsaved draft for X." with "Resume draft (Draft)" and "Discard draft";
 * otherwise the section's New button (`newLabel`, `newRef`). While `busy` (the draft's
 * write in flight) New and Discard draft are disabled.
 *
 * @param {{dirty: boolean, draftName: string, newLabel: string,
 *          newRef?: React.Ref<HTMLButtonElement>, busy?: boolean, onNew: () => void,
 *          onResume: () => void,
 *          onDiscard: (event: React.MouseEvent<HTMLButtonElement>) => void}} props
 */
export function DraftBar({
  dirty,
  draftName,
  newLabel,
  newRef,
  busy = false,
  onNew,
  onResume,
  onDiscard,
}) {
  return (
    <div className="flow__toolbar">
      {dirty ? (
        <>
          <p className="flow__draft-note">{`Unsaved draft for ${draftName}.`}</p>
          <button type="button" className="button--primary" onClick={onResume}>
            Resume draft <span className="flow__draft-word">(Draft)</span>
          </button>
          <button type="button" disabled={busy} onClick={onDiscard}>
            Discard draft
          </button>
        </>
      ) : (
        <button ref={newRef} type="button" className="button--primary" disabled={busy} onClick={onNew}>
          {newLabel}
        </button>
      )}
    </div>
  );
}

/**
 * A Scene handed over to a draft that keeps its own (flow/useSceneHandOver.js;
 * presentational): "Your unsaved draft <drafts> Scene X." and "<action> Scene Y
 * instead" (`onTake`). Nothing renders without an offer.
 *
 * @param {{offered: string|null, current: string, drafts: string, take: "showInstead"|"scheduleInstead",
 *          onTake: () => void}} props `drafts` says what the draft does with its Scene
 *   ("schedules", "shows"); `take` is the words of the button that takes the offer (showWords.json `scene`)
 */
export function OfferedScene({ offered, current, drafts, take, onTake }) {
  if (offered === null) {
    return null;
  }
  return (
    <div className="notice notice--warn">
      <p>
        {current === ""
          ? "Your unsaved draft has no Scene yet."
          : `Your unsaved draft ${drafts} Scene ${current}.`}
      </p>
      <button type="button" onClick={onTake}>
        {sceneWords(take, { id: offered })}
      </button>
    </div>
  );
}

/**
 * A flow running inline for another (flow/handOff.js; presentational): "This <noun> is
 * for <label>. Saving it takes you back there, with it chosen." and "Discard and return
 * to <label>" (`onDiscard`). Nothing renders without a pending hand-off. Not a live
 * region: it describes the page, it does not announce a change.
 *
 * While `busy` (the flow's write in flight) its button is disabled.
 *
 * @param {{handOff: {label: string}|null, noun: string, busy?: boolean,
 *          onDiscard: (event: React.MouseEvent<HTMLButtonElement>) => void}} props
 */
export function HandOffNotice({ handOff, noun, busy = false, onDiscard }) {
  if (handOff === null) {
    return null;
  }
  return (
    <div className="notice">
      <p>{`This ${noun} is for ${handOff.label}. Saving it takes you back there, with it chosen.`}</p>
      <button type="button" disabled={busy} onClick={onDiscard}>
        {`Discard and return to ${handOff.label}`}
      </button>
    </div>
  );
}
