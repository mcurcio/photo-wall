import type * as React from "react";

import type { PlayerVersionView, ReleaseView } from "../../generated/contract";
import { SaveDialog } from "../../patterns/save-dialog";
import { installWords, readinessLine } from "./model";

/** What an Install came to (releases.js `sendInstall`): a refusal and a lost answer in words. */
export type InstallAnswer =
  | { outcome: "done"; install: NonNullable<PlayerVersionView["install"]> }
  | { outcome: "refused"; message: string }
  | { outcome: "unknown"; message: string };

/** Install `version` on the Node with this serial (releases.js `sendInstall` is the one implementation). */
export type SendInstall = (serial: string, version: string) => Promise<InstallAnswer>;

export interface InstallDialogProps {
  node: { serial: string; name: string };
  release: ReleaseView;
  send: SendInstall;
  onClose: () => void;
  /** Taken: what the Node does now, "Hall Node: Installing v0.62.0: …"; left out where its progress shows anyway. */
  onDone?: (words: string) => void;
  /** Answered, whatever the answer: read again. */
  onSent: () => void;
}

/**
 * The one confirmation of Install, on Releases and on the Node's own page: one release on one Node, which
 * restarts (owner, 2026-10-16: "Updates can also be triggered by the Player device and apply only to that
 * device"). A lost answer ends it: nothing is resent.
 */
export function InstallDialog({ node, release, send, onClose, onDone, onSent }: InstallDialogProps): React.JSX.Element {
  const { version } = release;
  const save = async () => {
    const answer = await send(node.serial, version);
    onSent();
    if (answer.outcome === "refused") return answer.message;
    if (answer.outcome === "unknown") return { ended: answer.message };
    onDone?.(`${node.name}: ${installWords(answer.install, version)}.`);
    return null;
  };
  return (
    <SaveDialog title={`Install ${version} on ${node.name}?`} action="Install and restart" onSave={save} onClose={onClose}>
      {() => (
        <>
          <p>{`Only ${node.name} changes: it restarts onto ${version}, and every Frame it drives is blank while it `
            + "restarts. Every other Node keeps its own version."}</p>
          <p>{readinessLine(release)}</p>
        </>
      )}
    </SaveDialog>
  );
}
