<!-- page-kind: decision -->
# 0047 — A simpler look: one colour table, one small map of the light

**Date:** 2026-12-30 · **Page kind:** decision · **Status:** the owner chose to build it, 2026-12-30; merging accepts it as built. **Layer:** module (how the Player draws a picture's look). **Builds on:** [0028](0028-room-light.md) (the model of light and paper, unchanged; how exactly it is drawn changes here), [0029](0029-render-planes.md), [plane renderer › Finishing](../module-plane-renderer.md#finishing).

**Decision owner:** the owner.

## The owner's words

| Words | Kind |
|---|---|
| "We don't need a full physics lighting engine with pixel perfect accuracy. Only the actual media needs to pixel perfect accuracy and high resolution." The lighting's aims: "color correct display hardware"; "color correct (white balance / brightness / etc) the image to achieve a “paper like” appearance"; "generally react to the room and the directional lighting to complete the facade of being physical paper" | guidance |
| "A mat should show up in the display, when configured. And don’t assume one gradient — multiple lights with different directions and colors might induce different gradients that need to be worked out separately and overlaid" | guidance |
| "I would like to support more than 4 lights per frame. 9 at least, would be ideal, and 16 is a nice power of 2 target" | guidance |
| "Reacting to lighting changes shouldn't hold up frame rendering." It should happen beside the drawing "and then swap over on the next frame/draw" | guidance |
| "I cannot fathom why this work would take more than 1ms. How many calculations could possibly be needed?" | guidance |
| "a 4k image needs this calibration applied 30hz at 4k. It needs to be efficient to compute and apply." | guidance |

All from chat, 2026-12-30. He then picked, from two options worded by the agent, to build this in place of an earlier version that drew the exact model faster.

## The problem

A video is finished once for each decoded frame, and the shader worked out every light again at every pixel: its direction, fall-off and mat shadow, then the paper and the Display's curves. With three lights at 2995 x 2140 a frame took 67 ms on the fireplace Pi, where 30 frames a second leaves 33. Each further light added about 13 ms, so 16 were out of reach. All of it bought an accuracy nobody asked for.

## Decision

Only the picture is read at full resolution. A pixel of the look is:

```
lit    = (start + (1 - start) x encoded picture) x light map at that place
stored = colour table (lit) + dither
```

| Texture | Holds | Size | Drawn again when |
|---|---|---|---|
| A light map for each four lights | one far or close light a channel: how it falls across the picture, with the mat's shadow | 256 x 256, half floats, 512 KB | a light is moved, or the mat's depth or the Frame's size changes |
| Their sum | every light's map in its own colour, and the even lights, added up, over the brightest there is | 256 x 256, 256 KB | any light, the ink or the picture's encoding (photo or video) changes |
| Colour table | everything that is the same all over the picture: the paper profile, the paper's white and ink, the brightest light, the highlight rolloff, the Display's white balance, correction and curves | 17 x 17 x 17, 20 KB | the brightest light, the paper, the picture's encoding or the Display's settings change |

Rules, each with one home ([`player/look_shader.py`](../../player/look_shader.py) for what is drawn, [`player/look_textures.py`](../../player/look_textures.py) for when):

- **One look for photos, videos and Position's grid.** No second, exact way to draw, so nothing to keep equal and nothing to fall back to.
- **The number of lights costs nothing per frame.** They are added up once, in the small sum.
- **A light that changes is drawn with the frame that shows it.** The draw that finds a texture out of date draws it first: for a fading lamp the sum and the table, for a moved light its map too. That is about 70,000 to 135,000 small pixels, where a picture has 6.4 million. No frame shows an old light and none waits.
- **The light is stored as a power**, because an encoded picture value is close to a power of its light. Multiplying then dims the picture as light would. The power (0.25 to 0.5) is worked out for the paper's ink and the picture's encoding, so that a middle grey is right too: one fixed power put a photo on matte paper 8 levels off on average, where this is 3 (`print_curve`).
- **The ink's black goes in before the light** (`start`), because light falls on the ink too. Added after, shadows turn grey. Black and white each lie on a point of the table, so both are exact at full light: the Display's curve is steepest at black.
- **The mat's shadow is in the light's map.** An edge sharper than the map's texel (about 3 mm on a 43" Display) is drawn a texel wide: soft, never a staircase.
- **A lamp almost touching the picture is drawn as at most 8 times the light that makes the paper white.** Its spot is white either way, and the rest of the picture keeps its colours.
- **The dither stays per pixel**, read from a 4 x 4 table.
- **A finished target's old picture is not loaded** (`glInvalidateFramebuffer`): measured, 3.6 ms a frame at 2995 x 2140.
- **The room's light never holds up a picture** ([`player/plane_renderer.py`](../../player/plane_renderer.py)). The last finished picture stays showable, a playing video takes the new light with its next frame, and a still is drawn again beside the display. What a person sets is still waited for, because the console tells them when it shows.
- **Test patterns and measuring patches keep the Display's steps per pixel**, within one level of 256: [0041](0041-display-setup.md)'s measurements rest on them.

**Sixteen lights a Frame** (`FRAME_LIGHTS_MAX`, was 4). A Position trial carries the Frame's lights through the display software's fixed 4096-byte message, where 16 lights as JSON do not fit. On the Pi that part of the message is now compressed (`contracts/node_calibration.py` `packed_lighting`); between Central and the Pi it stays plain JSON. Sixteen close lights with numbers to 0.01 fit; a lighting that does not is refused when it is saved, as before.

**The order of the update matters.** A Pi on an earlier release refuses its whole setup when one of its Frames has more than four lights, not just the extra lights. So update Central and every Pi first, and add a fifth light only then. Before going back to an earlier release, take the extra lights away.

## How close is close enough

[`player/geometry.py`](../../player/geometry.py) stays the one definition of the light and the paper, and CI holds the look to it on 12 flat colours per scene (software GL; levels of 256; sharp shadow edges left out, since they are drawn softer on purpose):

| Light | Picture | Mean error | 99 of 100 pixels within |
|---|---|---|---|
| Even | video | 0.5 | 1 |
| Even | photo | 0.5 | 1 |
| Even and a far light, with the mat's shadow | video | 0.7 | 2 |
| Even and a far light, with the mat's shadow | photo | 1.0 | 7 |
| A spotlight, a far light and even light | video | 1.9 | 9 |
| A spotlight, a far light and even light | photo | 1.6 | 10 |
| The same on matte paper (ink 1.6) | video | 1.5 | 10 |
| The same on matte paper (ink 1.6) | photo | 3.1 | 13 |
| The same with very deep ink (3.52) | video | 3.7 | 17 |
| The same with very deep ink (3.52) | photo | 1.8 | 10 |
| The same with strong contrast settings | video | 3.6 | 18 |
| Three spotlights | video | 2.4 | 7 |
| Sixteen lights | video | 1.7 | 5 |
| Sixteen lights | photo | 1.5 | 5 |
| A lamp 30 mm from the picture, and even light | video | 3.4 | 7 |

The larger errors are in dark tones in the shade of a much brighter light. They are smooth, so nothing marks them in the picture. Two approximations are part of the design: a paper profile is applied as if the light were at its brightest, and a colour's dimming follows one power for all tones.

## Measured

On the fireplace Pi, 2026-12-30, 82 to 85°C, three lights, median milliseconds for a whole frame; 30 frames a second leaves 33.3. The last column is a trial of this look with the same picture program and table size, and a map of 128 x 128. The code merged here is not timed yet.

| Finished at | Worked out per pixel (before) | This look |
|---|---|---|
| 1920 x 1080, one video | 24.1 | 7.1 |
| 1920 x 1080, two videos | not timed | 13.8 |
| 2995 x 2140, one video | 66.7 | 15.2 |
| 2995 x 2140, two videos | not timed | 30.1 |
| 3840 x 2160, one video | 85.4 | 18.7 |
| 3840 x 2160, two videos | not timed | 37.1 |

- **Two 4K videos** fit at 2995 x 2140 by 3 ms, with nothing left for a hot moment or the rest of the Player's work. At 3840 x 2160 they do not.
- **Reading the colour table is the dearest step**: about 3 ms at 2995 x 2140, and 10 ms on a picture of pure noise, because neighbouring pixels then read far apart in it. A 33-point table costs 21 ms on noise, so the table stays at 17.
- **The conversions of the decoder's picture** and reading it cost about 4 ms, whatever the look.

## Alternatives

| | Gives up |
|---|---|
| **One map and one table (chosen)** | exactness in deep shade, and shadow edges finer than 3 mm |
| The exact model with each part made cheaper (this change's earlier version) | 3.6 ms more at 2995 x 2140, more with each light, and an exact version kept beside it |
| A matrix and three curves in place of the 3D table | paper profiles, and the rolloff's colour; perhaps faster, not timed |
| A 33-point table | up to 1 ms on our clips and 12 ms on noise, for about a level in black |
| The display chip's own colour matrix and blending | gradients in colour, the paper's curves and the dither: it can only shade grey |

## What this leaves

- **Today's settings stay** (lux, millimetres, degrees). Simpler ones, set by eye, come with the by-eye setup.
- **The video size limit is unchanged**; raising it belongs to [0045](0045-convert-only-what-does-not-fit.md).
- **Not run:** the render bench, this code's own timing on the Pi, and a look at the wall.

## Proof

- **In CI** (`tests/native_fit_pass_harness.py`): the table above; the turns, crop, transparency and video decode; a lamp switched, dimmed and coloured, a light dragged and a mat deepened, each byte for byte what a fresh start draws, with only the textures it needs drawn again and no program linked; no band or ripple where the map is enlarged; the mat's shadow where the light puts it; a dark room is black; no texture is left behind.
- **In tests:** `tests/test_look_textures.py`, `tests/test_plane_renderer.py` (a light that changes at every refresh holds up neither a video nor a still), `tests/test_room_light_contract.py` (16 lights fit a trial).
- **On the Pi:** `python3 -m scripts.render_bench.look_cost` ([runbook](../runbook.md#the-render-bench-and-pi-testing-before-merge)) times this code at 1, 3 and 16 lights.
