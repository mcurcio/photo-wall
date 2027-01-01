<!-- page-kind: decision -->
# 0068 — An address that asks nobody

**Date:** 2027-01-01 · **Page kind:** decision · **Status:** proposed; built in the same pull request. Merging it accepts it. **Layer:** module (Central's operator access). **Amends:** [0035](0035-operator-sign-in-through-an-identity-provider.md), which made every address ask once a provider is set.

**Decision owner:** the owner.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "remove the login from the http photo-wall so that you can view and edit the UI on my behalf" | owner, 2027-01-01 | request |

The agent's reading: the plain http address on the home network opens the console with no login, and the https name keeps the provider's.

## Decision

**The deployment may name http addresses that ask nobody who they are.** `PHOTO_WALL_OPEN_ADDRESSES` lists them as origins, for example `http://10.20.30.40:8000`. Unset, which is the default, every address asks as before.

```mermaid
flowchart LR
    R[request under /v1/operator/] --> B{Bearer?}
    B -- yes --> BJ[the Bearer decides alone]
    B -- no --> H{"Host is an open address, exactly?"}
    H -- yes --> O[the open console: every permission, recorded as console]
    H -- no --> C[the session cookie, as 0035]
    O --> W
    C --> W{a write?}
    W -- yes --> K[marker, the address's own Origin, same-origin fetch]
```

| Rule | Home |
|---|---|
| What opens the door: one `Host` header equal to an open address, port included | `policy.open_origin` |
| What a write there must carry | `policy.write_refusal`, the same three checks as a cookie's |
| What the setting may say | `settings.open_addresses_in` |
| Who is recorded | `console`, as in token mode: nobody is named |

**Why the https name cannot be talked into it.** A proxy in front of the https name picks Central by the request's `Host`, so a request that reaches Central that way carries the https name there. Changing the `Host` to the open address makes the proxy refuse it. `X-Forwarded-Host`, `Forwarded`, `Origin` and the rest are never read for this. Central also refuses to start when an open address has the host of `PHOTO_WALL_CONSOLE_URL`.

**This holds only while the proxy matches the `Host` and passes it on unchanged.** A proxy that rewrites `Host` to Central's own address would open the https name too. Do not open an address that a proxy uses as its `Host`.

## What an open address exposes

- **Anyone who can reach it can see and change everything in the console**, with no name in the history: the record says `console`. The network decides who that is.
- **A web page open in a browser at home cannot read or change the wall through it.** It cannot write: a write needs the console's own header, which a browser asks permission for first and Central never grants, and the address's own `Origin`. It cannot read: Central sends no header that would let another site read an answer. It cannot pose as the address through its own name (DNS rebinding), because its `Host` is then that name. It cannot frame the console (`frame-ancestors 'none'`).
- **One thing such a page can do:** an image tag can ask for a photo's thumbnail (`/v1/operator/library/thumbnails/<id>`), which makes Central fetch a missing one from the library. It must know the photo's id, it never sees the picture, and fetches are limited to a few at once. Over plain http a browser does not say which site asked, so Central cannot refuse it.
- **A program on the network can do all of it.** Those checks bind browsers only.
- **Nothing is encrypted**, as on any http address.

## The console there

No sign-in page and no Log out, since there is no sign-in to end. Settings › People and access says "No sign-in at this address: anyone on your network can see and change everything here."

## Other ways considered

| Way | Why not |
|---|---|
| A second port for the open console | The same exposure with one more listener, service and firewall rule. It would not depend on the proxy's `Host`, which is the reason to come back to it if that ever changes |
| Trust the sender's network address | Behind a cluster's load balancer the sender's address may be a node's, and the proxy's own requests come from inside too |
| A login of the agent's own, as a provider client | Names the agent in the history and opens nothing. It needs a secret kept wherever the agent runs, and the owner asked for no login |

## Evidence

`tests/test_open_address.py` (what opens it, every other address still asking, the refused writes, the setting) and `tests/browser/test_console_session_browser.py` (the console at an open address). Not checked here: a deployment's own proxy.
