<!-- page-kind: decision -->
# 0047 — A video's lighting and correction are baked into GPU textures

**Date:** 2026-12-30 · **Page kind:** decision · **Status:** proposed; built with this page, not yet timed on a Pi. **Layer:** module (how the fit pass gets a video's look). **Builds on:** [0028](0028-room-light.md) (the physics, unchanged), [0029](0029-render-planes.md), [plane renderer › Finishing](../module-plane-renderer.md#finishing).

**Decision owner:** the owner. Merging accepts it.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "a 4k image needs this calibration applied 30hz at 4k. It needs to be efficient to compute and apply." | owner, 2026-12-30, chat | guidance |
| "The lighting adjustments should be rendered into a gpu compatible format." | owner, 2026-12-30, chat | guidance |
| "Does that solution scale effectively to dual 4k video?" | owner, 2026-12-30, chat | question |
| "The high temp issue and the lighting calibration optimizations might be synergistic efforts" | owner, 2026-12-30, chat | guidance |

## The problem

A photo is finished once. A video is finished once per decoded frame, and each time the shader worked out the room's light again for every pixel: every light's direction, fall-off and mat shadow, then the Display's tone curves. Between two frames of one video none of that changes. On the test Pi in October a frame took about 8 ms at 1080p and about 35 ms at 3840 x 2160, where 30 frames a second leaves 33 ms. That was before the Display's correction ([0041](0041-display-setup.md)) and with few lights.

**Heat is the same problem.** On 2026-12-30 the fireplace Pi played 1704 x 1216 clips in a lit room at about 80°C, its GPU 50% busy, and at times slowed itself down for heat. The night before, dark and on an older version, the GPU was 30% busy. So less work per frame is worth having at today's video size too, not only at 4K. How many degrees it saves is not known.

**The look is one of three GPU jobs a frame.** Measured on that Pi the same day: about 17 ms of GPU time a frame in the lit room and about 10 ms in the dark, in three jobs. From Mesa's source, two of them turn the decoder's own picture layout into one the GPU can sample, once for brightness and once for colour (`v3d_sand8_blit`), on every draw. They depend on the video's size, not on the lights, and this change does not touch them. Nobody has timed them apart.

## Decision

Work the unchanging parts out once and keep them as textures: the video's **baked look** ([`player/look_bake.py`](../../player/look_bake.py)).

| Texture | Holds | Format | Read |
|---|---|---|---|
| Light map | the light on the paper at each pixel, all lights and shadows added up | RGBA16F at the finish size, square root of the value | one read, no filtering |
| Curve table | the Display's tone curve, contrast, gamma and encoding, per channel | RGBA16F, 4096 x 1, indexed by the square root of the signal | three reads, linear |

What stays worked out per pixel: the crop, the decode to linear light, the paper profile, the paper's reflectance, the highlight rolloff, the white balance and correction matrix (now one matrix), and the dither. The cost no longer grows with the number of lights.

Rules, each with one home in the code:

- **Only videos bake.** A photo is drawn once, so baking it would only add work.
- **Even light needs no map.** When every light is a wash, the light is one colour for the whole picture.
- **A look is read only when it was baked for exactly what is being drawn.** The room's light changes while a video plays; each frame until the new light is baked is drawn the exact way, as before this change. So a new light shows at once, the video does not freeze, and an old light is never drawn.
- **A bake is spread out while a video plays**, a quarter of the map with each frame, and done whole while the video is still being prepared. It begins once the light has held for one frame, so a lamp that is fading costs no wasted bakes.
- **The table is not used where it would show.** `curve_error` bounds the table's error for the Display's settings; over 0.3 of a level of 256 (a very steep tone curve; no contrast and gamma the console offers reaches it alone), the curve is worked out per pixel.
- **A GPU that refuses a texture or a baked program draws the exact way** for that video. Nothing fails.

The exact look stays the reference: the bake and both draws are made from the same GLSL functions ([`player/look_shader.py`](../../player/look_shader.py)), and [`player/geometry.py`](../../player/geometry.py) stays the one scalar model.

## What it costs

- **Memory:** 8 bytes a pixel for each playing video: 17 MB at 1080p, 51 MB at 2995 x 2140, 66 MB at 3840 x 2160. Twice that while one video fades into another.
- **After a light change** the first frame costs what it did before this change, and the next four cost more: the exact look plus a quarter of the bake. The bench times those frames (`changing`).
- **While a light keeps changing** (a lamp fading, a light dragged in Position) every frame costs the exact look, as before this change. At 4K that is over the time a frame has, so such a video drops frames until the light settles.
- **Shader programs:** five are linked for the first video instead of one, while it is prepared. How long that takes on the Pi is not measured. Switching the paper profile on or off while a video plays links its programs then, as before.

## Two 4K videos at once

Not on one Pi at full sharpness, by estimate: two videos at 2995 x 2140 need about 38 to 52 ms of the 33 ms, before the layout conversions. That holds for two Displays and for a fade between two videos. Two at 1080p fit. One Pi per Display is the way to full 4K on both.

## Alternatives

| | Gives up |
|---|---|
| **Light map and curve table (chosen)** | memory; four slower frames after a light change |
| A small light map, enlarged by the GPU | the mat's shadow edge, which is a pixel sharp |
| One 3D table for the whole look | the light differs by place, so one table cannot hold it |
| A cheaper approximation of the lights | the physics the owner's by-eye setup rests on |
| Finish videos smaller and let the display controller enlarge them | sharpness, always, also where the GPU keeps up |

## What this leaves

- **The video size limit is unchanged**: at most 1080p's pixel count. Raising it waits for the timing below, and belongs to [0045](0045-convert-only-what-does-not-fit.md).
- **The times are estimates.** The shader's instruction count, from Mesa's own compiler for this GPU, gives about 19 to 26 ms at 2995 x 2140 for the look alone. The two layout conversions come on top and grow with the video's size, so a 4K video may not fit in 33 ms. Memory traffic can make it slower still.

## Proof

- **In CI** (software GL, `tests/native_fit_pass_harness.py`): seven baked scenes within one level of the scalar reference (mat shadow, spotlight, even light, correction, screens turned 90 and 270 degrees; the paper profile's flat greys within one level of the exact look); one look taken through changes of light, matched light, turn, size, contrast, gamma and correction is right on every frame; a light that keeps changing bakes nothing; a playing video links nothing when a lamp comes on; a steep curve, and a GPU that refuses a texture or a program, take the exact path.
- **In tests:** `tests/test_look_bake.py` (the table's error is never judged smaller than it is) and `tests/test_plane_renderer.py` (baked before it plays, forgotten when it goes, never for a photo).
- **On the Pi, not run yet:** `python3 -m scripts.render_bench.look_cost` times each case, one video and two; with `--soak 300` it compares the GPU's load, the temperature and the slowing down, exact against baked, at 1080p and at 4K's finish size ([runbook](../runbook.md#the-render-bench-and-pi-testing-before-merge)), then the render bench as for any render change.
