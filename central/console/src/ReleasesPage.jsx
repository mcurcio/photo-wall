import React, { useMemo, useRef, useState } from "react";

import { useConfirm } from "./ConfirmAction.jsx";
import { installOnPlayer } from "./domain/releases/api";
import { FactLine } from "./domain/fact-line.tsx";
import {
  deployable, installWords, versionRows, readinessLine, refusalWords, releaseRows, updateTarget,
} from "./domain/releases/model";
import { clock, fact } from "./facts.js";
import { answerLost, sendCatalogCheck, useReleaseRead } from "./releases.js";
import { formatRoute } from "./routes.js";
import { Note } from "./patterns/fact-row.tsx";
import { RecordRow, RecordRows } from "./patterns/record-rows.tsx";
import { UNKNOWN_MESSAGE } from "./sendOutcome.js";
import { Button } from "./ui/button.tsx";
import { Disclosure } from "./ui/disclosure.tsx";
import { Field } from "./ui/field.tsx";
import { Link } from "./ui/link.tsx";
import { Section } from "./ui/section.tsx";
import { Select } from "./ui/select.tsx";
import { Inline, Stack } from "./ui/stack.tsx";

/** "Release read as of <time>", whether its last refresh failed, or why it has no answer. */
function ReadLine({ releases }) {
  // role=status with aria-busy while a read is in flight: busy clears only once the read is
  // settled, matching the snapshot status in the shell.
  const status = { role: "status", "aria-label": "Release read", "aria-busy": releases.busy ? "true" : undefined };
  if (releases.read === null) {
    return releases.error === null
      ? <p className="player__read-time" {...status}>Release read: not read yet</p>
      : (
        <div className="player__read-time" {...status}>
          <FactLine label="Release read" fact={fact({ kind: "unknown", why: `Central did not answer (${releases.error.code})` })} />
        </div>
      );
  }
  return (
    <p className="player__read-time" {...status}>
      {typeof releases.readAt === "number" ? `Release read as of ${clock(releases.readAt)}` : "Release read time not served"}
      {releases.error !== null && ", refresh failed"}
    </p>
  );
}

/**
 * One Node's Install: a release Central may put on (newest first) and the button that opens
 * the one confirmation. Install changes this Node only (owner, 2026-10-16: "Updates can also be
 * triggered by the Player device and apply only to that device").
 */
function InstallControl({ read, row, onInstall }) {
  const choices = read.releases.filter(deployable);
  const [version, setVersion] = useState(() => updateTarget(read) ?? choices[0]?.version ?? "");
  if (choices.length === 0) return <Note>No release can be installed yet.</Note>;
  return (
    <Inline>
      <Field label={`Release for ${row.name}`}>
        <Select value={version} onChange={setVersion}
          options={choices.map((release) => ({ value: release.version, label: release.version }))} />
      </Field>
      <Button onClick={(event) => onInstall(event, row, version)}>{`Install on ${row.name}…`}</Button>
    </Inline>
  );
}

/** Every Node with the release it starts next, its previous, an install's progress and what its host reported. */
function NodesSection({ read, onInstall }) {
  const rows = versionRows(read);
  if (rows.length === 0) return <Note>Central knows no Node yet.</Note>;
  return (
    <RecordRows label="Nodes">
      {rows.map((row) => (
        <RecordRow key={row.serial} name={row.name} state={`starts ${row.version}`}
          lines={[`Running: ${row.running}`, row.previous === null ? null : `Previous: ${row.previous}`]}>
          {row.wentBack !== null && <p className="m-0">{row.wentBack}</p>}
          {row.install !== null && <Note live>{row.install}</Note>}
          <InstallControl read={read} row={row} onInstall={onInstall} />
        </RecordRow>
      ))}
    </RecordRows>
  );
}

/**
 * The releases Central observed: one row per version, newest first, each with its readiness and
 * the Nodes that start it next, and one verb, "Put vX on the wall…", which opens Update the wall
 * for it (the one confirmation lives there). A Rejected release has none.
 */
