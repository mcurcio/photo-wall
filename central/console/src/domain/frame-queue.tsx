import { useState } from "react";

import { CONSTANTS, type FrameQueueRead, type FrameQueues, type QueueEdit, type QueueItem } from "../generated/contract";
import { Note } from "../patterns/fact-row";
import { MediaGrid } from "../patterns/media-grid";
import { OverrideBanner } from "../patterns/override-banner";
import { RecordRow, RecordRows } from "../patterns/record-rows";
import { type Outcome, RemoveDialog, SaveDialog } from "../patterns/save-dialog";
import { UndoToast } from "../patterns/undo-toast";
import { SCENE } from "../showWords.js";
import { captureDay, countWords, minuteTime } from "../timeWords.js";
import { Button } from "../ui/button";
import { Field } from "../ui/field";
import { Menu, type MenuItem } from "../ui/menu";
import { Section } from "../ui/section";
import { SegmentedControl } from "../ui/segmented-control";
import { Select } from "../ui/select";
import { Sheet } from "../ui/sheet";
import { Skeleton } from "../ui/skeleton";
import { ActionRow, Stack } from "../ui/stack";
import { itemLine, itemName, picksWords, queueOnTop } from "./frame-queue-words";
import { PHOTO_LENGTHS, photoLength } from "./photo-length";
import type { SourceChoice } from "./source-choices";
import type { PoolItem } from "./source-pool-view";
import { thumbnailHref } from "./thumbnail";

export const UP_NEXT = "Up next";

type Change = QueueEdit["changes"][number];

/** What can be asked of the queue; each answers null when it was done, else why not, in words. */
export interface QueueAsks {
  skip: () => Promise<string | null>;
  backToNormal: () => Promise<string | null>;
  edit: (queue: FrameQueueRead, changes: Change[], not: string) => Promise<string | null>;
  show: (source: string, seconds: number, lasts: number | null) => Promise<string | null>;
}

/** The first photos of a saved Photo source, and more; null while none are read. */
export interface PhotosRead { photos: readonly PoolItem[] | null; failed: boolean; onMore?: () => void; busy: boolean }

export interface FrameQueueProps {
  frameName: string;
  /** Null until it was first read. */
  view: FrameQueues | null;
  /** Central did not answer the last read: what is shown is as last read. */
  failed: boolean;
  /** Central's time of the page's snapshot. */
  now: number | null;
  sources: readonly SourceChoice[];
  asks: QueueAsks;
  /** Reads a Photo source's photos for the sheet they are picked from. */
  usePhotos: (sourceRef: string | null) => PhotosRead;
  /** A photo's thumbnail address: Central's own (the default); the catalogue draws its own. */
  thumbnail?: (assetId: string) => string;
}

type Open = { kind: "add" | "show" | "clear" } | { kind: "stays"; item: QueueItem } | null;

/** A photo taken out a moment ago: whose queue it was in, and what it came before; null: it was the last. */
interface Taken { queue: FrameQueueRead; item: QueueItem; next: string | null }

/**
 * A Frame's queue (decision 0067): the photo its Node shows now and the ones that follow, each with who put it
 * there, as the Node says; what may be done to them; and a Show now over it with its way back. Nothing is drawn
 * for a Frame whose Node has no Photo source. The page reads and asks; this is what a story draws.
 */
