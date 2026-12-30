<!-- page-kind: decision -->
# 0046 — Hold the Player's process instead of asking about it again

**Date:** 2026-12-30 · **Page kind:** decision · **Status:** proposed; built with this page, not yet run on a Pi. **Layer:** module (how Display and the app broker know the Player's process is still the one they checked). **Builds on:** [display host › authority](../display-host-backend.md#authority-and-presentation-evidence), [0029](0029-render-planes.md).

**Decision owner:** the owner. Merging accepts it.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "Why is it running so hot? Where is the code inefficient and inducing this extra work?" | owner, 2026-12-30, chat | question |

## The problem

Measured on the fireplace Pi on 2026-12-29 while it played 30 frames a second (read only; 100% is one of four cores). It held 82 to 85°C.

| Program | Share | What it was doing |
|---|---|---|
| Display controller | 62% | mostly starting `systemctl`, about 62 times a second |
| systemd | about 31% | answering those and the broker's |
| App broker | 19% | starting `systemctl`, about 18 times a second, whether or not anything plays |
| Player | 46% | playing the video |

Both ask one question again and again: is the Player's process still the one I checked?

- **Display** ran its full check, two `systemctl show`, for every frame the shell said it had presented.
- **The broker** looks at the app twice a turn, and each look is two `systemctl show`.

## Decision

Check in full once, while holding the process by a **pidfd**; from then on ask the kernel. A pidfd is Linux's handle on one process: it never comes to mean another process that gets the same number, and the kernel marks it when its process ends. Asking is one system call and starts nothing.

| Part | Where | What it does |
|---|---|---|
| `HeldProcess` | [`appliance/kernel/held_process.py`](../../appliance/kernel/held_process.py) | holds one process; says whether it has ended |
| `GrantedProcess` | [`appliance/display_host/granted_process.py`](../../appliance/display_host/granted_process.py) | Display's two questions: `verify` (in full, for a decision) and `alive` (the held process, for a presented frame) |
| `HeldRunDriver` | [`appliance/apps/held_run.py`](../../appliance/apps/held_run.py) | wraps the broker's driver: a look is answered from the held run while it runs, and is a full one otherwise |

## What the check guarantees, before and after

**Only the Player's own process may put a picture on an Output.** Three checks hold that, and two are unchanged:

| Check | When | Now |
|---|---|---|
| Display's full check: systemd's main process and invocation, around the kernel's start time, user and cgroup | before it grants an Output, offers a candidate, revises, or takes the card down | unchanged |
| The shell's own check: the Wayland client's process, user and start time | before it accepts each frame | unchanged; this is what guards the screen |
| Display's check of a frame the shell already presented | after the frame is shown, before Display counts it as evidence | was the full check; now asks whether the held process has ended |

While the process lives, nothing else the third check read can change, so it needs no asking again:

| What was read each time | Why it cannot change under a live process |
|---|---|
| Process number and start time | the pidfd is that process; it is opened before the full check, so the check is of the process held |
| systemd's main process and invocation | systemd gives the unit new ones only for a new process, after the old one is gone; the Player cannot name another (`NotifyAccess` is not set) |
| User and cgroup | the Player has no capabilities and may gain none, and its view of the cgroups is read only (`app_unit_properties`) |

If the process cannot be held, both fall back to the full check every time: slower, never weaker, and said once in the journal.

**One difference, which merging accepts.** After `SIGKILL`, a process stuck in the kernel can outlive its unit: systemd may give the unit up while the process is still there. The old checks said "gone" at that moment; the new ones say so when the process ends, which may be never. Until then:

- The Player is stated Not responding, where it was stated Stopped, and the broker's record stays `running`, where it became `down`.
- **An Output the Player was already drawing on stays its own.** Display is still told of the run, so it does not take the Output back. The wall most likely keeps the last picture, frozen, until the process ends or the Node is rebooted. Before, Display took the Output back when systemd gave the unit up, and its own page covered the picture. The frozen picture is read from the code, not seen on a Pi.
- An Output not handed to it then (Weston restarted, say) is offered again about once a second and refused each time, because that decision is checked in full.
- Nothing more is started, and a person's Restart waits, as before. Rebooting the Node recovers it, as before.

The shell's own check already behaved this way, and a Player that hangs without being stopped already leaves its last picture up. How often a process gets stuck like this on the Pi is not known.

**One gain.** The old check also answered "gone" when `systemctl` failed or took over 2 seconds, and Display then covered every Output of a healthy Player. A presented frame can no longer cause that, and a broker's look cannot fail that way while the Player runs. Whether it ever happened on the wall is not known.

**The broker** acts on the same facts. While a unit stops with its process still running, a full look says "between states" and a held one says "running". Either way the broker waits; apart from the difference above, once the process ends, the next look is a full one, so what counts as stopped, collected, adopted or foreign is judged as before.

## Alternatives

| | Gives up |
|---|---|
| **A pidfd (chosen)** | says only that the process ended, not that its unit began to stop; nothing here needs that |
| systemd's change signals over D-Bus | a D-Bus client in two root-side programs that have none, and the state between a missed signal and a reconnect to reason about |
| The same check less often | a timer standing in for an event, and a window in which the answer is old |
| Drop Display's check of presented frames | a frame read after its process ended would count as evidence |

## What this leaves

- **A Player that is down** is still looked for with `systemctl list-units` every turn (issue #136). Nothing is playing then; hearing of a new unit would need systemd's signals.
- **The Player's own work** (46%), including asking the GPU every millisecond whether a frame is done ([0029](0029-render-planes.md) lists the fix as not yet built).
- **Cooling.** The Pi's settings list its fan as disabled, which usually means none was detected.
- **The degrees saved are not known.** They are measured on the Pi, below.

## Proof

- **In tests** (`tests/node/test_held_process.py`, real processes): 100 presented frames ask for no further full check; each of Display's four decisions is refused when the full check refuses, whatever is held; 100 broker looks make one; a frame of an ended process is refused; a reused process number is not held; no descriptor is left open; both programs are built on the hold.
- **On real systemd:** the PID1 scenarios in CI run the broker's held run through starts, restarts and crashes. They grant no Output (their Weston gives the Player no frame protocol), so Display's half runs only in the tests above and on a Pi. They count no `systemctl` starts.
- **On the Pi:** read only, 2026-12-30, before this change was installed: the display controller's user can hold the running Player's process, and asking takes about 0.7 µs. Not run yet: with the same clips playing, count `systemctl` starts and read each program's share and the temperature before and after. Expected: no `systemctl` starts from either program while the Player runs.