function CatalogSection({ read, checking, onCheck }) {
  const rows = releaseRows(read);
  return (
    <Stack>
      <Inline>
        <Button onClick={onCheck} disabled={checking}>
          {checking ? "Checking GitHub releases…" : "Check GitHub releases now"}
        </Button>
      </Inline>
      {rows.length === 0 ? <Note>GitHub releases has reported no node release yet.</Note> : (
        <RecordRows label="Release catalog">
          {rows.map((row) => (
            <RecordRow key={row.version} name={row.version} label={`Release ${row.version}`}
              state={row.bootedBy.length > 0 ? `Started next by ${row.bootedBy.join(", ")}` : undefined}
              lines={[
                row.prerelease ? "Pre-release: listed, not downloaded ahead" : null,
                row.isDefault ? "Newest ready: a Node with no version of its own starts it" : null,
              ]}>
              <FactLine label="Download" suffix="not proof a Node holds it" fact={row.readiness === null
                ? fact({ kind: "unknown", why: "Central did not serve whether it is downloaded" })
                : fact({ kind: "set", value: row.readiness })} />
              {row.contents !== null && <Disclosure summary="Contents"><Note>{row.contents}</Note></Disclosure>}
              {row.deployable && (
                <Link href={formatRoute({ section: "releases", flow: "update", id: row.version })} alone>
                  {`Put ${row.version} on the wall…`}
                </Link>
              )}
            </RecordRow>
          ))}
        </RecordRows>
      )}
    </Stack>
  );
}

/**
 * The release sections: one read feeds them all (releases.js `useReleaseRead`); Install sends
 * one request for one Node.
 */
function ReleaseRecords() {
  const releases = useReleaseRead();
  // This page's unanswered "Check GitHub releases now" (releases.js `HeldCheck`).
  const checkRef = useRef(false);
  const [checking, setChecking] = useState(false);
  const heldCheck = useMemo(() => ({
    get: () => checkRef.current,
    set: (value) => {
      checkRef.current = value;
      setChecking(value);
    },
  }), []);
  const { open, setStatus, confirmation } = useConfirm(null);

  const onInstall = (event, row, version) => {
    const release = releases.read?.releases.find((each) => each.version === version);
    if (release === undefined) {
      setStatus("Install unavailable: Central no longer lists this release.");
      return;
    }
    open(event, {
      key: `install-${row.serial}-${version}`,
      title: `Install ${version} on ${row.name}?`,
      body: (
        <>
          <p>{`Only ${row.name} changes: it restarts onto ${version}, and every Frame it drives is blank while it `
            + "restarts. Every other Node keeps its own version."}</p>
          <p>{readinessLine(release)}</p>
        </>
      ),
      confirmLabel: "Install and restart",
      run: async () => {
        const answer = await installOnPlayer(row.serial, { version });
        void releases.refresh();
        if (answer.ok) return { state: "done", message: `${row.name}: ${installWords(answer.started.install, version)}.` };
        return answerLost(answer.error) ? { state: "unknown", message: UNKNOWN_MESSAGE }
          : { state: "refused", message: refusalWords(answer.error) };
      },
    });
  };

  const onCheck = async () => {
    const outcome = await sendCatalogCheck(heldCheck);
    void releases.refresh();
    setStatus(outcome.message);
  };

  const { read, readAt } = releases;
  const target = updateTarget(read);
  return (
    <>
      <ReadLine releases={releases} />
      {target !== null && (
        <Link href={formatRoute({ section: "releases", flow: "update", id: target })} alone>Update the wall…</Link>
      )}
      {confirmation("roster__status-line")}
      {read !== null && (
        <>
          <Section title="Nodes" resetKey={readAt}>
            <NodesSection read={read} onInstall={onInstall} />
          </Section>
          <Section title="Release catalog" resetKey={readAt}>
            <CatalogSection read={read} checking={checking} onCheck={onCheck} />
          </Section>
        </>
      )}
    </>
  );
}

/**
 * Fleet › Releases: the releases Central observed and downloads by itself, and a version per
 * Node (Q2 A, 2026-10-16): each Node starts its own version, or the newest ready release when
 * it has none; Install puts a release on one Node, Update the wall on every Node.
 */
export function ReleasesPage() {
  return (
    <Stack>
      <ReleaseRecords />
    </Stack>
  );
}
