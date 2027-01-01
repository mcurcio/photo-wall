<!-- page-kind: decision -->
# 0065 — A display Home Assistant switches

**Date:** 2027-01-01 · **Page kind:** decision · **Status:** proposed; built in the same pull request, not yet run on a Pi or with a real switch. Merging it accepts it. **Layer:** system (a fourth way to switch a display, outside the Pi) and its modules. **Builds on:** [0059](0059-night-off-runs-on-the-pi.md) (the Pi works its own times out), [0061](0061-night-off-buttons-on-the-pis-page.md).

**Decision owner:** the owner.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "the tv hardware didn't turn off at lights off. Home assistant has a control switch for that, and I expect photo-wall to trigger it somehow. Essentially, in this configuration, the photo-wall display power runs through an external controller — home assistant." | owner, 2027-01-01 | request |
| "Night off and All off only", to: what may switch the TV? The option read: "Lamps never switch the TV. At 10 PM it stays lit but black until Night off at 11." | owner, 2027-01-01, worded by the agent | guidance |

## What a person sees

On a Frame's **Power** tab, **Power method** has one more choice, **External controller**. Choosing it shows **Home Assistant switch**, a list of Home Assistant's switches. From the next off or on, Night off, All off, All on and **Test: turn off** turn the display off and on with that switch. The tab says "Home Assistant says its switch is off", never "Display confirmed off": nobody asked the display.

## Decision

**The Pi decides and asks. Home Assistant switches and answers. Central only keeps which switch belongs to which display.**

```mermaid
sequenceDiagram
    participant C as Central
    participant D as Display Host on the Pi
    participant G as Galleria in Home Assistant
    C-)D: power method: external controller
    C-)G: this Pi's HDMI 1 is switch.hall_tv
    Note over D: 23:00, Night off
    D->>D: black picture
    D-)G: ask 7: off
    G->>G: switch.turn_off, once
    G->>D: ask 7 followed; the switch reads off
    D-)C: off, confirmed
```

| Rule | Home |
|---|---|
| What an ask and an answer are, on the wire | [`contracts/node_switch.py`](../../contracts/node_switch.py) |
| When the Pi asks, and what the picture does meanwhile | `appliance/display_host/output_power.py` |
| What an answer comes to, and how long the Pi waits | `appliance/display_host/external_switch.py` |
| How a switch is driven, and when it "followed" | `custom_components/galleria/switches.py` |
| Which switch is whose | `displays.power_switch` (migration 173), listed for Galleria as `display-switches` (`contracts/central_api.py`) |
| Who may answer a Pi | `appliance/bus/node-bus.conf`, user `switch`, held to `contracts/node_link.py` by a test |

- **Each ask is sent once, whatever the switch reads.** A reading may be days old, so "it already says off" is no reason to skip. An ask already answered is never repeated, so a person who turns the TV on by hand in the night is left alone.
- **Black first, then off.** The picture goes black before the ask and stays black until the next on. If the switch fails, the wall is dark-looking, not lit with photos.
- **An ask waits for its switch.** While Home Assistant is away, the switch is unavailable or none is chosen, the newest ask stands and is carried out when that is over. After 60 seconds the Pi reports that it did not work; a later answer corrects it.
- **Followed** means the switch itself then read as asked, within 30 seconds.
- **It works with Central away.** Galleria remembers which switch is whose, and asks and answers travel between the Pi and Home Assistant alone. The exception: Home Assistant restarted while Central is away no longer knows the Pi or the switch until Central is back.

## Who may do what on the Pi's bus

Galleria reads the asks at the read-only door every 5 seconds, as it reads the rest. It answers as a user of its own, `switch`, in an account of its own, which may call one method, `display.method.switch`, and nothing else. Anyone on the home network can answer as it does, as with the other doors ([0028](0028-room-light.md)). A false answer makes the Pi report a wrong result. It switches nothing: only Home Assistant acts on an ask, and only on the switch Central names.

## Updating

Central first, then the Pi, then Galleria. Then choose the method and the switch. A Pi that is not updated cannot read the new method, so Central refuses to save it (`node_without_external_controller`) and the tab does not offer it. That matters: such a Pi refuses everything Central says of that HDMI port with it, the Frame on it included, and after a restart shows no photos there.

## Costs and limits

- **The switch's word, not the display's.** A switch that reads "off" while the TV stays lit is believed. That is the trust this method is. The **Test** button is how a person finds out.
- **A switch that did not follow is not tried again** until the next off, on or test.
- **All off pressed while the display is already meant to be off asks for nothing new,** as with every method. **Test: turn off** asks again.
- **A changed method or switch is first used at the next off, on or test.**
- **Up to about 10 seconds slower** than a command over the cable: Galleria looks every 5 seconds, then reads the switch again at its next look.
- **A display moved to a Pi of an older release** keeps this method, which that Pi cannot read, so that port gets nothing new from Central. The Power tab says so; choose another method or update the Pi.
- **Taking Central, or a Pi, back to the release before** needs another method chosen first, for the same reason.
- **The Frame's Why line still says "Display didn't answer"** when the switch did not follow; the Power tab has the exact words.
- **Two displays on one switch** are not prevented: each asks for itself, and the last ask wins.
- NOT measured: how long a real TV takes, and whether the Pi's picture comes back by itself after a TV was switched off this way.

## Not built

- **Switching the display when the lamps go out.** Proposed, and not chosen by the owner.
- **Home Assistant asking Photo Wall for power** (a motion sensor that wakes the wall). That is a hold, the other direction, and stays in [roadmap 3](../roadmap.md#3-home-assistant).

## Alternatives

| Alternative | Why not |
|---|---|
| An automation in Home Assistant that follows Night off | Night off, holds and tests would be copied there, and Photo Wall would not know whether it worked |
| Central tells Home Assistant | Nothing would switch while Central is away, though the Pi goes on deciding (0059) |
| The Pi calls Home Assistant | Each Pi would need Home Assistant's address and a token |
| A switch per Frame | The switch belongs to the TV and moves with it, like its other power settings |

Prior art: Home Assistant's own template and `generic_thermostat` helpers, which drive a switch they are given; desired against reported state, as in a device shadow.
