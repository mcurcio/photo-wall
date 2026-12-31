# Debian packaging module

This module builds the Node's software as Debian packages and puts them into the Node's images. [Decision 0019](decisions/0019-debian-packaging-with-debhelper.md) owns the design and its reasons; this page owns how the built system works and how to run, prove and change it. Central stays an OCI image built by Docker and uv; it is not part of this module.

## What is built

One source package, `photo-wall` (`debian/`, `3.0 (native)`, `debhelper-compat (= 13)`, plain `dh`), is built by `dpkg-buildpackage` in a pinned Debian trixie arm64 container. It produces these binary packages, each owning one directory, `/usr/lib/photo-wall/<name>/`, so no file has two owners and no list names files:

| Package | Holds | Installed in |
|---|---|---|
| `photo-wall-common` | `contracts`, `nodeapi`, `rules` (what a Pi and Central both work out), less the modules only Central imports (`debian/rules` `CENTRAL_ONLY`: `nodeapi/hub.py`, `contracts/node_release.py`, and the release pipeline's `contracts/node_rollout.py`) | base, app root |
| `photo-wall-uplink` | `uplink` (stdlib-only) | base, app root |
| `photo-wall-node-kernel`, `-host`, `-display`, `-health`, `-page`, `-apps`, `-boot` | one Node context each; `-display` is the one architecture-dependent context (the Meson-built shell, the diagnostic client and `abi.json`) | base |
| `photo-wall-frame-client` | the frame client's `.so` | app root |
| `photo-wall-player` | `player/` and its launcher | app root |
| `photo-wall-node` | the composition: units, slices, the target, system users, runtime directories, the bus configuration, the eight base launchers, `abi.json`; Depends on every context at its exact version and on `nats-server (= the pin)` | base |
| `photo-wall-netboot-init` | stage 1 and an initramfs-tools hook that copies it, `uplink` and the CA bundle into the netboot initramfs | the scratch root that builds the initrd |

Also in the local repo, built or fetched but not part of the source package: `python3-nats` (`debian-packaging/python-nats/`, the pinned nats-py sdist built with pybuild), upstream's own `nats-server` arm64 `.deb`, checked against a pinned sha256, and Photo Wall's Weston, `weston`, `libweston-14-0` and `libweston-14-dev` ([Weston](#weston)).

Rules the build enforces:

- **Versions are content-derived.** Each binary's version is `0+<12 hex>` over its installed tree and its Depends (`debian/content-versions`, run from `override_dh_gencontrol`), so an unchanged part keeps its version, its image keeps its bytes and a Central-only release gives no Node a new digest.
- **Depends cannot drift from imports.** `scripts/import_check.py` runs inside the build (`execute_after_dh_install`; it is not a test target, so `nocheck` cannot skip it). It refuses a build when a package's declared Depends differ from what its modules directly import, when a third-party import root's owning Debian package is missing from Depends, or when a Depends entry is unused. It also refuses a `photo-wall-common` module that no Node program (a launcher's entry or stage 1) reaches, so a module only Central imports cannot ship to the Node and a Central-only edit keeps every Node package's version. The edges the `layers` contract in `pyproject.toml` lists as `ignore_imports` (the retiring upward edges) are exempt.
- **Each launcher sees only its graph.** `appliance/launchers/<name>/__main__.py` puts on `sys.path` its own context and the lower layers import-linter allows; programs run as `python3 -I -B <dir>` ([0014](decisions/0014-reaching-central-from-every-boot-stage.md)), so no `.pyc` lands in the RAM root.
- **ABI ids have one writer each.** `photo-wall-node` writes `base_abi` (a hash of its expanded Depends and `debian-packaging/image-format.env`); `photo-wall-node-display` writes `graphics_abi` (`debian/graphics-abi`, over the Meson outputs of the display and frame client and the third-party runtime they resolve to, never the context's Python) and the declared `plugin_abi`.

## Where each fact lives

| Fact | Home |
|---|---|
| What each package depends on | `debian/control` |
| The Debian snapshot pin (archive and security suite, one instant) | `debian-packaging/snapshot.list`; its first line's instant is `SOURCE_DATE_EPOCH` (`debian-packaging/snapshot-epoch.sh`) |
| nats-server version and `.deb` sha256 | `debian-packaging/nats-server.env` (read by `debian/rules`, `build-repo.sh` and `scripts/nats_server.py`; a test holds `compose.yaml`'s hub image equal) |
| nats-py version | `debian-packaging/python-nats/upstream.env` (a test holds it equal to `uv.lock`) |
| Weston: Debian's version, our local version, the `.dsc` sha256 | `debian-packaging/weston/upstream.env` (read by the builder Dockerfile's `weston` stage, `build-weston.sh`, `build-repo.sh`, `debian/rules` as `${weston:Version}` and base-image.yml's installed-version check) |
| Weston's patches | `debian-packaging/weston/patches/` and its `series` |
| OS features (SSH, time, resolver, device packages) | `appliance/rpi_image_gen/` layers, never a Photo Wall package's Depends |
| The image format (squashfs options, base-ABI input) | `debian-packaging/image-format.env` |

## Build steps

| Step | Command | Gives |
|---|---|---|
| 0. Weston | `debian-packaging/build-weston.sh --output <new dir>` | `weston`, `libweston-14-0` and `libweston-14-dev` at the local version |
| 1. Packages and local repo | `debian-packaging/build-repo.sh --output <new dir> [--weston <step 0's dir>]` (without `--weston` it runs step 0 itself) | the `.deb`s and an apt `Packages` index, a flat repo read as `deb [trusted=yes] file:<dir> ./` |
| 2. Base | [base-image.yml](../.github/workflows/base-image.yml): rpi-image-gen installs `photo-wall-node` by name from the local repo | the base squashfs |
| 3. Release root | `debian-packaging/build-root.sh --repo <dir> --package photo-wall-player` (the app root, the one release root since [0034](decisions/0034-central-schema-consolidation.md): `photo-wall-node-central-session`, `photo-wall-node-manager` and `photo-wall-app-manager` and the manager root are gone): `mmdebstrap` from the pin and the repo, `debian-packaging/seal-hook.sh` and `scripts/seal_root.py`, `mksquashfs`; built twice on a cache miss, two image digests must agree | `<role>.squashfs` and its reference |
| 4. Release writer | `python -m scripts.node_release_writer write ...` | `components.json`, the repo's `.deb`s byte for byte and the stamp; it refuses an image over its memory line (`appliance/kernel/capacity.py`) |
| 5. Stage 1 | `photo-wall-netboot-init` is installed into base-image's scratch root, where `update-initramfs` runs its hook; `scripts/build_netboot_bundle.sh` assembles the boot tree | the netboot bundle |

[node-components.yml](../.github/workflows/node-components.yml) runs steps 0, 1, 3 and 4 once per pipeline run (its `weston` job restores step 0 from a cache keyed by its inputs or builds and saves it; its `debs` job builds the repo twice from that one Weston and requires equal indexes); the base, the wall e2e and the PID1 scenarios consume its output ([CI module](module-appliance-ci.md)). The Docker toolchain is arm64 whatever the host is. Build scripts use Docker's `default` builder unless `PHOTO_WALL_NODE_BUILDER` names another.

## Proving the packages

Tests prove behaviour through the built artifact, in `tests/debs/`. Each needs `PHOTO_WALL_LOCAL_REPO` naming a `build-repo.sh` output directory and Docker, and skips without it:

| Test | Proves |
|---|---|
| `test_local_repo.py` | every package of `debian/control` at its own version, the pinned third-party packages, Weston above Debian's version with a DRM backend that carries the patch, and an apt that installs the whole set through the repo |
| `test_display_packages.py` | the display and frame client's installed files, aarch64 ELF, the display's exact Weston Depends resolving to our build, and `abi.json` recomputed independently |
| `test_context_packages.py` | each context imports in an isolated interpreter from its runtime directories alone |
| `test_node_package.py` | `photo-wall-node`: every launcher imports, every unit's `ExecStart` exists, the target is enabled, the users and directories are installed, `base_abi` recomputes |
| `test_netboot_init.py` | the initramfs hook's tree imports stage 1, and `uplink` runs on the device's python3 and OpenSSL ([0014](decisions/0014-reaching-central-from-every-boot-stage.md) section 11) |
| `test_pins.py` | the pin files have one reader each and agree with `uv.lock` and `compose.yaml`; the display names Weston only through `${weston:Version}` |

`tests/test_weston_patch_check.py` (unit tier, no Docker) proves the build's patch check on small source trees and holds the patch's own added lines to it.

The real-systemd proof is the [PID1 scenarios](evidence/player-node-handoff-support/node-lifecycle-qualification.md). Nothing here boots a Pi.

## Changing it

- **Bump the Debian snapshot.** Edit both timestamps of `debian-packaging/snapshot.list` (`YYYYMMDDTHHMMSSZ`, one instant). Every cache keys on it, so the build container, the base, the roots and the initrd root rebuild; re-stage the whole TFTP bundle ([runbook](runbook.md#player-provisioning-stage-the-netboot-bundle-and-read-its-console-0014)).
- **Bump nats-server.** Edit both lines of `debian-packaging/nats-server.env` from the release's `SHA256SUMS`; `compose.yaml`'s hub image must move with it (`test_pins.py` fails otherwise).
- **Bump or re-patch Weston.** For a new Debian Weston, set `WESTON_VERSION` and `WESTON_DSC_SHA256` (`sha256sum` of the `.dsc` under the pin's `pool/main/w/weston/`) and reset `WESTON_LOCAL_VERSION` to `<version>+photowall1`. For a patch change, bump the `+photowallN` suffix. A snapshot bump that brings a new Debian Weston, a security update included, stops the `weston` container's build until you do: that stage refuses a `WESTON_VERSION` that is not apt's `weston` candidate at the pin. Then run `debian-packaging/build-weston.sh --output <new dir>`. If a patch no longer applies, `dpkg-source` stops. If new code adds a plane mask in a form the patch misses, `scripts/weston_patch_check.py` usually stops the build (a tripwire, not a proof: see its row below). Refresh the patch against the new source, keeping its DEP-3 header.
- **Add an OS dependency.** Put it in an `appliance/rpi_image_gen/` layer. A Photo Wall package never names an OS feature.
- **Add a Python module or context.** Place it in the package whose layer it belongs to; if the import check refuses a Depends line, fix `debian/control`, not the check.

## Weston

The Node runs Photo Wall's build of Debian's `weston` source package ([0019's addendum](decisions/0019-debian-packaging-with-debhelper.md#addendum-2026-10-17-carrying-a-patched-debian-package)). The build adds one patch, `0001-backend-drm-use-64-bit-plane-masks.patch`. Weston's DRM backend keeps the planes a buffer or view may use as a mask with one bit per plane index. Upstream that mask is 32 bits wide, and the Pi 5's vc4 has 56 planes, so two planes shared a bit and the first HDMI output's primary plane (index 54) was never offered to a client buffer. The patch does three things:

- It widens every plane mask to 64 bits, built by one helper, `drm_plane_mask_bit()`, which asserts the index fits; a `static_assert` holds `drm_fb::plane_mask` to that width.
- On a device with more than 64 planes it keeps 64, dropping the lowest overlays first (with a log line each) and a primary or cursor plane only when overlays alone do not make room. Weston sorts planes highest zpos first, so without this the dropped planes would be the lowest, which on vc4 are the primaries. The Pi 5 has 56, so nothing is dropped there.
- It writes each plane's KMS id, type and index to Weston's `drm-backend` debug scope, read by starting Weston with `--logger-scopes=log,drm-backend`: lines such as `[plane] 83 (primary) has plane index 54`.

What no automated tier proves: Weston's DRM tests need a KMS device, so CI compiles the patched DRM code and runs Weston's other tests, but never runs the mask or the drop branches. The proof on hardware is a Pi bench check: with the `drm-backend` scope on, plane 83 (primary) has index 54 and no `skipping` line appears; and, once the Player's pictures go to planes, the scope's debug output shows a client buffer placed on plane 83.

| Piece | Does |
|---|---|
| `debian-packaging/weston/upstream.env` | the pin: Debian's version, the local version and the `.dsc` sha256 |
| builder Dockerfile, `weston` stage | fetches the `.dsc` from the pin's archive and refuses a wrong sha256; fetches the tarballs and installs Weston's `Build-Depends` |
| `debian-packaging/build-weston.sh` | runs offline as a named user (Weston's Xwayland test needs one): `dpkg-source -x`, the series, the changelog entry, the patch check, then `dpkg-buildpackage -b` with Debian's rules and tests |
| `scripts/weston_patch_check.py` | a text tripwire for a Weston bump: refuses the build while any `*plane_mask` is narrower than `uint64_t`, any `*plane_idx` bit is shifted from a 32-bit one, or a guard or the `static_assert` is missing. A mask under another name or a `BIT()` macro passes it; the guarantees are the patch's helper and `static_assert` |
| `build-repo.sh` | checks the three `.deb`s are at the local version, installs them in the build root (so `graphics_abi` hashes our Weston), and adds all three to the repo. No Node installs `libweston-14-dev`, but every image built FROM the build container holds Debian's, which Depends on `libweston-14-0` at exactly its own version: with ours in the repo, installing `photo-wall-node` there upgrades it instead of removing it (`test_local_repo.py` proves the PID1 fixture's install keeps `pkg-config libweston-14`) |
| `debian/control` | `photo-wall-node-display` Depends on `weston (= ${weston:Version})` and `libweston-14-0 (= ${weston:Version})`. Both are needed: Debian's `weston` would accept an unpatched `libweston-14-0` |

The image needs no change. The base installs `photo-wall-node`, and the display's exact Depends pull our Weston from the local repo. base-image.yml also requires `weston` and `libweston-14-0` at the local version. Two local builds of the same commit gave byte-identical `.deb`s (bench, 2026-10-17); CI does not re-check this, since the `debs` job builds the repo twice from one restored Weston.

## Deviations and costs

Findings recorded while building are in [the repository errata](../.claude/errata.md) under `E-0019-*`; [0019](decisions/0019-debian-packaging-with-debhelper.md#built-this-pr-deviations-from-the-design) lists the ones that change the design. Known costs: we carry our own Weston, whose patch must be rechecked against every Debian Weston update the snapshot pin takes in (the `weston` stage stops the build until it is), and whose CI cache miss is about 5 minutes; versions do not sort; a launcher's `PATH` exposes every module of the package directories it reaches, not only its closure; a root's builds are reproducible only with the hostname and `SOURCE_DATE_EPOCH` the recipe fixes.
