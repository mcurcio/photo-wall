import { CONSTANTS } from "./generated/contract.ts";
import { CONSOLE_HEADER } from "./session.js";

/**
 * Home's read (decision 0036, "Home's read"): `GET /v1/operator/home`, Central's one document of
 * the house word, every Frame's status on its wall, the overrides and now and next
 * (central/frame_status/views.py `HomeView`, the generated contract's type).
 *
 * The document carries a change number and Central answers with it as an `ETag`; the read sends
 * the last one back as `If-None-Match`, so an unchanged wall costs no body (304) and keeps the
 * SAME object: nothing that depends on it renders again. Home's changes stream (`watchHome`) says when to read
 * it at once: a Frame's presented photo or word changed.
 *
 * @typedef {import("./generated/contract").HomeView} HomeView
 * @typedef {{view: HomeView|null, etag: string|null, failed: boolean, unauthorized?: boolean}} HomeRead
 *   `view`: the last document read (kept through a failed read); `failed`: the newest read did not
 *   answer with one; `unauthorized`: it was refused 401, so the session has ended.
 */

/** Before the first read. */
export const HOME_NOT_READ = Object.freeze({ view: null, etag: null, failed: false });

/**
 * Read Home once, from the read before it. Never throws: a failed read keeps the last document and
 * says it failed. A 401 says so too (`unauthorized`): the session has ended, whichever of the two
 * reads Central refuses first (in provider mode one of two concurrent reads can be the one that
 * finds the provider's session ended), and the snapshot read's caller signs the tab out on it.
 *
 * @param {HomeRead} previous
 * @returns {Promise<HomeRead>}
 */
export async function readHome(previous) {
  try {
    const headers = { ...CONSOLE_HEADER };
    if (previous.view !== null && previous.etag !== null) {
      headers["If-None-Match"] = previous.etag;
    }
    const response = await fetch(CONSTANTS.HOME_PATH, { headers, signal: AbortSignal.timeout(15000) });
    if (response.status === 304 && previous.view !== null) {
      return previous.failed ? Object.freeze({ view: previous.view, etag: previous.etag, failed: false }) : previous;
    }
    if (!response.ok) {
      const { view, etag } = previous;
      return Object.freeze(response.status === 401 ? { view, etag, failed: true, unauthorized: true }
        : { view, etag, failed: true });
    }
    const view = await response.json();
    if (!view?.house || !Array.isArray(view.walls) || !Array.isArray(view.overrides) || !Array.isArray(view.now_next)) {
      return Object.freeze({ view: previous.view, etag: previous.etag, failed: true });
    }
    return Object.freeze({ view, etag: response.headers.get("ETag"), failed: false });
  } catch {
    return Object.freeze({ view: previous.view, etag: previous.etag, failed: true });
  }
}

/** How long after a refused reconnect the changes stream is opened again: doubling from the first, up to the last. */
const HOME_REOPEN_MS = Object.freeze({ first: 1000, most: 30000 });

/**
 * Listen to Home's changes stream (CONSTANTS.HOME_CHANGES_PATH, Server-Sent Events; decision 0039): `onChange` on
 * each CONSTANTS.HOME_CHANGE_EVENT and on every (re)open, since events sent while closed are lost. The event carries
 * no document (Event Notification): Home's document stays the one `readHome` reads. Returns the close function.
 *
 * Two kinds of cut. A connection cut (a proxy closing an idle stream, Central stopping) the browser's EventSource
 * reconnects by itself, after Central's `retry:`. A reconnect answered with anything but a stream (a 502 or 503 while
 * Central rolls out behind an ingress, a 401) makes EventSource give up for good (the HTML standard's "fail the
 * connection"): then this opens a new one after HOME_REOPEN_MS, doubling while it keeps failing and starting again
 * from the first once one opens. A signed-out tab closes it (useSnapshot.js).
 *
 * @param {() => void} onChange
 * @returns {() => void}
 */
export function watchHome(onChange) {
  let stream = null;
  let reopen = null;
  let wait = HOME_REOPEN_MS.first;
  const open = () => {
    reopen = null;
    stream = new EventSource(CONSTANTS.HOME_CHANGES_PATH);
    stream.addEventListener("open", () => {
      wait = HOME_REOPEN_MS.first;
      onChange();
    });
    stream.addEventListener(CONSTANTS.HOME_CHANGE_EVENT, onChange);
    stream.addEventListener("error", () => {
      if (stream.readyState === EventSource.CLOSED && reopen === null) {
        reopen = setTimeout(open, wait);
        wait = Math.min(wait * 2, HOME_REOPEN_MS.most);
      }
    });
  };
  open();
  return () => {
    if (reopen !== null) {
      clearTimeout(reopen);
      reopen = null;
    }
    stream.close();
  };
}