export function FrameQueue({ frameName, view, failed, now, sources, asks, usePhotos, thumbnail = thumbnailHref }: FrameQueueProps) {
  const [open, setOpen] = useState<Open>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const [taken, setTaken] = useState<Taken | null>(null);
  const ask = async (request: Promise<string | null>) => {
    setBusy(true);
    setSaid(await request);
    setBusy(false);
  };
  if (view === null) {
    return failed ? <Section title={UP_NEXT}><Note>Central did not answer.</Note></Section>
      : <Section title={UP_NEXT}><Skeleton /></Section>;
  }
  if (view.state === "none") return null;
  const queue = queueOnTop(view.queues ?? []);
  if (view.state === "not-reached" || queue === null) {
    return (
      <Section title={UP_NEXT}>
        <Note>{view.state === "not-reached"
          ? `Central can't ask the Node now, so what comes next on ${frameName} is not known here. The Node goes on by itself.`
          : "The Node has not started its queue yet."}</Note>
      </Section>
    );
  }
  // A Show now takes the Frame once its first photo is ready; until then the everyday queue plays on.
  const over = (view.queues ?? []).find((each) => each.kind === "show-now");
  const close = () => setOpen(null);
  const takeOut = async (item: QueueItem, next: QueueItem | undefined) => {
    setBusy(true);
    const refused = await asks.edit(queue, [{ do: "remove", items: [item.id] }], "Not taken out");
    setBusy(false);
    setSaid(refused);
    if (refused === null) setTaken({ queue, item, next: next?.id ?? null });
  };
  const putBack = ({ queue: from, item, next }: Taken) => {
    setTaken(null);
    if (item.photo === null) return;
    void ask(asks.edit(from, [{ do: "add", asset_ids: [item.photo.asset_id], stays: item.stays,
      to: next === null ? { at: "last" } : { at: "before", item: next } }], "Not put back"));
  };
  const photos = picksWords(queue);
  return (
    <Section title={UP_NEXT}>
      <Stack>
        <ActionRow more={<Menu label={`More actions for what comes next on ${frameName}`} items={[
          { label: "Show another Photo source…", onAction: () => setOpen({ kind: "show" }) },
          ...(queue.items.length > 0 ? [{ label: "Take every photo out…", onAction: () => setOpen({ kind: "clear" }) }] : []),
        ]} />}>
          {queue.on_screen && <Button disabled={busy} onClick={() => void ask(asks.skip())}>Skip</Button>}
          <Button onClick={() => setOpen({ kind: "add" })}>Add photos…</Button>
        </ActionRow>
        {over !== undefined && (
          <OverrideBanner kind="takeover" label="Show now" title={overWords(over)}
            action={{ label: "Back to normal", busy, onAction: () => void ask(asks.backToNormal()) }} />
        )}
        {failed && <Note>Central did not answer: this is as last read.</Note>}
        {!queue.on_screen && <Note>{queue.up === null ? "The Node is getting the next photo ready."
          : "Something else plays on this Frame now. These photos wait until it ends."}</Note>}
        {photos !== null && <Note>{photos}</Note>}
        {said !== null && <Note live>{said}</Note>}
        <RecordRows label={`${UP_NEXT} on ${frameName}`} ordered>
          {queue.up !== null && <ItemRow item={queue.up} state={queue.on_screen ? "Now" : "Waits"} thumbnail={thumbnail} />}
          {queue.items.map((item, index) => (
            <ItemRow key={item.id} item={item} thumbnail={thumbnail} actions={itemActions(queue, index, {
              edit: (changes, not) => void ask(asks.edit(queue, changes, not)),
              onStays: () => setOpen({ kind: "stays", item }),
              onTakeOut: () => void takeOut(item, queue.items[index + 1]),
            })} />
          ))}
        </RecordRows>
        <Note>{`Each photo shows for ${photoLength(queue.seconds)}. The Node adds more by itself when fewer than ${queue.tops_up_below} are left.`}</Note>
      </Stack>
      {open?.kind === "add" && (
        <AddPhotosSheet sources={sources} usePhotos={usePhotos} onClose={close}
          onAdd={(ids, at) => asks.edit(queue, [{ do: "add", asset_ids: ids, to: { at } }], "Not added")} />
      )}
      {open?.kind === "show" && <ShowSourceDialog sources={sources} seconds={queue.seconds} now={now} onShow={asks.show} onClose={close} />}
      {open?.kind === "stays" && (
        <StaysDialog item={open.item} usual={queue.seconds} onClose={close}
          onSave={(stays) => asks.edit(queue, [{ do: "stay", item: open.item.id, stays, crop: open.item.crop }], "Not changed")} />
      )}
      {open?.kind === "clear" && (
        <RemoveDialog name="every photo that comes next" onClose={close}
          what="The photo showing now stays. The Node then picks the next ones by itself."
          onRemove={() => asks.edit(queue, [{ do: "clear" }], "Not taken out")} />
      )}
      {taken !== null && (
        <UndoToast key={taken.item.id} message={`${itemName(taken.item)}: taken out.`} onExpire={() => setTaken(null)}
          onUndo={taken.item.photo === null ? undefined : () => putBack(taken)} />
      )}
    </Section>
  );
}

