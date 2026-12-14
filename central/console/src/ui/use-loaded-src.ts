import { useLayoutEffect, useRef, useState } from "react";

/** What an image address came to: the newest picture that can be drawn whole, and how the newest address went. */
export interface LoadedSrc {
  /** The picture to draw (the newest address that loaded and decoded); null before any did. */
  src: string | null;
  /** The newest address did not load: answered with an error (after one retry past a 503), or not an image. */
  failed: boolean;
  /** The newest address is on its way: `src` is still the one before it, if any. */
  loading: boolean;
}

/** The longest a 503's `Retry-After` is waited for before the one retry, in seconds. */
const RETRY_AFTER_MAX = 10;

/** A 503's `Retry-After` in milliseconds: its seconds, else one second, never past RETRY_AFTER_MAX. */
function retryAfter(response: Response): number {
  const seconds = Number(response.headers.get("Retry-After"));
  return 1000 * (Number.isFinite(seconds) && seconds > 0 ? Math.min(seconds, RETRY_AFTER_MAX) : 1);
}

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const id = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => { clearTimeout(id); reject(signal.reason); }, { once: true });
  });
}

/**
 * Load and decode `src` as an image. One that does not load is asked once more only when Central answered 503 (busy
 * fetching it), after its `Retry-After`: an image element cannot read a status, so the status is asked then, and only
 * then. The image is kept while it is drawn: the document then draws `src` from its own copy, with no second request
 * (the HTML standard's list of available images), and no object URL a page's `img-src 'self'` would refuse.
 */
async function load(src: string, signal: AbortSignal): Promise<HTMLImageElement> {
  for (let attempt = 0; ; attempt += 1) {
    const image = new Image();
    image.src = src;
    try {
      await image.decode();
      return image;
    } catch (error) {
      if (signal.aborted || attempt > 0) throw error;
      const response = await fetch(src, { signal });
      if (response.status !== 503) throw error;
      await wait(retryAfter(response), signal);
    }
  }
}

interface Loaded {
  /** The address the drawn picture was loaded from. */
  from: string | null;
  /** Its image, kept while it is drawn. */
  image: HTMLImageElement | null;
  /** The newest address that failed. */
  failed: string | null;
}

const NOTHING_LOADED: Loaded = Object.freeze({ from: null, image: null, failed: null });

/** Every picture drawn now, by its address, with how many `useLoadedSrc` draw it: kept only while one does. */
const drawnNow = new Map<string, { image: HTMLImageElement; holders: number }>();

/** Hold `image` as the picture drawn for `from`; the returned call lets go of it. */
function hold(from: string, image: HTMLImageElement): () => void {
  const drawn = drawnNow.get(from) ?? { image, holders: 0 };
  drawn.holders += 1;
  drawnNow.set(from, drawn);
  return () => {
    drawn.holders -= 1;
    if (drawn.holders === 0 && drawnNow.get(from) === drawn) drawnNow.delete(from);
  };
}

/** What a `useLoadedSrc` asking for `src` starts from: its picture, at once, when one is drawn for it now. */
function startFrom(src: string | null): Loaded {
  const drawn = src === null ? undefined : drawnNow.get(src);
  return drawn === undefined ? NOTHING_LOADED : { from: src, image: drawn.image, failed: null };
}

/** Every picture on its way, across every `useLoadedSrc`: held from the commit that asks for an address until the
 * commit that draws how it went (its picture, or its failure), or until the address is let go. */
const onTheirWay = new Set<symbol>();
let waiting: Array<() => void> = [];

function arrived(picture: symbol): void {
  if (!onTheirWay.delete(picture) || onTheirWay.size > 0) return;
  const settled = waiting;
  waiting = [];
  for (const resolve of settled) resolve();
}

/**
 * Settles once no picture is on its way: every `useLoadedSrc`'s newest address has loaded or failed, and the page
 * has committed how it went (as `document.fonts.ready` does for fonts). The one place a reader that must see the
 * page whole learns that its pictures are drawn: the catalogue's screenshot walk (.storybook/preview.tsx).
 */
export function picturesArrived(): Promise<void> {
  return onTheirWay.size === 0 ? Promise.resolve() : new Promise((resolve) => { waiting.push(resolve); });
}

/**
 * The newest `src` that has loaded and decoded (HTMLImageElement.decode), the previous one kept until then;
 * `failed` when the newest did not load (after one retry past a 503's Retry-After). A picture swaps only when
 * the next one can be drawn whole, so nothing goes blank between two pictures. An address whose picture is drawn
 * now (by this caller or another) is drawn at once, never loaded again: a caller mounted anew, as when its layout
 * changes, never goes blank either. A null `src` lets go of every picture: the next address after it has nothing
 * before it to keep, so a picture from before the gap never comes back while the next one loads. Knows nothing of
 * what the picture is.
 */
export function useLoadedSrc(src: string | null): LoadedSrc {
  const [loaded, setLoaded] = useState<Loaded>(() => startFrom(src));
  // Adjusted while rendering (React's "storing information from previous renders"), so no render between the
  // gap and the next address can still hold the picture from before it.
  if (src === null && loaded !== NOTHING_LOADED) setLoaded(NOTHING_LOADED);
  // The picture drawn is held while it is drawn, so a caller asking for its address next draws it at once (held
  // before the next effect looks for it: one mounted anew in the commit that unmounts the one before it finds it).
  useLayoutEffect(() => (loaded.from === null || loaded.image === null ? undefined : hold(loaded.from, loaded.image)),
    [loaded.from, loaded.image]);
  // The picture on its way, counted in the commit that asks for it (a layout effect: before the page can be read),
  // so no reader of `picturesArrived` sees a page that has asked for a picture and not yet counted it.
  const onItsWay = useRef<symbol | null>(null);
  useLayoutEffect(() => {
    if (src === null) return undefined;
    const picture = Symbol(src);
    onTheirWay.add(picture);
    onItsWay.current = picture;
    const kept = startFrom(src);
    if (kept !== NOTHING_LOADED) {
      setLoaded((previous) => (previous.from === src ? previous : kept));
      return () => arrived(picture);
    }
    const abort = new AbortController();
    load(src, abort.signal).then(
      (image) => { if (!abort.signal.aborted) setLoaded({ from: src, image, failed: null }); },
      () => { if (!abort.signal.aborted) setLoaded((previous) => ({ ...previous, failed: src })); },
    );
    return () => {
      abort.abort();
      arrived(picture);
    };
  }, [src]);
  const failed = src !== null && loaded.failed === src;
  const drawn = src !== null && (failed || loaded.from === src);
  // It arrives in the commit that draws how it went, never before: the picture is then on the page.
  useLayoutEffect(() => {
    if (drawn && onItsWay.current !== null) arrived(onItsWay.current);
  }, [drawn, src]);
  if (src === null) return { src: null, failed: false, loading: false };
  return { src: loaded.from, failed, loading: !drawn };
}
