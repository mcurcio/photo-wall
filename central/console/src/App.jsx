import React from "react";

import { authNoticeWords } from "./domain/operator-access/access.ts";
import { Shell } from "./Shell.jsx";
import { SignInScreen } from "./SignInScreen.jsx";
import { UnderOverlay } from "./ui/dialog.tsx";
import { useSnapshot } from "./useSnapshot.js";

// A write Central refused because it did not come from the signed-in page (403
// request_unmarked / origin_mismatch; pass A §7). A header-stripping proxy reads the same.
const ORIGIN_REFUSED_MESSAGE =
  "Central refused this write because it did not come from the page you signed in on. " +
  "Reload the console from the address you signed in at, or sign in again.";

/**
 * The console root: the session's notices, the navigation shell and, while signed
 * out, the sign-in screen (pass A §7; flow design §6).
 *
 * The shell is keyed on `sessionEpoch`, which Log out bumps, so Log out remounts it
 * and discards every draft. Signed out, the shell is hidden and inert but stays
 * mounted: a session that expires under a draft keeps it (and the last snapshot)
 * behind the sign-in overlay until the operator signs in again. A sign-in refused for its
 * origin shows the same alert as a write; while signed out it sits inside the sign-in screen, a
 * modal dialog that leaves everything outside it inert, and the session's own notice (why the
 * tab is signed out) is said in the sign-in card.
 */
export default function App() {
  const { auth, authNotice, signInMethod, originRefused, dismissOriginRefused, sessionEpoch } =
    useSnapshot();
  const signedOut = auth === "signedOut";

  // Why the tab is signed out or a sign-in / log-out failed (pass A §7; decision 0035): the words'
  // one home is domain/operator-access/access.ts. Signed out, the sign-in card says it; until the first
  // read answers nobody knows yet whether there is anything to say.
  const notices = (
    <>
      {authNotice !== null && auth === "signedIn" && (
        <p className="console__auth-error" role="alert">
          {authNoticeWords(authNotice, signInMethod)}
        </p>
      )}
      {originRefused && (
        <div className="console__auth-error" role="alert">
          <p>{ORIGIN_REFUSED_MESSAGE}</p>
          <button type="button" onClick={dismissOriginRefused}>
            Dismiss
          </button>
        </div>
      )}
    </>
  );

  return (
    <div className="console">
      {!signedOut && notices}
      {/* Signed out, the shell's open dialogs stop being modal, so the sign-in screen stays reachable. */}
      <UnderOverlay active={signedOut}>
        <Shell key={sessionEpoch} hidden={signedOut} />
      </UnderOverlay>
      <SignInScreen open={signedOut} notice={signedOut ? authNotice : null}>
        {signedOut && notices}
      </SignInScreen>
    </div>
  );
}