function overWords({ on_top: onTop, until }: FrameQueueRead): string {
  if (!onTop) return "Getting another Photo source ready";
  return `Another Photo source${until === null ? ", until Back to normal" : ` until ${minuteTime(until)}`}`;
}

function ItemRow({ item, state, actions, thumbnail }: {
  item: QueueItem; state?: string; actions?: readonly MenuItem[]; thumbnail: (assetId: string) => string;
}) {
  const name = itemName(item);
  return (
    <RecordRow name={name} state={state} lines={[itemLine(item)]}
      picture={item.photo === null ? null : { src: thumbnail(item.photo.asset_id), alt: "" }}
      action={actions === undefined ? undefined : <Menu face="dots" label={`More actions for ${name}`} items={actions} />} />
  );
}

/** What may be done to the item at `index`: it is moved by its neighbours' ids, which a queue keeps. */
function itemActions({ items }: FrameQueueRead, index: number, { edit, onStays, onTakeOut }: {
  edit: (changes: Change[], not: string) => void; onStays: () => void; onTakeOut: () => void;
}): MenuItem[] {
  const { id } = items[index];
  const move = (to: Extract<Change, { do: "move" }>["to"]) => () => edit([{ do: "move", items: [id], to }], "Not moved");
  return [
    ...(index > 0 ? [{ label: "Show it next", onAction: move({ at: "first" }) }] : []),
    ...(index > 1 ? [{ label: "Move up", onAction: move({ at: "before", item: items[index - 1].id }) }] : []),
    ...(index < items.length - 1 ? [{ label: "Move down", onAction: move({ at: "after", item: items[index + 1].id }) }] : []),
    { label: "How long it shows…", onAction: onStays },
    { label: "Take it out", onAction: onTakeOut },
  ];
}

const USUAL = "usual";

function StaysDialog({ item, usual, onSave, onClose }: {
  item: QueueItem; usual: number; onSave: (stays: number | null) => Outcome; onClose: () => void;
}) {
  const [stays, setStays] = useState(item.stays === null ? USUAL : String(item.stays));
  const lengths = item.stays === null || PHOTO_LENGTHS.some((each) => each === item.stays) ? [...PHOTO_LENGTHS]
    : [...PHOTO_LENGTHS, item.stays].sort((a, b) => a - b);
  return (
    <SaveDialog title={itemName(item)} action="Save" onClose={onClose} onSave={() => onSave(stays === USUAL ? null : Number(stays))}>
      {({ busy, edited }) => (
        <Field label="Shows for">
          <Select value={stays} disabled={busy} onChange={(next) => { setStays(next); edited(); }}
            options={[{ value: USUAL, label: `As the others (${photoLength(usual)})` },
              ...lengths.map((each) => ({ value: String(each), label: photoLength(each) }))]} />
        </Field>
      )}
    </SaveDialog>
  );
}

/** How long a Show now may be asked for; "" until Back to normal. */
const LASTS = [900, 3600, 3 * 3600, 6 * 3600, 86400] as const;

