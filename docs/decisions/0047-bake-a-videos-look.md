<!-- page-kind: decision -->
# 0047 — A video's lighting and correction are baked into GPU textures

**Date:** 2026-12-30 · **Page kind:** decision · **Status:** proposed; built with this page and timed on the fireplace Pi. **Layer:** module (how the fit pass gets a video's look). **Builds on:** [0028](0028-room-light.md) (the physics, unchanged), [0029](0029-render-planes.md), [plane renderer › Finishing](../module-plane-renderer.md#finishing).

**Decision owner:** the owner. Merging accepts it.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "a 4k image needs this calibration applied 30hz at 4k. It needs to be efficient to compute and apply." | owner, 2026-12-30, chat | guidance |
| "The lighting adjustments should be rendered into a gpu compatible format." | owner, 2026-12-30, chat | guidance |
| "Does that solution scale effectively to dual 4k video?" | owner, 2026-12-30, chat | question |
| "Reacting to lighting changes shouldn’t hold up frame rendering. That should happen synchronously and then swap over on the next frame/draw" (read as: at the same time as the drawing, without holding it up) | owner, 2026-12-30, chat | guidance |
| "I cannot fathom why this work would take more than 1ms. How many calculations could possibly be needed?" | owner, 2026-12-30, chat, on preparing the lighting | guidance |
| "The high temp issue and the lighting calibration optimizations might be synergistic efforts" | owner, 2026-12-30, chat | guidance |

## The problem

A photo is finished once. A video is finished once per decoded frame, and each time the shader worked out the room's light again for every pixel: every light's direction, fall-off and mat shadow, then the Display's tone curves. Between two frames of one video none of that changes. On the test Pi in October a frame took about 8 ms at 1080p and about 35 ms at 3840 x 2160, where 30 frames a second leaves 33 ms. That was before the Display's correction ([0041](0041-display-setup.md)) and with few lights.

**Heat is the same problem.** On 2026-12-30 the fireplace Pi played 1704 x 1216 clips in a lit room at about 80°C, its GPU 50% busy, and at times slowed itself down for heat. The night before, dark and on an older version, the GPU was 30% busy. So less work per frame is worth having at today's video size too, not only at 4K. What it saves is under Measured.

**The look is one of three GPU jobs a frame.** Two others, from Mesa's source, turn the decoder's own picture layout into one the GPU can sample, once for brightness and once for colour (`v3d_sand8_blit`), on every draw. They are the small part: about 1 ms together for a 1704 x 1216 clip and 4 ms for a 3840 x 2160 one.

## Decision

Work the unchanging parts out once and keep them as textures: the video's **baked look** ([`player/look_bake.py`](../../player/look_bake.py)).

| Texture | Holds | Format | Read |
|---|---|---|---|
| Light map | how each close light falls off over the picture: its distance, and the place in its cone. Lamps that are off too | 256 x 256 RGBA16F for two close lights, 512 KB | one read, smoothed between texels |
| Curve table | the Display's tone curve, contrast, gamma and encoding, per channel | R16F, a row per channel of 256, 1024 or 4096 entries, indexed by the square root of the signal | three reads, linear |

What stays worked out per pixel: each light's mat shadow, its brightness and colour, the crop, the decode to linear light, the paper profile, the paper's reflectance, the highlight rolloff, and the white balance and correction matrix (now one matrix). Each placed light adds about 7 to 23 instructions a pixel; the exact look added about a hundred or more.

Rules, each with one home in the code:

- **Only videos bake.** A photo is drawn once, so baking it would only add work.
- **The map holds only what is smooth, so it can be small.** The first version of this change worked the light out at every pixel of a full-size map, because the mat's shadow ends within a pixel. That was 6.4 million pixels at 2995 x 2140, about 45 ms, spread over several frames. But the shadow needs no map: for every light it is a straight edge across the picture and one down it, a few sums per pixel. What is left is smooth, and 65,536 pixels hold it: about 1% of the work. By instruction count the map takes 0.2 ms.
- **No change of light holds up a frame.** How bright a lamp is and its colour are numbers the program is given with every frame, so a lamp switched, dimmed or fading bakes nothing. A light that a person moves, its beam or the Frame's size needs a new map, and the frame that needs it draws it first. No frame falls back to the slow way for it, and none shows an old light.
- **The room's light never holds up a picture** ([`player/plane_renderer.py`](../../player/plane_renderer.py)). Before, a finished picture could not be shown once the room's light had changed, so the screen waited for a new drawing, and a lamp that kept changing could freeze a video. Now the last finished picture stays showable, a playing video takes the new light with its next frame, and a still is drawn again beside the display. What a person sets (a Position, a correction, the Frame's lighting) is still waited for, because the console tells them when it shows.
- **Even light reads no map.** While only washes are lit, the light is one colour for the whole picture.
- **A look is read only for what it was baked for**: the map for its close lights and the Frame's size, the table for its contrast, gamma and tone.
- **The table is the smallest that is close enough.** `curve_error` bounds a size's error for the Display's settings; the first size within 0.3 of a level of 256 is used. 256 entries do for most settings the console offers, 4096 for a few with high contrast and low gamma. When none is close enough (a very steep tone curve), the curve is worked out per pixel. Size matters more than anything else here: a real picture reads the table all over, and one that misses the GPU's small texture cache costs more than the rest of the look.
- **What cannot change within a program is a constant of it**: that the source is video, how many placed lights the Frame has, and that no light passes the paper's white, so no highlight rolls off. As a uniform, the GPU works out both sides at every pixel. Sums that are the same for every pixel are done once on the CPU.
- **A finished target's old picture is not loaded** (`glInvalidateFramebuffer`): every draw covers it whole.
- **A GPU that refuses a texture or a baked program draws the exact way** for that video. Nothing fails. So does a lamp set nearer the wall than the mat is deep (at most 20 mm), whose shadow has another shape.

The exact look stays the reference: the bake and both draws are made from the same GLSL functions ([`player/look_shader.py`](../../player/look_shader.py)), and [`player/geometry.py`](../../player/geometry.py) stays the one scalar model.

## What it costs

- **Instructions a pixel, video, by Mesa's compiler for this GPU** (not timed; the first version had 161): even light 91; an even, a far and a close light 122; an even, a close and two far lights 137. Add 18 while some light is brighter than the paper's white.
- **More per frame than a full-size map would cost by count** (13 instructions with the three lights above, about 1.5 ms at 2995 x 2140), against its 51 MB read with every frame, which measured 1.7 to 1.9 ms. The timing on the Pi decides which is faster. The small map is the simpler one either way.
- **Memory:** about 0.5 MB a video, where a full-size map took 17 MB at 1080p and 51 MB at 2995 x 2140.
- **A still under a fading lamp** is drawn again the exact way for each new light it can keep up with. It does not hold up the display, but it takes GPU time from a video playing beside it.
- **Shader programs:** seven are linked for the first video instead of one (two for the bake, four for the baked look, the exact look for video), while it is prepared. How long that takes on the Pi is not measured. Switching the paper profile on or off while a video plays links its programs then, as before; so does adding a placed light in the console, once.

## Measured

On the fireplace Pi, 2026-12-30, GPU mostly at 960 MHz, 79 to 86°C, the decoder idle. Median milliseconds of GPU time for a whole frame, three lights; 30 frames a second leaves 33.3.

| Clip, finished at | Exact | Baked, first version (4096 x RGBA16F) | Baked, 256 x one channel |
|---|---|---|---|
| 1704 x 1216, at 1920 x 1080 | 22.9 | 13.3 | not timed |
| 1704 x 1216, at 2995 x 2140 | 66.9 | 34.9 | 24.5 |
| 3000 x 2140, at 2995 x 2140 | 69.2 | 37.5 | not timed |
| 3840 x 2160, at 3840 x 2160 | 88.7 | 45.3 | 33 to 35 |
| two 1704 x 1216, at 1920 x 1080 | not timed | 25.9 | not timed |
| two 3000 x 2140, at 2995 x 2140 | not timed | 74.4 | not timed |

The last column used a trial of the table, not the code merged here, which keeps three channels in three rows of one tile and has the shorter program above. All of these predate the small map. The 3840 x 2160 figures of that trial were taken on a hot Pi whose clock dropped at times.

**Heat,** 9,000 frames at 30 a second at 1920 x 1080, first version: exact 68% GPU busy and 76°C in the last minute, baked 39% and 71°C, exact again 68% and 76°C. At 2995 x 2140 both kept the GPU 99% busy, so they do not compare.

**Two 4K videos at once** do not fit on one Pi. Two at 1080p do. One Pi per Display is the way to full 4K on both.

## Alternatives

| | Gives up |
|---|---|
| **A small map of the smooth light, the shadow by formula, and a curve table (chosen)** | a few more instructions a pixel |
| A full-size map of the light or of each light's shape | 17 to 66 MB a video, and a new map takes many frames |
| A small map of all of the light, shadow included | the mat's shadow edge, which is a pixel sharp |
| One 3D table for the whole look | the light differs by place, so one table cannot hold it |
| A cheaper approximation of the lights | the physics the owner's by-eye setup rests on |
| Finish videos smaller and let the display controller enlarge them | sharpness, always, also where the GPU keeps up |

## What this leaves

- **The video size limit is unchanged**: at most 1080p's pixel count. Raising it waits for the timing below, and belongs to [0045](0045-convert-only-what-does-not-fit.md).
- **Full 3840 x 2160 is at the limit**, with no room for the rest of the Player's work.
- **The merged program and table have not been timed**, nor any frame with the decoder running beside it.

## Proof

- **In CI** (software GL, `tests/native_fit_pass_harness.py`): baked scenes within one level of the scalar reference (mat shadow, spotlight, even light, correction, screens turned 90 and 270 degrees, three close lights, four far lights, no light, no mat; the paper profile's flat greys within one level of the exact look); a lamp switched, dimmed and coloured is right at once with nothing baked or linked; one look taken through changes of light, matched light, turn, size, contrast, gamma and correction is right on every frame; a light moved with every frame is right on every frame; a playing video links nothing when a lamp comes on; a steep curve, and a GPU that refuses a texture or a program, take the exact path.
- **In tests:** `tests/test_look_bake.py` (the table's error is never judged smaller than it is; the mat's shadow is two lines and a smoothstep for lights anywhere) and `tests/test_plane_renderer.py` (baked before it plays, forgotten when it goes, never for a photo; a light that changes at every refresh holds up neither a video nor a still).
- **In a simulation** (numpy, not committed): the 256 x 256 map, with half floats and the GPU's 8-bit smoothing, was at most half a level of 256 from the exact light over 60 random close lights and six chosen ones, at two Frame sizes. A cone with a very narrow feather can differ more within the feather itself, whose edge is then about a tenth of a pixel out.
- **On the Pi:** `python3 -m scripts.render_bench.look_cost` ([runbook](../runbook.md#the-render-bench-and-pi-testing-before-merge)) gave the numbers above. Not run: the render bench, and a repeat with the merged program.
