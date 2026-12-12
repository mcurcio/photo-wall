import { useEffect, useState } from "react";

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

/**
 * The newest `src` that has loaded and decoded (HTMLImageElement.decode), the previous one kept until then;
 * `failed` when the newest did not load (after one retry past a 503's Retry-After). A picture swaps only when
 * the next one can be drawn whole, so nothing goes blank between two pictures. A null `src` lets go of every
 * picture: the next address after it has nothing before it to keep, so a picture from before the gap never comes
 * back while the next one loads. Knows nothing of what the picture is.
 */
export function useLoadedSrc(src: string | null): LoadedSrc {
  const [loaded, setLoaded] = useState<Loaded>(NOTHING_LOADED);
  // Adjusted while rendering (React's "storing information from previous renders"), so no render between the
  // gap and the next address can still hold the picture from before it.
  if (src === null && loaded !== NOTHING_LOADED) setLoaded(NOTHING_LOADED);
  useEffect(() => {
    if (src === null) return undefined;
    const abort = new AbortController();
    load(src, abort.signal).then(
      (image) => { if (!abort.signal.aborted) setLoaded({ from: src, image, failed: null }); },
      () => { if (!abort.signal.aborted) setLoaded((previous) => ({ ...previous, failed: src })); },
    );
    return () => abort.abort();
  }, [src]);
  if (src === null) return { src: null, failed: false, loading: false };
  const failed = loaded.failed === src;
  return { src: loaded.from, failed, loading: !failed && loaded.from !== src };
}