function ShowSourceDialog({ sources, seconds, now, onShow, onClose }: {
  sources: readonly SourceChoice[]; seconds: number; now: number | null; onShow: QueueAsks["show"]; onClose: () => void;
}) {
  const [source, setSource] = useState<string | null>(null);
  const [each, setEach] = useState(String(PHOTO_LENGTHS.some((length) => length === seconds) ? seconds : CONSTANTS.OWN_SECONDS_DEFAULT));
  const [lasts, setLasts] = useState("3600");
  return (
    <SaveDialog title="Show another Photo source" action={SCENE.showNow} ready={source !== null} onClose={onClose}
      onSave={() => onShow(source as string, Number(each), lasts === "" ? null : Number(lasts))}>
      {({ busy, edited }) => (
        <>
          <Field label="Photo source" help={sources.length === 0 ? "No Photo source is saved yet. Add one on Sources." : undefined}>
            <Select width="fit" value={source} disabled={busy} onChange={(next) => { setSource(next); edited(); }}
              options={sources.map(({ ref, name }) => ({ value: ref, label: name }))} />
          </Field>
          <Field label="Each photo shows for">
            <Select value={each} disabled={busy} onChange={(next) => { setEach(next); edited(); }}
              options={PHOTO_LENGTHS.map((length) => ({ value: String(length), label: photoLength(length) }))} />
          </Field>
          <Field label="For" help={lasts === "" || now === null ? "Back to normal ends it at any time."
            : `Until about ${minuteTime(now + Number(lasts))}. Back to normal ends it sooner.`}>
            <Select value={lasts} disabled={busy} onChange={(next) => { setLasts(next); edited(); }}
              options={[...LASTS.map((length) => ({ value: String(length), label: photoLength(length) })),
                { value: "", label: "Until Back to normal" }]} />
          </Field>
        </>
      )}
    </SaveDialog>
  );
}

function AddPhotosSheet({ sources, usePhotos, onAdd, onClose }: {
  sources: readonly SourceChoice[]; usePhotos: FrameQueueProps["usePhotos"];
  onAdd: (assetIds: string[], at: "first" | "last") => Promise<string | null>; onClose: () => void;
}) {
  const [source, setSource] = useState<string | null>(sources.length === 1 ? sources[0].ref : null);
  const [picked, setPicked] = useState<readonly string[]>([]);
  const [at, setAt] = useState<"first" | "last">("first");
  const [adding, setAdding] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const { photos, failed, onMore, busy } = usePhotos(source);
  const most = picked.length >= 100;
  const add = async () => {
    setAdding(true);
    const refused = await onAdd([...picked], at);
    setAdding(false);
    if (refused === null) onClose();
    else setProblem(refused);
  };
  return (
    <Sheet open onOpenChange={(open) => { if (!open) onClose(); }} title="Add photos">
      <Stack>
        <Field label="Photo source" help={sources.length === 0 ? "No Photo source is saved yet. Add one on Sources." : undefined}>
          <Select width="fit" value={source} onChange={(next) => { setSource(next); setPicked([]); setProblem(null); }}
            options={sources.map(({ ref, name }) => ({ value: ref, label: name }))} />
        </Field>
        <SegmentedControl label="Show them" value={at} onChange={setAt}
          options={[{ value: "first", label: "Next" }, { value: "last", label: "After the others" }]} />
        <ActionRow>
          <Button variant="primary" disabled={picked.length === 0 || adding} onClick={() => void add()}>
            {picked.length === 0 ? "Add photos" : `Add ${countWords(picked.length, "photo")}`}
          </Button>
        </ActionRow>
        {most && <Note live>100 photos can be added at a time.</Note>}
        {problem !== null && <Note live>{problem}</Note>}
        {source !== null && photos === null && (failed ? <Note>Central did not answer.</Note> : <Skeleton />)}
        {photos !== null && photos.length === 0 && <Note>This Photo source has no photos yet.</Note>}
        {photos !== null && photos.length > 0 && (
          <MediaGrid label="Photos to add" onMore={onMore} moreBusy={busy}
            items={photos.map(({ asset_id: key, thumbnail: src, taken_at: taken, width, height }) => (
              { key, src, alt: `Photo dated ${captureDay(taken)}`, width, height }))}
            pick={{ picked: new Set(picked), onPick: (key) => {
              setProblem(null);
              setPicked((before) => (before.includes(key) ? before.filter((each) => each !== key) : before.length < 100 ? [...before, key] : before));
            } }} />
        )}
      </Stack>
    </Sheet>
  );
}
