# Development setup and recovery

Status: central, PostgreSQL, and the Procrastinate media worker launch together. Earlier two-Player/three-Output and native evidence established the MVP shape. Final committed-revision evidence remains required for the complete demo, authenticated browser walkthrough, current exact-image native paths, and automatic central rollback; physical qualification also remains outstanding. Follow the [delivery checklist](implementation-checklist.md) and [evidence](evidence/README.md); do not treat earlier local-state evidence as acceptance of the current design.

## Local launch

Prerequisites: Git, Docker Engine/Desktop with Compose, and Python 3.12 for development tests. Docker runs the central Python dependencies and PostgreSQL; no paid runtime service is required.

```sh
git clone https://github.com/mcurcio/photo-wall.git
cd photo-wall
git checkout feat/runnable-mvp
python3 scripts/configure.py
docker compose up -d --build --wait
curl --fail http://127.0.0.1:8000/healthz
```

Open `http://127.0.0.1:8000`. Read the operator token from the private `.env` file and enter it once to sign in; the browser stays signed in for 30 days ([signing in and Log out](#operator-console-signing-in-and-log-out)). The script creates `.env` with mode 0600 and never overwrites it. No credentials are committed. The development listener and database port bind only to loopback. Appliance deployment requires the separately configured HTTPS/PXE trust boundary; this local listener is not that deployment.

The operator interface lists Players and Outputs, creates persistent Frames, binds equipment, retires a Player, and sets each Frame's position and brightness on its page (live on the Display, then Done). It creates and edits Sources and Scenes, schedules Programs, starts/finishes/cancels Runs, and shows source/worker health. Program timestamps use the browser's displayed local time zone. Connect Immich before creating a Photo source ([connecting Immich](#connecting-immich)): a deployment sets it in Central's environment, and Settings › Photo library takes a pasted one with no file and no restart. The disposable browser walkthrough below covers these controls; final-revision delivery evidence remains separate. With the scheduler enabled, `/healthz` answers 503 only when Central cannot serve: the database is unreachable, or the scheduler loop is `starting` (no tick completed yet), `stale` (no tick completed within the last 10 monotonic seconds) or `stopped`. Each tick runs its steps (`reconcile`, `runtime`, `planning`, `settle`, `measurement`, `node-retention` for node records: [0033](decisions/0033-central-write-load.md)) on their own; when one fails the answer is still 200, with `"status": "degraded"`, `scheduler.status` `degraded` and `scheduler.steps` giving each step's `status` (`ok` or `failing`), `since` and a sanitized `reason` (the exception's type and where, never its message). The log has one line when a step starts failing and one when it recovers. Explicit test mode can disable the scheduler and retain database-only health semantics. A green `/healthz` reports service liveness, not observed presentation. Central's database connections come back by themselves once the database does, however long it was away (`central/db.py` `Database`; before 2026-10-28 an outage longer than five minutes left every request refused with `TooManyRequests` until a restart). A deployment should still point its liveness probe at `/healthz`, so a Central that cannot reach a working database is restarted; the owner's deployment (`mcurcio/iac`) probes the port only.

When a calibrated Frame shows a current readiness failure, follow the
Frame-specific guidance on its Frame page: reduce concurrent video/effect work
or use lighter media for `capacity`;
check supported media or choose another item for `decode`; inspect Player
storage/network and Central delivery for `download`; inspect the Player cache
and Central delivery path for `integrity`. Unknown codes receive generic
diagnostic guidance. If the Player is silent, restore its Central connection
and wait for a fresh accepted report before acting on an older failure. These
reports describe preparation/readiness; neither they nor the enrollment
connected-Output observation confirm visible pixels. See the
[readiness projection contract](operator-console-ux-design.md#current-player-readiness-failures)
for the epoch, offer, binding and time filters.

The worker needs no connection configuration: connections are rows in Central's database, and it remains healthy while none exists. Its Compose healthcheck is the module entry point `python -m media.healthcheck`, which composes the repository through the worker's own `build_repository` and exits 0 only when a worker beat its queue heartbeat within the stalled-worker window (`central/infra/runtime.py` `worker_running_in`, 30 s, the window rescue uses to call a worker dead; the console's "not running" reads the same). It is read on the database clock in one plain read transaction that takes no media lock ([one media clock](module-media-worker.md#one-media-clock)), so the probe container's clock is never compared with a database time. A missing database URL, an unreachable database, or no heartbeat exits 1. Compose consumes worker health only for `--wait`; nothing restarts an unhealthy worker. Never write a healthcheck as an inline `python -c` snippet that imports first-party code; `tests/test_compose_healthchecks.py` refuses one. Its configuration is described in [the worker module](module-media-worker.md). Never put an Immich API key in Source definitions, Player configuration, the repository, logs or command-line arguments; its ways in are the deployment's secret (`PHOTO_WALL_IMMICH_API_KEY`, [the deployment's Immich](#the-deployments-immich)) and the key field of Settings › Photo library. The [Immich fixture](module-immich-fixture.md) generates its own synthetic media and disposable keys for reproducible tests.

### Connecting Immich

A deployment sets its Immich in Central's environment ([the deployment's Immich](#the-deployments-immich), below); Settings then shows it read-only. For local and development use, and for a second Immich user, paste a connection in Settings instead:

Open **Settings › Photo library** (`#/photo-library`) and press **Add a connection**. Enter a name, the Immich address (for example `http://immich.local:2283`; Hearth appends `/api` when it is missing, and plain `http` is accepted) and an API key made in Immich (Account settings › API keys) with the [permissions below](#the-library-key). **Save** stores the connection and asks the media worker to check it at once: within about a minute the row reads Immich's own counts ("41,203 photos · 2,110 videos · 212 albums · 96 people") and the Immich user the key belongs to. These are Immich's totals, archived photos included; a pool never includes archived photos, so a Source of everything can show fewer photos than this count. No file and no restart: the worker picks a new or changed connection up at its next task.

- **The key is never shown again.** After Save the row reads only "Key ending …1234". To change it, press **Paste a new key**; leaving the key empty while you rename or re-address the connection keeps the stored one. The key is kept in Central's database, written through the API and never read back ([decision 0020](decisions/0020-immich-key-in-central-database.md)): a database backup holds it, so treat backups as secret.
- **Check now** asks the worker to check the connection again; it also checks every 15 minutes on its own.
- **Remove** is refused, in plain words, while a Photo source or an unsaved draft uses the connection.
- **A connection belongs to the Immich user of its first passing check.** Pasting a key of another Immich user reads as a problem (below); a second Immich user is a second connection.
- **A private certificate authority** must be in the media worker's system trust store; there is no per-connection CA file.

#### The deployment's Immich

Owner, 2026-10-12: "The immich url and api key should be injected by iac"; he chose read-only in Settings. Central reads the address and the key from its environment at every start and keeps one connection, marked as set by the deployment, in step with them (twelve-factor configuration; shown read-only like Grafana's provisioned data sources). The rule's one home is `central/photo_library/provisioning.py`.

| Variable | Holds |
|---|---|
| `PHOTO_WALL_IMMICH_URL` | The Immich address, as Settings takes it (`http://immich.local:2283`; `/api` appended when missing) |
| `PHOTO_WALL_IMMICH_NODE_URL` | Optional: the address the Pis use for [their everyday photos](#a-nodes-everyday-photos-and-what-comes-next), when they cannot reach the one above (a name that only Central's cluster resolves). Give the address Immich's web page has on the home network; if that one turns `http` into `https`, give the `https` one, because a Pi follows no redirect. Unset: the Pis use the address above |
| `PHOTO_WALL_IMMICH_API_KEY` | The API key, with the [permissions below](#the-library-key) |
| `PHOTO_WALL_IMMICH_API_KEY_FILE` | Instead of the key itself: the path of a file holding it (a mounted secret). Set one of the two, never both |

- **In the owner's deployment** (`mcurcio/iac`) the key is already the `photo-wall-immich` Secret's `api_key` (from 1Password); a pull request there gives the `central` container `PHOTO_WALL_IMMICH_URL` as a plain value and `PHOTO_WALL_IMMICH_API_KEY` from that Secret by `secretKeyRef`, never on a command line. With Compose, put both in `.env`; `compose.yaml` passes them to `central` (empty means unset).
- **Settings shows it read-only:** "Set by your deployment. Change its address or key there.", with its health, Immich's counts and **Check now**, and no Change, Paste a new key or Remove. The operator API refuses to change or remove it (409 `connection_managed`). A key problem's fix reads "Set a new API key in your deployment; Hearth uses it from its next start." The key is never shown, as for a pasted one.
- **Changing it** means changing the deployment and restarting Central: a new key or address updates the same connection in place and checks it again; it keeps the Immich user of its first passing check, so a key of another Immich user reads as a problem, as in Settings.
- **The first start** takes over an existing connection rather than adding a second: one with the same key, else the same address, else the oldest one still waiting for its address and key since the delivery 4 upgrade (below). It keeps that connection's Sources and pools, and its name unless the name is still its internal ref (the upgrade's rows, such as `immich-main`): that one is renamed "Immich" at the next start, since a managed connection cannot be renamed in Settings. With none, it adds one named "Immich" ("Immich 2" when that name is taken).
- **Removing both variables** makes it an ordinary connection at the next start: it keeps its address, key, Sources and pools and can then be changed in Settings. Nothing is deleted. Setting them again takes it back.
- **Only one of the two** (or both key variables, an unreadable or empty key file, an address Hearth refuses) is an error in Central's log at start, "Immich connection from the environment not applied: …", which never names the key. Central still starts, and the connections stay as they were.

**Needs a look.** Each row carries one state: **Connected** (with when it was checked), **Checking** (not checked yet), **Paste the address and key** (a row waiting since the upgrade, below) or **Needs a look**. A connection whose check fails shows a card, on the page and on **Home**, with one fix. **Photos keep playing** while it does: each Source's last pool stays on the wall, and new photos wait until the connection is healthy again.

| Card | Fix |
|---|---|
| "Immich rejected the API key." | **Paste a new key** |
| "The key cannot do everything Hearth needs. Make a key with these permissions: …" | Make that key in Immich, then **Paste a new key** |
| "Immich 3.0.0 is older than 3.1.0. Update Immich, then check again." | Update Immich, then **Check again** |
| "Hearth cannot reach Immich at <address>" | Check the host and network, then **Check again** |
| "Immich answered in a way Hearth does not understand." | **Check again**; **Details** shows the code |
| "This key belongs to <found>; the connection belongs to <expected>" | **Paste a key for <expected>** |

Two notes are shown without stopping anything: "Immich 2.7.0 is newer than Hearth has been tested with; it keeps working", and the full-size-copies note (Immich keeps full-size copies only when its image settings say so). Only RAW needs them: Hearth reads JPEG, PNG, WebP, HEIC and AVIF originals itself and fetches an edited photo's full-size copy, which Immich always keeps, so with full-size copies off only an unedited RAW photo plays at Immich's preview size on a Frame larger than the preview. Turn on full-size copies in Immich to show RAW photos in full.

**After upgrading to delivery 4.** The private connections file, its `connections` volume and `PHOTO_WALL_CONNECTIONS_FILE` are gone. Each connection name in use becomes an empty row on Settings › Photo library reading "Paste the address and key of this Immich to start new photos again"; existing Photo sources keep pointing at it. Until that row has its address and key, no new photos play and Frames keep their last photo. A deployment gives it them through [the deployment's Immich](#the-deployments-immich): Central's first start with both variables fills that row (it keeps its name and Sources) and checks it; pasting them in Settings is the way without a deployment. Existing Sources are converted to the new queries: a Source that asked for non-favourites only now selects all photos, and every Source now leaves out screenshots, so a pool may shrink. A photo placed by hand on a Scene before the upgrade keeps playing and can still be prepared; if it was edited in Immich since, its preparation fails and you pick it again ([authored media](module-authored-media.md)). **The owner's deployment:** the worker environment in the infrastructure repository (`mcurcio/iac`) still names the connections file and mounts its volume; a follow-up pull request there removes both and sets `PHOTO_WALL_IMMICH_URL` and `PHOTO_WALL_IMMICH_API_KEY` on `central` from the same Immich address and `photo-wall-immich` Secret the file was made from, and the owner merges it once this release is deployed. The old private file can then be deleted with the deployment's secret-management procedure.

### The library key

Make the key in Immich with exactly these permissions and no upload, edit, delete, share or administration permission. The list has one home in code, `central/photo_library/policy.py` (`REQUIRED_PERMISSIONS`); a key missing any of them reads "The key cannot …" with the missing ones listed, and its connection needs a look until a key with all of them is pasted.

| Permission | Used for |
|---|---|
| `user.read` | Which Immich user the key belongs to |
| `asset.read` | Searching Immich for a Source's photos, and its places |
| `asset.statistics` | The photo and video counts, and a Source's "up to N" |
| `album.read`, `album.statistics` | The album list and count |
| `person.read` | The people list and count |
| `tag.read` | The tag list |
| `asset.view` | Thumbnails and Immich's previews, which preparation fetches when they cover the wall's largest Frame |
| `asset.download` | Full-size copies and videos for preparation |
| `asset.edit.get` | Reading a photo's Immich edits, so an edit makes a new revision |
| `face.read` | Where faces are in a photo (read by delivery 5a's photo fit) |

What each feature reads is in the [media module](module-media.md#connections-and-health). Never put the key in a command argument, a log or a committed file.

In the Scene form, keep live source selection for a changing collection, or
select **Choose a photo or video for each Frame** to keep a specific current
asset for each participating Frame. Each chooser lists only media compatible
with that Frame. The Scene and its references save together; pool membership
and compatibility are rechecked centrally. Playback still requires
prepared media.
The [authored-media contract](module-authored-media.md) describes retention and
capacity. Development checks for this form require Node.js and execute its
event flow with a synthetic DOM; this is separate from the authenticated
browser walkthrough.

For immediate activation, choose a priority and whether an already active Scene
should be ignored, restarted, or queued. Queue requests require an expiry;
**Force** is an explicit override. Queued and ignored requests report their
actual outcome without claiming that a new Run started.

`PHOTO_WALL_HORIZON_SECONDS` defaults to 300 seconds and `PHOTO_WALL_RENEWAL_SECONDS`, the plan renewal quantum (at most 60), to 30; the [wall demo](module-wall-demo.md) shortens both. In the scheduler's PostgreSQL transaction, the media repository records each bounded preparation request and defers its exact job ID through Procrastinate. The separate worker publishes verified derivatives into the `media` volume. Central mounts it read-only and serves exact authorized bytes; Players never receive an upstream URL or credential. Procrastinate owns dispatch, retry timing, and queue-worker liveness. Hearth schedules only domain preparation, Immich connection and pool checks, and publication/storage maintenance tasks; it retains publication recovery, reservations, and stale-attempt fencing. The worker has a read-only runtime, a private writable media volume, and container CPU/memory limits.

Fresh key-proof enrollment uses `/v1/enrollment/challenge` plus `/v1/enrollment/register`. The single-process Player entry point is `python -m player.service --config /etc/photo-wall/public.json`; see [service configuration and runtime requirements](module-player-service.md). The Player derives its boot context from the Pi's serial and a fresh boot id, creates a new process key, says hello on its control session before Central answers any state, and receives a new central authority epoch. A recognized returning equipment observation restores central bindings; unknown equipment remains unbound. `/v1/player/time` supplies independent authenticated clock samples. Base images are fetched through the node boot offer (`/v2/node/boot-offers/{offer_id}/artifacts/{role}`, by content hash). Physical Pi/PXE and complete current-image qualification remain pending. Startup-only DRM discovery currently requires a Player restart after connector topology changes.

The `database` volume persists all authoritative state, including Procrastinate jobs and release/trial records. The `cache` volume holds the cache root; its `media/` subdirectory holds central authoritative media blobs and preparation files ([decision 0013](decisions/0013-unified-cache-root.md)). There is no `connections` volume any more: Immich connections, keys included, are database rows. Central and worker startup apply forward Hearth SQL migrations under a database advisory lock and check hashes of already-applied migrations; they also install/upgrade Procrastinate's versioned schema. Do not edit an applied Hearth migration; add another numbered migration. Both containers run as an unprivileged user. The exact Python dependency graph is in `uv.lock`.

## Player provisioning: netboot and enroll

A Player has one way in: it netboots. There is no flashed image, no boot ticket, no pre-registration and no mDNS discovery; the kernel command line names Central (`photowall.central=…`, [step 2 below](#player-provisioning-stage-the-netboot-bundle-and-read-its-console-0014)).

1. **Netboot the Pi** on the same trusted LAN as Central. Stage 1 locates Central from the command line and mounts the base; the boot's prepare step downloads the Player app root the boot offer names and mounts it as a squashfs image ([Node control](#node-control)). After the boot offer and its files, a Pi speaks to Central only on its bus and through the Player's own control and media routes ([0034](decisions/0034-central-schema-consolidation.md)). Nothing installs a `.deb` on a Node: the 0009 bootstrapper, `photo-wall-provision.service`, the OS agent, Central's `/v1/app/*` and `/v1/netboot/*` routes and the Player `.deb` are gone ([0019](decisions/0019-debian-packaging-with-debhelper.md)).
2. **Watch the pending queue.** The Player derives its `device_id` from its own hardware serial and enrolls. It appears in the operator inventory (`/v1/operator/inventory`, or the console's Hardware list) as **unbound**; no prior registration is required.
3. **Bind** the pending Player's Output to a Frame from the operator interface, the same control used for any equipment change, then calibrate it.
4. **Unbind** (`DELETE /v1/operator/frames/{frame_id}/binding`) releases a Frame's binding without retiring the Player: the serial can be re-bound later, to the same or a different Frame. This is distinct from **retire**, which is permanent and refuses the serial's re-enrollment.
5. **Reboot** of an already-bound Pi re-associates with its Frame automatically by serial; no operator action is required unless the binding itself needs to change.

Physical Pi boot of the netboot tree is not yet hardware-qualified.

## Player provisioning: stage the netboot bundle and read its console (0014)

[Decision 0014](decisions/0014-reaching-central-from-every-boot-stage.md) changes how the netboot's first stage reaches Central and how it stays alive. None of this is hardware-qualified yet. Its first Pi observations (the M0 and M1 milestones) are still to be recorded.

1. **Stage the kernel, `initrd.img` and DTBs together, from one release.** Download a published GitHub Release's boot tarball, `photo-wall-boot-<revision>.tar.gz` (automation reads its name from the release's `manifest.json`, `boot_image.filename`), check it against the release's `SHA256SUMS`, and take `photo-wall-boot/boot/` from it whole: `kernel_2712.img`, `initrd.img`, `bcm2712-rpi-5-b.dtb`, `overlays/`, `config.txt`, the `cmdline.txt` template, `pieeprom.upd` and `pieeprom.sig`. It is byte for byte the `photo-wall-base/boot/` of the same release's base tarball, `photo-wall-base-<revision>.tar.gz`, which still carries it, without that tarball's base squashfs: the release's seal refuses to publish the two with different trees. Never stage from a CI (Actions) artifact: one exists for every build, including unreleased pull requests, and expires after seven days, while a published release is complete by construction and is what Central mirrors the base squashfs from. `initrd.img` carries that build's stage-1 code, its CA list (copied from that build's base) and its clock floor, all in front of the cached initrd ([`tests/test_build_netboot_bundle.py`](../tests/test_build_netboot_bundle.py)). The kernel package is not pinned, so an initrd from one build must not be paired with a kernel from another. The CA list is as old as that build's Debian snapshot pin and stays that old until you stage again. Stage again when the gateway's certificate chain changes.
2. **Set the cmdline.** `cmdline.txt` is one line. Replace its one `@@PHOTOWALL_CENTRAL@@` placeholder (in `photowall.central=@@PHOTOWALL_CENTRAL@@`) with Central's root and change nothing else: the firmware passes the file to the kernel verbatim, so never add a line or a comment ([`contracts/release.py`](../contracts/release.py) declares the template; the release seal refuses any other shape). The root may be http: stage 1 follows the gateway's redirects to https across hosts (up to ten), refuses any https→http step, and verifies TLS ([`tests/test_uplink_tls.py`](../tests/test_uplink_tls.py)). On failure the console prints the named cause and the redirect hops, never a value to set, because the located origin can come from an unauthenticated first hop ([decision 0014, U7](decisions/0014-reaching-central-from-every-boot-stage.md#requirements-hard-rules)). Stage 1 no longer prints a `set photowall.central=…` note; on an http root it logs only `note: configured root is http: the first hop is unauthenticated`. Keep `watchdog.stop_on_reboot=0 hung_task_panic=1` beside `panic=10`. **Keep `cgroup_enable=memory`; never remove it.** Every release's `cmdline.txt` from the 4 GB tracer release on carries it, so do not add it again; a boot tree staged from an earlier release does not, and must be restaged. The Pi 5's device tree puts `cgroup_disable=memory` in the command line the firmware builds, before `cmdline.txt` ([raspberrypi/linux#6980](https://github.com/raspberrypi/linux/issues/6980)); the kernel's later `cgroup_enable=memory` wins ([raspberrypi/linux commit ab520ab14d64](https://github.com/raspberrypi/linux/commit/ab520ab14d64)). Without it every memory limit on the node is ignored. The base still mounts its store and the Player runs, because the boot tree is staged separately from each Pi's version in Central ([Releases](#releases-and-update-the-wall)): refusing would darken every Player on an older tree. Host Management reports the absence, and the console's Memory limits item warns "memory controller absent: memory limits not enforced". The release seal refuses a `cmdline.txt` that lacks it or repeats it ([`scripts/package_release_artifacts.py`](../scripts/package_release_artifacts.py), [`tests/test_package_release_artifacts.py`](../tests/test_package_release_artifacts.py)); a node release carries that one boot tree, and the node release's seal refuses a release whose `cmdline.txt` differs from it ([`scripts/node_release_artifacts.py`](../scripts/node_release_artifacts.py), [`tests/test_node_release_artifacts.py`](../tests/test_node_release_artifacts.py)). If either liveness parameter is missing, stage 1 boots on and names it (`note: kernel liveness missing: …`; [`tests/test_netboot_liveness.py`](../tests/test_netboot_liveness.py)).
3. **The EEPROM step is the two `pieeprom` files.** On its next boot, the Pi's bootloader updates itself from the TFTP directory to `BOOT_ORDER=0xf21` (SD, then network, then start again) and `BOOT_WATCHDOG_TIMEOUT=120`, and resets once. No SD card is needed ([`tests/test_eeprom_update.py`](../tests/test_eeprom_update.py)). To keep a Pi's bootloader as it is, leave the two files out. The Pi must already boot from the network: its factory boot order has no network entry.
4. **Read a failed boot on the console.** Every stage-1 failure prints one line, `photo-wall[netboot] FAILED phase=<n> cause=<cause> reason=<reason> host=<host> detail=<detail>` ([`tests/test_netboot_init.py`](../tests/test_netboot_init.py)). Some lines to know:
   - `cause=tls reason=untrusted … bundle=sha256:… anchors=… floor=…`: the initrd's CA list does not trust the served chain. Stage a newer bundle.
   - `cause=time`: the certificate's dates disagree with the clock. The line shows the clock state and the time sources tried; offer DHCP option 42 if nothing answered.
   - `cause=not_central reason=status detail=status=404`: the Central behind the gateway is too old to answer `/v1/locate`.
   - `cause=redirect reason=unexpected`: the base fetch was redirected after locate. The next boot locates again.
   - `cause=configuration reason=absent` or `invalid`: `photowall.central` is missing, or is still the template's placeholder.
   - `phase=7 code=<code> detail=<cause>`: mounting the base failed. `detail` is the failing helper's stderr tail or an errno name (`code=boot_loop detail=ENOENT`: no loop driver). The initrd's `mount` is klibc's, not util-linux's, so stage 1 attaches the base's loop device itself and passes only kernel mount options. CI runs this mount path from each built initrd ([`scripts/initrd_mount_probe.py`](../scripts/initrd_mount_probe.py)).
   - `phase=7 code=boot_modules detail=no /usr/lib/modules/<release> in this initrd …`: the kernel and `initrd.img` come from different builds, so the base would get no drivers and the display would never come up. Stage `boot/` from one release, whole.

   After the line, the boot script restarts the Pi. It uses a sysrq emergency restart, not `reboot`; the hardware watchdog armed at stage 1's start is the backstop. `photowall.debug=1` holds the console for 60 s first.
5. **If a Pi is found stalled, look at its HDMI screen before resetting it.** The bootloader's diagnostics page with `order` other than `0xf21` means the EEPROM self-update did not apply. Kernel text with no `photo-wall[netboot]` line and no panic is a hang that nothing in the product resets. `sysrq: Resetting` as the last line means the emergency restart hung and the watchdog did not fire. Record what the screen shows in the evidence. The owner of each boot segment is listed in the [execution contract](execution-contract.md#netboot-stage-1-boot-data-the-clock-record-and-liveness).

6. **Reading Node failures after stage 1.** The V1 provisioner and its `photo-wall-provision.service` are gone ([0019](decisions/0019-debian-packaging-with-debhelper.md)); a Node's programs are the units of `photo-wall-node.target`, read over [SSH](#reaching-a-node-over-ssh) (`journalctl -b -u <unit>`) or on the Node's page (the Details of its Node and Player sections). A unit that systemd could not start logs a status such as `216/GROUP`, `217/USER` or `203/EXEC`: the booted base cannot run it; stage a base whose `base-image` CI leg and [PID1 scenarios](evidence/player-node-handoff-support/node-lifecycle-qualification.md) passed. `cause=time` is a stage 1 fault: it reboots and re-steps the clock on the next boot.
   - Bumping the Debian snapshot pin (developers): see [Changing it](module-debian-packaging.md#changing-it). Every artifact keyed on the pin rebuilds: the base, the initrd build root, the release roots and the CI device root. Re-stage the whole TFTP bundle from that new build.

**Console success on phase 7.** After a successful mount, stage 1 prints `phase 7/7 mount + handoff: modules=<release> files=<n> bytes=<b>`. That line means the initrd's kernel modules were copied onto the base, which carries none of its own. The display drivers (`vc4`, `v3d`) already loaded in stage 1, because `config.txt`'s `dtoverlay=vc4-kms-v3d-pi5` turns the display on. A bundle without that line has no `/dev/dri`. It then prints `phase 7/7 mount + handoff: success dns=<a,b> search=<x>` (where `dns=none` if stage 1 had no resolver discovered). Stage 1 copies its resolver state to the new root's `/etc/resolv.conf`, and the base carries none. Stage 1 then writes `/run/systemd/system.conf.d/90-photo-wall-watchdog.conf` (`RuntimeWatchdogSec=30s`, `RebootWatchdogSec=300s`), so systemd in the base keeps petting the watchdog stage 1 armed. The clock step stage 1 took is recorded in `/run/photo-wall-clock.json`.

## Release sourcing from GitHub (0010)

[Decision 0010](decisions/0010-github-release-sourcing.md): Central **watches the project's GitHub Releases** and records every semver release as a candidate. The worker's sync records each valid release as a node publication in the node release catalog that Fleet › Releases shows, and downloads the bytes the fleet needs (the base squashfs and the node components) into the cache root. Nothing is signed; the sha256 is a corruption check only. The V1 `.deb` promotion (`GET /v1/operator/app/releases`, `POST …/{tag}/promote`, `GET /v1/app/manifest`, the Player `.deb` and the bootstrapper) was removed with the V1 path ([0019](decisions/0019-debian-packaging-with-debhelper.md)); put a release on the wall from the console ([Releases](#releases-and-update-the-wall)).

**Every release carries Galleria.** The pipeline's seal attaches `galleria.zip` to every release with the rest of its files, with no manual step: the Home Assistant integration (`custom_components/galleria/` at the released commit) as HACS installs it, its `manifest.json` versioned from the release tag (v0.35.0 → 0.35.0). The release contract declares it ([`contracts/release.py`](../contracts/release.py) `GALLERIA`), [`scripts/galleria_zip.py`](../scripts/galleria_zip.py) writes it, the packager records it in `manifest.json` and `SHA256SUMS`, and the seal refuses a release without it or with another tag's. A change to the integration or to `hacs.json` releases by itself ([`scripts/release_plan.py`](../scripts/release_plan.py), the release-assets package). Central's catalog reads no Pi file from it.

**Configuration.** Release sourcing is always-on ([decision 0013](decisions/0013-unified-cache-root.md)): the worker polls GitHub and mirrors bytes into the cache root unconditionally; Central serves them read-only. Both mount the one cache root (see the [Central cache subsystem](module-central-cache.md)).

| Variable | Where | Default | Meaning |
|---|---|---|---|
| `PHOTO_WALL_CACHE_ROOT` | central (RO) + worker (RW) | `/var/cache/photo-wall` | The one cache root. Optional (baked default) |
| `PHOTO_WALL_RELEASE_REPO` | worker | `mcurcio/photo-wall` | `owner/name` of the GitHub repo whose releases are polled |
| `PHOTO_WALL_RELEASE_TOKEN` | worker | (unset) | Optional GitHub token; unauthenticated polling is rate-limited to ~60 requests/hour |
| `PHOTO_WALL_RELEASE_POLL_SECONDS` | worker | `900` | Poll cadence in seconds |
| `PHOTO_WALL_RELEASE_API_BASE` | worker | `https://api.github.com` | Base URL of the releases API; unset or empty means the default, an invalid URL fails at boot. Tests point it at a fake origin |

**Poll now (admin-authenticated).** Poll GitHub instead of waiting for the next cadence (coalesced; 202 `{"status": "polling"}`):

```sh
curl -X POST -H 'Authorization: Bearer <admin-token>' \
  http://<central>/v1/operator/app/releases/refresh
```

## Base-image auto-mirror (0012, removed)

[Decision 0012](decisions/0012-netboot-base-auto-mirror.md) served several base images per device, selected by a per-device pin or the latest base-healthy version, with server-side rollback. That whole path is gone ([0019](decisions/0019-debian-packaging-with-debhelper.md)): `/v1/netboot/base`, `/v1/netboot/manifest`, `GET /v1/operator/netboot`, the device pin routes, base-health and `PHOTO_WALL_PER_DEVICE_DEB` no longer exist, and migrations 069 and 070 drop their tables. A Node's base now comes from the release it is offered through its node boot offer, and the operator selects the release in the console ([Node control](#node-control)). The worker still mirrors each needed release's base squashfs into the cache root's `os-images/` subdirectory and the hourly `MaintainCache` sweep keeps the desired ones ([Central cache subsystem](module-central-cache.md)).

## Upgrading to content-keyed OS images (migration 028)

Migration 028 re-keyed every OS image from its release tag to the sha256 of its base tarball ([idempotent jobs](central-idempotent-jobs.md) §8) and carried no produced facts, so each desired OS image downloaded once more after that upgrade. Its upgrade and rollback procedure (a preflight over `app_releases` and the device pins, a rollback of `asset_references` and the release poll's ETag) is **withdrawn**: migration 070 drops `app_releases`, the device pins and the V1 fleet tables ([0019](decisions/0019-debian-packaging-with-debhelper.md)), so the queries cannot run, and a rollback past 070 is not supported (forward-only: restore a database backup instead). A deployment older than migration 028 must first upgrade on a release that predates 0019. The key naming survives: OS images are `os-images/base-<tarball sha256>.squashfs` in the cache root, and a wanted tarball that was deleted upstream is a transient `503` until a download succeeds ([Release sourcing](#release-sourcing-from-github-0010)).

**Rolling Central back past stored protection refusals.** Runtime state (`runtime_state.snapshot`)
records the Run that refused a protected activation or Program as `blocking_run_id` on that
Admission, and only there. Builds before that field forbid the key, so once a protection refusal
has been stored a previous Central build cannot restore runtime state: `/healthz` reports the
scheduler's runtime and planning steps failing on every tick, and operator runtime reads and writes
return 422 `invalid_command`. A state with no stored refusal is unaffected. Prefer rolling
forward. Otherwise stop Central, then run this once before starting the previous build (it only
removes the key, so the refusal keeps its reason; running it again changes nothing):

```sql
UPDATE runtime_state
SET snapshot = jsonb_set(snapshot, '{admissions}', (
    SELECT jsonb_object_agg(key, value - 'blocking_run_id')
    FROM jsonb_each(snapshot->'admissions')))
WHERE EXISTS (
    SELECT 1 FROM jsonb_each(snapshot->'admissions') WHERE value ? 'blocking_run_id');
```

**Rolling Central back past the after-state (migration 071).** Migration
`071_layer_after_end.sql` replaced each stored `retain_on_expiry` flag with `after_end`
([what a Frame keeps](execution-contract.md#what-a-frame-keeps)) in runtime state, offered plans
and locks. Builds before it forbid the key, so a previous Central build cannot restore runtime
state (the same symptoms as above). Prefer rolling forward. Otherwise stop Central, then run this
once before starting the previous build. It maps `keep_this_photo` back to the flag and every
other after-state to no (an ending then no longer clears the kept photo, as before), and lets 071
run again when you roll forward:

```sql
UPDATE runtime_state SET snapshot = replace(replace(replace(snapshot::text,
    '"after_end": "keep_this_photo"', '"retain_on_expiry": true'),
    '"after_end": "keep_nothing"', '"retain_on_expiry": false'),
    '"after_end": "leave_as_is"', '"retain_on_expiry": false')::jsonb;
UPDATE plan_offers SET manifest = replace(replace(replace(manifest::text,
    '"after_end": "keep_this_photo"', '"retain_on_expiry": true'),
    '"after_end": "keep_nothing"', '"retain_on_expiry": false'),
    '"after_end": "leave_as_is"', '"retain_on_expiry": false')::jsonb;
UPDATE assignment_locks SET layer = replace(replace(replace(layer::text,
    '"after_end": "keep_this_photo"', '"retain_on_expiry": true'),
    '"after_end": "keep_nothing"', '"retain_on_expiry": false'),
    '"after_end": "leave_as_is"', '"retain_on_expiry": false')::jsonb;
DELETE FROM schema_migrations WHERE name = '071_layer_after_end.sql';
```

## Operator API: reposition and remove Frames

The operator console edits the wall plan through admin-authenticated routes on central (`Depends(admin)`, like every `/v1/operator/*` route). A Frame has no typed size: its shape and pixels come from its Position box, its physical size from the Display's own size ([0030](decisions/0030-frame-box.md)).

`PATCH /v1/operator/frames/{frame_id}` applies a **partial** placement. The body accepts `surface_id`, `x_mm` and `y_mm` (the Frame's top-left on the wall); any omitted field keeps its stored value — this is a merge, not a replace. An id that no longer exists returns **404 `unknown_frame`**; on success the response echoes the merged placement. Placement is **last-write-wins with no concurrency token** — two operators dragging the same Frame silently overwrite each other and the plan corrects on the next snapshot — because geometry is operator-only metadata: it never reaches a Player, it is independent of the Frame's Position (its box on its screen as it hangs, and the screen's turn), and a move is trivially re-dragged. The route therefore **does not bump `generation` or `configuration_revision` and never invalidates calibration**.

`PUT /v1/operator/frames/{frame_id}/video` sets **Shows videos**, the Frame's own setting: its body is `{"video": true}` or `false`. Last write wins: it carries no generation, changes no configuration revision and never touches the Position, because it changes only what the Planner may put on the Frame (from its next plan). An unknown Frame receives **404 `unknown_frame`**. There is no profile route: a Frame's size and resolution are worked out, never declared.

`DELETE /v1/operator/frames/{frame_id}` removes a Frame only when it is clear and no saved future work still points at it. Existing **409 `frame_in_use`** refusal for a live Run and **409 `frame_bound`** refusal for a bound Output remain in force. Central also refuses a Frame referenced by saved Scene roots or queued activations; a future Program that uses a referenced Scene is included in the reference details. The `frame_referenced` refusal identifies the saved Scene, Program, and queued-activation IDs that block deletion. Edit or remove those saved references, or review the queued activations, then refresh and retry. An unknown id returns **404**. On success it deletes the Frame and returns **200 `{"status": "deleted"}`**.

## Operator console: signing in and Log out

Two modes, chosen by the deployment ([0035](decisions/0035-operator-sign-in-through-an-identity-provider.md)). With `PHOTO_WALL_OIDC_ISSUER` set, people sign in through an identity provider (Keycloak) and Central keeps no passwords: [Signing in through Keycloak](#signing-in-through-keycloak). Without it, Central uses one shared token, and the rest of this section describes that mode.


The design, its protocol and its failure table are owned by [pass A](operator-console-ux-pass2-session.md); what happens to unsaved work is owned by [passes C and D §6](operator-console-ux-pass2-flow.md#6-navigation-routes-and-modules).

**Sign in once per browser.** With no session, the console opens on **Sign in to Hearth**. Paste `PHOTO_WALL_ADMIN_TOKEN` into **Operator token** and press **Sign in**. Central sets an `HttpOnly` session cookie that lasts 30 days from sign-in; reloads and new tabs in that browser stay signed in. The token is never stored in the browser. The cookie holds only an expiry, the address you signed in at and a signature. A console address you opened before signing in (for example `…/#/scenes`) is kept and shown once the first snapshot has loaded.

**When the session ends, your unsaved work is kept.** When the 30 days end or the token changes, the next refresh (within 5 s) signs the tab out, and the same sign-in dialog opens over the console. It reads "Signed out: the session expired or the token changed. Sign in again." and "Your unsaved work is kept until you sign in again." The console behind it is hidden and inert but kept as it was: the last snapshot and every unsaved draft (a Scene in progress, a Show now awaiting a retry) stay, and the refresh pauses. The dialog cannot be dismissed, and it sits above any confirmation that was open. Signing in closes it and puts focus back where it was. A write refused with 401 in the meantime says so; Show now reads "Not started: the session ended. Sign in again, then activate." and keeps its draft.
- *Cost:* until someone signs in again, the previous snapshot stays in the hidden page. It is not shown, but it can be read through the browser's developer tools, including after a token rotation. Log out (below) clears it.

**Log out** (in the header) ends the sign-in in this browser only. It also **discards every unsaved draft in this tab**, without asking, and clears the snapshot: the console starts empty behind the sign-in screen. Save or discard what you are doing first. A cookie copied from this browser keeps working until it expires. To sign out every browser, change the token (below).

**Changing the admin token.** Change `PHOTO_WALL_ADMIN_TOKEN` in `.env` (or the deployment secret) and restart every Central process.
- Every browser is signed out within 5 s and must sign in with the new token. This is the only "log out everywhere".
- Every script still using the old token gets 401 until it is given the new one: the `curl` examples in this runbook and `scripts/demo_wall.py` (`DEMO_ADMIN_TOKEN`).
- Players are not affected; they authenticate with their own enrollment credentials.

**Scripts keep using the bearer header.** `curl`, the demo and the test harnesses send `Authorization: Bearer <admin-token>` and need no cookie, marker header or `Origin`. A Bearer header decides alone: a wrong one gets 401 even if the request also carries a valid cookie.

**403 on a write.** The console shows one alert: "Central refused this write because it did not come from the page you signed in on." Reads still work. The response's `error` says why:

| `error` | Means | Do |
|---|---|---|
| `request_unmarked` | The write lacked the console's `X-Photo-Wall-Console` header. The console always sends it, so a proxy in between is stripping it, or the request did not come from the console. | Check the proxy; scripts should use the bearer header. |
| `origin_mismatch` | The write came from a different address than the one you signed in at (for example the IP instead of the name, or https after signing in over http), or had no `Origin`. | Reload the console from the address you signed in at, or sign in again at the address you are using. |

**Cookie names.** Over https the cookie is `__Secure-photo_wall_session`, marked `Secure`, so an http page cannot plant or overwrite it. Over http it is `photo_wall_session`. Both are `SameSite=Strict` and have no `Domain`. Legacy cookies from the first build are cleared on sign-in and Log out.

**Why the cookie is scoped to `/v1/operator/`.** Browsers send a host's cookies to every port on that host. If the NAS also runs, for example, a photo library on another port, a cookie scoped to `/` would be sent to that library with every request. Scoping the cookie to `/v1/operator/` means the browser sends it only with the console's API requests. This limits exposure; it is not an isolation boundary.

### Signing in through Keycloak

Central is an OpenID Connect client of the deployment's identity provider. It is tested against Keycloak; any provider whose access tokens are signed JWTs carrying roles should work, and one with opaque access tokens does not. **Status: built; the real-Keycloak CI leg is what proves the Keycloak steps below, and it has passed** (`e2e / keycloak`, Pipeline run 820 on `66b52d3`).

**Set up Keycloak, once.** In the realm people sign in to:

1. Create a client for Central, for example `photo-wall`: client authentication on (a confidential client), standard flow on, PKCE method S256.
2. Valid redirect URI: `<console address>/v1/operator/session/callback`, exactly, once per address the console is opened at (the name and the IP are two addresses). Valid post-logout redirect URI: `<console address>/`.
3. Back-channel logout URL: `<an address Keycloak can reach Central at>/v1/operator/session/backchannel-logout`, with "Backchannel logout session required" on. Without it a sign-out made in Keycloak reaches Central only at the next re-check (below).
4. On that client, create the client role `owner` and give it to each person who may use Hearth.
5. For each script that should stop using the admin token: a second client with client authentication and service accounts on, and the `owner` role of Central's client given to its service account.

**Set Central's environment** (the deployment does this, as it does for Immich; nothing is typed into the console):

| Variable | Value |
|---|---|
| `PHOTO_WALL_OIDC_ISSUER` | `https://<keycloak host>/realms/<realm>`. Setting it turns this mode on |
| `PHOTO_WALL_OIDC_CLIENT_ID` | Central's client, `photo-wall` above |
| `PHOTO_WALL_OIDC_CLIENT_SECRET` | that client's secret |
| `PHOTO_WALL_OIDC_ROLE` | the role that lets someone in; default `owner` |
| `PHOTO_WALL_OIDC_ROLES_CLAIM` | where the access token lists roles; default `resource_access.<client id>.roles`, Keycloak's client roles |
| `PHOTO_WALL_OIDC_NAME` | what the sign-in button calls the provider; default the issuer's host |

An issuer without a client id or secret stops Central at start with one line naming what is missing. A Keycloak that is down when Central starts does not stop Central.

**Signing in.** Opening the console signed out goes straight to Keycloak's login page and comes back signed in, to the page you asked for. A page with **Sign in with <name>** shows only when there is something to read first (the table below), or over an open console whose session ended, so its unsaved work is kept. Central sets the same `HttpOnly`, `SameSite=Strict` cookie as in token mode, scoped to `/v1/operator/`; its value is random and names a row in Central's database. Keycloak's tokens never reach the browser.

| The sign-in page says | Means | Do |
|---|---|---|
| "Your account is not allowed to use Hearth. Ask for the owner role in <name>." | Keycloak signed you in, but your access token does not carry the role | Give the person the `owner` role on Central's client |
| "Can't reach <name>. Hearth keeps playing. Try again." | Central could not reach Keycloak | Check Keycloak and the network between it and Central; the wall is not affected |
| "Your browser did not keep the sign-in; allow cookies for this site." | Keycloak and Central signed you in, but the browser dropped Central's cookie | Allow cookies for the console's address |
| "Sign-in failed. Try again." | Anything else: a sign-in left open more than ten minutes, one started in two tabs at once, a redirect address Keycloak does not have, a token Central refused | Try again; Central's log has one line saying which |

**How long a sign-in lasts is Keycloak's decision.** Central re-checks each signed-in browser with Keycloak whenever its access token runs out (five minutes by Keycloak's default; the realm's "Access Token Lifespan"). A person disabled, a role removed or a session ended in Keycloak therefore signs that browser out within that time, and at once when Keycloak sends a back-channel logout. If Keycloak does not answer, the browser stays signed in on its last check and Central asks again a minute later. Whatever Keycloak says, a sign-in ends 30 days after it began. To stay signed in for weeks, raise the realm's SSO session idle and maximum times.

**When the sign-in ends while the console is open**, the sign-in dialog opens over the console, which keeps your unsaved work. **Sign in with <name>** opens Keycloak in a new tab; when it finishes, the first tab carries on by itself and the new tab can be closed.

**Log out** ends the sign-in in Central and then in Keycloak, and ends on Keycloak's login page. If Central cannot learn Keycloak's log-out address, only Central's sign-in ends: the page says **Sign in with <name>**, and pressing it, or reloading, signs in again without a password while Keycloak's own session lasts. It discards unsaved drafts in that tab, as in token mode.

**Scripts.** A script asks Keycloak for a token with its own client (the client-credentials grant) and sends it as `Authorization: Bearer`. Central lets it in by the same rule as a person: a valid access token from the issuer that carries the role. The token must be the script's own client's: one issued to Central's client (a person's, from a sign-in) is refused as a Bearer header. Its writes are recorded as `client:<id>`, a person's as `person:<id>` ([who changed a record](decisions/0035-operator-sign-in-through-an-identity-provider.md#who-changed-a-record)).

**The admin token as break-glass.** With a provider set, `PHOTO_WALL_ADMIN_TOKEN` is optional. While it is set, it still works as a Bearer header (the `curl` examples here, the calibration reader, the demo), also when Keycloak is down; it never signs a browser in. Unset it once every script has its own client.

### An address that asks nobody

`PHOTO_WALL_OPEN_ADDRESSES` lists http addresses whose console opens with no sign-in, in either mode ([0068](decisions/0068-an-address-that-asks-nobody.md)). Write each as the browser shows it, port included, separated by commas: `http://10.20.30.40:8000`. Unset, every address asks.

- **Anyone who can reach such an address can change everything**, and the history says only `console`. Open one only on a network you trust.
- Every other address keeps asking. Central does not start when an open address has the host of `PHOTO_WALL_CONSOLE_URL`, or is not an http address.
- A proxy in front of another name must pass the request's `Host` on unchanged. One that rewrites it to an open address opens that name too.
- A script there needs the two headers the console sends on a write: `X-Photo-Wall-Console: 1` and `Origin: <the open address>`. A read needs nothing.

### Who is signed in, and the costs

**Settings › People and access** (`#/people-and-access`) shows who is signed in, the provider the deployment set and whether Central reaches it. Nothing there is edited: accounts are Keycloak's.

**Costs you should know.**
- **Central keeps Keycloak's refresh token and ID token for each signed-in browser** in its database, in clear, as it keeps the Immich key ([0020](decisions/0020-immich-key-in-central-database.md)). No route answers them and no log line carries them. A database backup holds them.
- **One Central API process.** One refresh per browser at a time is guarded inside the process. Several API processes could refresh the same sign-in at once; Central runs one today.
- **A role change is not instant** unless Keycloak sends a logout: it takes effect at the next re-check.

**Costs you should know.**
- **No rate limit on sign-in**, as for the bearer header. A token generated by `scripts/configure.py` is 256 bits.
- **No HSTS.** Central does not pin the host to https, so a first visit over http can be downgraded. Prefer https; over http the cookie also crosses the LAN in clear text.
- **A forced sign-out is possible.** Another site under the same domain, or another port on the same host, can plant a cookie of the same name. Without the token it can only make you sign in again; it cannot sign in as you.

## Operator console: sections, links and drafts

The console is one page: a header (the house word as a link to [Home](#operator-console-home-a-frames-status-and-what-is-wrong), Central's health and **Log out**) and a sidebar of sections in three fixed groups: **Everyday** (Home, Now, Schedule, Scenes, Sources, Never show list); **Set up** (Wall, Hardware, Releases); **Settings**. On a phone the header is one row: Central's health shows there only while something is wrong with it, and **Log out** is at the end of the menu that **More** opens. The console opens on Home ([0036](decisions/0036-home-frame-status-and-wall-actions.md)). Nothing in the sidebar reorders or counts on state, and there is no Set up section: each home lists its own unfinished items ([console DDD §48](operator-console-ddd.md#48-the-proposed-shape)). Below 768 px wide (a phone) the sidebar is a drawer and four tabs sit at the bottom of the screen: **Home · Show now · Schedule · More**; **More** opens the drawer, and the header has no Menu button. Each section, and each step of a flow, has its own address after `#`, so you can bookmark it, type it or send it to someone signed in to the same Central. The design is owned by [passes C and D](operator-console-ux-pass2-flow.md#6-navigation-routes-and-modules).

| Section | Addresses | For |
|---|---|---|
| **Wall** | `#/wall`; Edit layout: `#/wall/layout`; a Frame's page: `#/wall/frames/<id>/<tab>`, tab `overview` (the default; `#/wall/frames/<id>` opens it), `position`, `picture` or `hardware` | The read-only plan (on a phone, a list of the wall's Frames), the Unplaced tray, the To finish list and the first-run guidance; one click on a Frame opens [its page](#operator-console-calibration-and-conflict-states); [Edit layout](#operator-console-placing-moving-and-deleting-frames-and-the-unplaced-tray) holds every layout write. |
| **Now** | `#/now`; Show now: `#/now/show/scene`, `#/now/show/review` | Central's live Runs, [Show now](#now-show-a-scene-now), Run cards, and why a frame shows what it does. |
| **Scenes** | `#/scenes`; `#/scenes/new/<step>` (optionally `?target=<frame-id>` when started from a Frame); `#/scenes/<id>/edit/<step>` | [Making and editing Scenes](#scenes-make-a-scene-step-by-step). Steps: `kind`, `photos`, `frames`, `media` (hand-picked only), `playback`, `review`. |
| **Schedule** | `#/schedule`; `#/schedule/new/<step>` | [Schedules](#schedule-a-repeating-schedule-step-by-step). Steps: `scene`, `when`, `review`. |
| **Sources** | `#/sources`; a new Source and an edit open the Photo source editor | [Sources](#sources-add-and-manage-a-source): one editor with Include, Exclude and the pool as it fills. |
| **Hardware** | `#/hardware`; one Node: `#/hardware/<device-id>` | The [Hardware list and a Node's page](#the-hardware-list-and-a-nodes-page). A Node has this one page; its former second page's address and the old `#/equipment` open Home, as any unknown address does. |
| **Releases** | `#/releases`; Update the wall: `#/releases/update/<tag>…` | [Releases and Update the wall](#releases-and-update-the-wall). |
| **Photo library** (group Settings) | `#/photo-library` | [Connecting Immich](#connecting-immich): connections, keys, counts, health. |
| **Home** | `#/home` | [Home](#operator-console-home-a-frames-status-and-what-is-wrong): the house word, the house's own troubles, the Frames that need a look with Find the cause, holds, each Wall's Frames with their status, All off and All on. The old `#/attention` address opens it, as any unknown address does. |

**Show and Wall are organization, not permission.** Everyone who may sign in holds the one role, owner ([signing in](#operator-console-signing-in-and-log-out)), and in token mode there is one shared admin token and no roles (design D-c/Q5 in the [console design](operator-console-ux-design.md)); the sections change what you are looking at, never what you may do. Display controls ([a Frame's Position and Picture tabs](#operator-console-calibration-and-conflict-states)) are reachable only from the Wall. The four Show sections show frame health as status only (R4). This is checked by a test that walks what the Show pages import, and a browser test that visits each of their sample addresses (`tests/test_console_routes_r4.py`, `tests/browser/test_console_shell_browser.py`).

**Where an address leads.**
- An address the console does not know goes to Home (`#/home`), always; with no Frames Home says the first step ("Add your first Frame on the Wall").
- Pages read "Loading…" until the first snapshot. An address naming a frame or Scene that no longer exists then says so ("Frame lobby-left: This no longer exists.", "Scene evening: This Scene no longer exists.").
- An address naming a step that does not exist, or does not apply (`media` for a live Scene), opens the step the draft last showed, or its first step. An address may skip ahead; the steps it skipped are not ticked in the stepper.
- On the Wall, one click on a Frame opens its page as a new history entry (Back returns to the plan); choosing a tab updates the address in place, and going back to the plan from a Frame shows its Surface. A Frame opens on **Overview**, except one still being set up, opened from Home: it opens the tab its step is done on (Hardware for a Frame that needs a Node or whose display changed; Position for a Frame whose Position is not checked). The Wall link in the sidebar opens the Wall as last shown from another section, the plan from a Frame page, and never Edit layout.

**Drafts.** Each flow (a Scene, a Program, a Source, Show now) holds one unsaved draft. It survives moving between steps, going to another section (the Wall included), a refresh, and a session that ends (above). A section holding one is marked "Draft" in the sidebar and offers **Resume draft (Draft)** and **Discard draft** in place of its New button. Only saving (or Show now's last button with a known outcome), Discard, Log out or reloading the page ends a draft. **A reload loses every draft**: drafts live only in this tab's memory (flow design Question 5, built on its default). A Photo source's unsaved draft is also kept in Central, so its check can run before Save; a reload loses this tab's hold on it, and Central removes it after a day.

**Back and Forward.** A flow is one history entry: its steps replace each other, so browser **Back leaves the flow and keeps the draft**; it does not go to the previous step. Use the flow's own **Back** button, or an earlier step in the stepper, for that. After a save, Back never re-enters the finished flow; a save that lands after you went elsewhere leaves you where you are.

**Opening another draft.** **Edit** on another Scene's card while your draft has changes asks you to discard it first. An address typed, or reached with Back, that names another Scene never replaces your draft: the page reads, for example, "Unsaved draft for a new Scene: Resume or Discard" and says what discarding opens.

**Keyboard.** The first Tab reaches **Skip to content**, which moves focus to the page. Enter on a step presses Continue. In the drawer, Esc closes it and returns to **More**; choosing a section closes it and focuses that page's heading.

## Operator console: refresh, the snapshot-age clock, and the guidance banner

The console has **one push channel**, Home's changes stream ([the live map](#the-live-map-what-each-frame-presents)), which only says when to read Home again; every other region reads from **one timestamped snapshot**: a single atomic read of `/v1/operator/inventory`, `/v1/operator/runtime` and `/v1/operator/media` (the design calls this **Plane A**; see [§9](operator-console-ux-design.md#9-storage-lifecycle--refresh) and [§4a](operator-console-ux-design.md#4a-the-two-plane-state-model) of the console design). The wall plan, the Players list, the Frame page, and each Frame's `planned` fact all render from that same snapshot (a Node's page adds its own node read, with its own read time), so a Frame's binding row and its `planned` fact always share one age. Between refreshes the console can be stale, and it never hides this.

**No Refresh button.** The console keeps itself up to date, so it says nothing while it does. When a read fails, a line under the header says **"Not updating. This page is from N s ago."** with **Try again**, and the last snapshot stays on screen; the line goes with the next read that answers. The age is the honest time since the last successful snapshot. Because a stale read can never silently drive a wrong write, mutations still carry their concurrency tokens (`expected_generation`, `expected_revision`, an idempotent `activation_id`), so an action taken against a stale snapshot is refused, not applied.

**When the snapshot refreshes.** A new snapshot is fetched **every 5 seconds while the tab is visible** (the poll pauses while the tab is hidden and refreshes immediately when you return), **automatically after every mutation** (a bind, a placement, a commit, an activation), and **on Try again**. A response that is older than one already shown, or that was read while one of your writes was in flight, is discarded rather than shown, so a poll never undoes what you just did ([pass 2 §7](operator-console-ux-pass2.md#7-polling-and-the-write-fence)). Separately, the **Central pill polls `/healthz` about every 10 seconds** and reads "Central: ok", "Central: planning failing" (a scheduler step failing while Central serves), "Central: scheduler stale" (or another scheduler or database reason), or "Central: unreachable"; it reports Central's own health, not any Player and not observed presentation. **These interval numbers are tunable placeholders, not fixed guarantees** — the design states them as cadences to tune during operation ([§9](operator-console-ux-design.md#9-storage-lifecycle--refresh), assumption 4 in [§10](operator-console-ux-design.md#10-decisions-that-are-yours)), not gate decisions, so treat "5 s" and "~10 s" as approximate rather than contractual.

**A refresh never discards unsaved work.** The read snapshot is one plane; everything you are *doing* — an in-progress drag, a calibration draft you are "trying" before commit, the lease countdown, and a step flow's draft — is a **separate** plane the design calls **Plane B**. A read replaces the read snapshot **only**; it merges nothing into your draft and cannot reach into it. Concretely, **a calibration draft in progress is not lost by a refresh** (the fit, corners and angle you have set stay put); if the refresh reveals that the committed state moved underneath you — the Frame's `revision` or `generation` advanced — the console raises a "committed changed underneath you" conflict and lets you decide, rather than throwing your draft away. This two-plane separation is enforced structurally by the React state model (design rule R3), not by convention.

**First-run guidance banner.** On the Wall, while no Frame exists, a **non-blocking** banner carries first-run onboarding (design Q8: always-visible inventory plus a guidance banner, never a modal wizard that gates the console — see [§10](operator-console-ux-design.md#10-decisions-that-are-yours)). It has **no Dismiss**: it leaves by itself once the first Frame exists, and the Wall's **To finish** list takes over. Its **Add first frame** button opens [Edit layout](#operator-console-placing-moving-and-deleting-frames-and-the-unplaced-tray) (`#/wall/layout`). The banner never blocks a control. Its guidance is only as fresh as the last snapshot (there is no push), which is the stated cost of preferring a non-blocking banner over a linear wizard.

**To finish.** Once Frames exist, the Wall lists its own unfinished items above the plan, one row per item in Frame order, each with one link: "lobby-left · not on the plan" [Edit layout], "lobby-left · needs a Node" [Hardware], "lobby-right · needs calibration" [Position]. Calibration is asked only of a Frame that has a Node. The list is worked out from the snapshot each time, with no stored flag, and is absent when nothing is left; a new Frame or a rebind brings an item back by itself. These items are never attention rows. The Players page lists its own: boxes **Not driving a Frame** ([below](#the-hardware-list-and-a-nodes-page)).

**Put content on a Frame.** Open the Frame's page from the Wall. Its **Overview** tab (the default) offers **Make a Scene**, which opens a new Scene with that Frame selected on the Frames step. Review the target checkboxes: add or remove Frames explicitly, then choose a live Source or hand-picked media. Save the Scene, then **Show now** for immediate activation or **Schedule it** as a Program. These authoring links do not activate content by themselves. The tab also links to existing Scenes. A Frame owns its location and calibration; the Scene owns the content and target choice, and a Run or Program activates it. The first-run banner names this path after binding and calibrating.

If a new Scene draft is already open, following either Frame link keeps that draft. It does not add a target behind your back; the Scene explains this and offers **Choose Frames** so you can select the Frame yourself. A dirty edit of another Scene retains the flow's **Resume or Discard** choice.

## Operator console: Home, a Frame's status and what is wrong

The console opens on **Home** (`#/home`). It answers two questions: is the wall OK, and where is the cause of what is not. Central decides every status word ([0036](decisions/0036-home-frame-status-and-wall-actions.md#the-decision-table), `central/frame_status/policy.py`); the console only words Central's codes (`central/console/src/domain/frame-status.ts`). The same word shows on Home's tile, the Frame page header, the Wall, and the Frame lists of Now and the Scene flow, so a Frame never reads differently in two places.

**What Home shows, top to bottom.** The house word and its counts ("All good", "6 Frames showing, 2 resting"); a card for each trouble of the whole house; **Frames that need a look**, worst first, one row each: the Frame, its word, since when, and **[Find the cause](#find-the-cause)**; what a person put over the schedule, one banner each: a hold with **Resume schedule**, a pause ("Paused — by Matt until 22:04") with **Carry on**, a Show now ("Showing “Garden” — by Matt until 22:04") with **Back to normal**; one map per Wall, a tile per Frame, with what plays **Now** and **Next** under it; **Show now**, **All off** and **All on**. A tile opens the Frame's page. Its **More** menu holds what Central accepts of the Frame now, then **Show now here…**, **Why is this playing?** and **Open Frame** ([below](#skip-pause-never-show-and-back-to-normal)). The house word is also in the top bar of every page, as a link to Home. Home and the Frame's page never say why a Frame is dark and offer no fix: the page Find the cause opens does both (owner, 2026-12-11; [0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-the-last-part)).

**What a word is based on.** What the parts of the Node state ([0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-7-and-8-what-n3-does-not-hold)): whether Central reaches it, its Player and what that says of the Frame, its HDMI port, and the display's last power change; and Central's own plan and photo library checks. The first part at fault, in that order, is where the cause is, the same one the card on the dark screen names. It is never a camera: **Showing** means the Player reports the picture is on the screen, and a display someone switched off with the remote still reads Showing. 

| Word | What it means | What to do |
|---|---|---|
| **Showing** | The Player reports the Frame's picture is on the screen, for Central's current plan. | Nothing. |
| **Resting** | Dark on purpose. The display is off and the Node carried that out, or its HDMI port says it is off on purpose: "Night off until 07:00", "Held off until 23:00", "Off for a test". Or nothing is to play on the Frame now (no Scene targets it, or its Scene blacks it): "Nothing to show right now". | Nothing. **Resume schedule** ends a hold. |
| **Getting ready** | It will show by itself: "Restarting", "Restarting on a new version", "Starting" (no report yet, or its Player is starting up), "Waiting for its start time", "Preparing photos, 3 of 12". | Wait. A reboot, and an install's restart, each count as in progress for at most 10 minutes; after that the Frame reads what Central then knows (Can't tell, for a Node that never came back). While Central is only downloading a release for an install nothing has happened on the Node, so its Frames keep their own word. |
| **Needs a look** | It shows, or is dark on purpose, and something is wrong that can wait. | **Find the cause**. |
| **Can't tell** | Central has no current report. It never guesses. | **Find the cause**. |
| **Not showing** | It should be showing and is not. | **Find the cause**: the page it opens has the fix. |

A Frame still being set up has no word. Its chip says the step: **Needs a Node**, **Display changed** or **Check its Position**, and the tile has no More menu. It has no row among the Frames that need a look and does not count toward the house word.

**The house word** is the worst word among the Frames, or **All good** when every Frame is Showing or Resting.

<a id="find-the-cause"></a>**Find the cause** is the link beside Not showing, Can't tell and Needs a look, on Home and in the Frame's header. It opens the page of the part that states the cause, at that part, and the fix is there. Two Frames of one Node are two rows with the same link.

| What is wrong | Find the cause opens | What you find there |
|---|---|---|
| Central cannot reach the Node, or the Node says nothing of its Player | the Node's page, **Node** | Offline or Can't tell and why; check its power and network. On an [older release](#a-node-on-an-older-release-and-the-deploy-order), a link to Releases |
| The Player stopped, does not answer, is out of open files, or could not start drawing | the Node's page, **Player** | its state and **[Restart Player](#restart-player)** |
| The HDMI port or its display: no cable, the display did not turn off or shows another input, the photo has not arrived or could not be drawn, the Player has no time from Central or has not reached the port | the Node's page, **HDMI 1** or **HDMI 2** | "No picture since 21:04, by the Node's clock: …", and what to do |
| Central sent no instruction, or the Node has carried on without Central for over an hour; a planning issue that names no Scene | **Hardware** | Central's own state, above the Nodes ([what it says](#the-hardware-list-and-a-nodes-page)) |
| The Scene has no photo for the Frame, or its Photo source could not be read | the Scene's **Photos** step | what the Frame gets from each Source |
| The photo library its Scene reads needs a look | **Settings › Photo library** | the connection's problem and its fix |
| Central keeps the Frame black: it can't stand behind a room light | **House › Lights** | the light, and what to do ([Central's error](#centrals-error-on-a-frame)) |
| Nothing states a cause | no link: **cause not known** | open the Node's page by hand ("Fed by" on the Frame's page); then its journal |

The time beside a word is when the *word* began, on Central's clock. A port's own time is when the picture went, on the Node's clock; they can differ by seconds and nothing compares them.

<a id="a-cable-that-is-out"></a>**A cable that is out.** While the display should be on, the Frame reads Not showing. While it should be off, it reads Needs a look at once ("won't show at 07:00"). One exception: some screens drop the HDMI signal when they are switched off, which looks the same. For a screen the Node has seen do that since it started, a cable pulled at night shows only when the display is next due on; until then the Node's page says "Disconnected", and "This display also does this when it is switched off."

**A Node's own health leaves its Frames alone.** A hot Node, or one with its clock not set, keeps its Frames on Showing, and Home says nothing of it: the Hardware menu entry says "1 needs you" and [its page](#when-a-nodes-own-words-are-not-enough) says what to do. Central never says "the network": it cannot tell a dead Node from a pulled cable, so it says that it cannot reach the Node.

**A failure while the display is off on purpose.** A Frame under Night off or a hold whose Player has stopped reads **Needs a look**, and its row says "won't show at 07:00". It becomes **Not showing** when its display is next due on. Nothing turns the display on for it ([U1](requirements.md#failure-visibility-and-recovery)). A display that should be off and did not answer, or shows another input, is Needs a look too, never Resting.

**A trouble of the whole house.** One cause that explains many Frames is one card for "The house", with one link, and the Frames it explains have no row of their own:

| The card says | The house reads | What to do |
|---|---|---|
| "Central can't reach any Node: the part of Central that talks to the Nodes is not answering." (the hub; **See Central**) | Can't tell | [The Node bus and Central's hub](#the-node-bus-and-centrals-hub): the hub container, then the worker |
| "Central can't reach any Node: Central's background service has stopped." (the worker; **See Central**) | Can't tell | Start the worker; read its log |
| "No photo library is answering. The Frames keep playing the photos they have." (every connection needs a look; **Open Settings › Photo library**) | Needs a look | [Settings › Photo library](#connecting-immich). The wall keeps playing what it has |
| "Central is not keeping the show up to date: one of its regular jobs keeps failing." (a scheduler step; **See Central**) | Needs a look | `/healthz` names the step and its reason ([below](#the-status-step-and-its-records)) |
| "Central could not work out part of what to show next." (a planning issue that names no Frame) | Needs a look | **See Central**, or **Open the Scene's photos** when it names one; a source that could not be read says "A Photo source a Scene uses could not be read." |

A wall with no hub configured at all is not this problem; its Frames read Can't tell one by one unless their Nodes report.

**What else is there.** Beside Central's own troubles Home shows a card for each room light in doubt ([Central's error](#centrals-error-on-a-frame)), and one for a photo library connection that needs a look when no house card and no Frame's row leads to it already. It shows nothing of a Node's health and nothing a Player reports of photos it could not prepare: the Node's page has both.

**When Central does not answer.** Home shows one Can't tell card: "Central did not answer. This is the house as last read at 21:04." Each tile is drawn sunk and dashed with "Can't tell since 21:04", and the rows of the last read stay with their links. A Frame's page then reads Can't tell since that read, with no link. With no earlier read it says nothing can be said about the house. It never says "All good" on a failed read.

**How fresh it is.** Home is read with the snapshot: every 5 s while the tab is visible, and at once after an action ([refresh](#operator-console-refresh-the-snapshot-age-clock-and-the-guidance-banner)); and at once whenever its changes stream says a Frame's photo or word changed ([the live map](#the-live-map-what-each-frame-presents)). An unchanged wall costs no body: the read carries `If-None-Match` and Central answers 304. A Node's statement that changes a word wakes Central's scheduler in the commit that stored it (NOTIFY `photo_wall_node_statements`), so the word's "since" is kept at once and then stands still. A change on Central's side alone, such as a hold or an install, can trail by up to a minute: it is kept at the scheduler's next tick, or when Home is read.

**After a network loss.** A Node notices a dead link within 15 s (its bus asks every 5 s and closes at the third silence) and connects again by itself; until Central has read it again its Frames read Can't tell. Its photos play on meanwhile.

**The silence limit is 51 s** (`contracts/liveness.py` `SILENT_AFTER_SECONDS`, served to the console): a Player reads live while its session with Central is open and for 51 s after it closes, which allows one reconnection. It decides no Frame's word. Its one use there: a Player that enrolled within 51 s and of which nothing is said yet reads Getting ready.

<a id="skip-pause-never-show-and-back-to-normal"></a>**Skip, Pause, Never show and Back to normal** ([0036, slice 3](decisions/0036-home-frame-status-and-wall-actions.md#as-built-slice-3)). A Frame's menu on Home, its sheet on a phone, and its page's header (Skip and Pause as buttons, the rest under **More**) offer **Skip this photo**, **Previous photo**, **Pause for 1 hour** (the length is Settings' #86) or **Carry on**, and **Never show this photo**, each only when Central accepts it now (Home's `can` for the Frame): a photo placed by hand by its Scene has no Skip or Previous, a Frame that rests or plays nothing has none of them, and while Home's read is not current the menu holds only its links. A press reads "Sent, waiting for the Frame" until Home shows the answer: the next photo presented ("Presented · 21:04"), the pause banner, or the pause gone. With no answer within a minute it says so, with **Try again**; a refusal says why in words. **Never show** puts the photo on the **Never show list** (Show › Never show list, `#/never-show`) with **Undo** for 10 s; the list shows each photo, when and by whom it was added, and **Show again**. A paused Frame reads Showing with "Paused until 22:04"; under Night off it reads Resting and its banner says the display is off. **Back to normal** ends a Show now by natural completion: its banner goes when the Run has ended, which may take until the current photo's turn ends, and its "until" says when that is. A Show now's own end (after a length, or at Night off) ends it at that instant, cutting the photo's turn: the end the banner says is the end the wall keeps.

**Who last changed the Runtime**, and when, is on `runtime_state`: `created_by` and `changed_by` with their times, the actor `console`, `api-token`, or `scheduler` for a tick that changed it (decision 0034 dropped the per-change log).

### The live map: what each Frame presents

Each tile on Home, and the Frame page's header, shows a picture of the photo its Node says it presents on that Frame now (roadmap [3b-ii](roadmap.md#3b-ii-the-live-map); the decision, its rules and what it gives up are [0039](decisions/0039-the-live-map.md)). It is the Player's word of what it handed the display, never a camera: a display someone switched off with its remote still shows the photo.

**How a tile gets its picture.**

1. The Player puts `presenting` in its Frame report, key `frames` on its own line (bucket `state_player` on the Pi's bus), the turn after the display takes the new photo ([Player architecture](player-architecture.md#telemetry-and-fault-channels)).
2. Central's web process hears the new `frames` value on its own watch of the Node ([0042](decisions/0042-centrals-read-model-and-api-map.md#as-built-step-2)) and wakes Home when the photo presented on a Frame changed; the worker's link, draining the same line, sends NOTIFY `photo_wall_home` too (`central/infra/home_wakes.py`). The status step sends the same NOTIFY when it keeps a Frame's new word.
3. Central's web process listens on that channel (pool `photo-wall-home`) and sends the event `home`, with no data, on `GET /v1/operator/home/changes` to every open console.
4. The console reads `GET /v1/operator/home` at once (with `If-None-Match`). Each Frame carries `presenting` only while the Frame shows (its Node reached, its Player Running, its port not off on purpose), so a Frame that reads Can't tell has no photo, only a dashed shape.
5. The tile loads `GET /v1/operator/library/thumbnails/<asset id>`, Central's own copy, and swaps it in once it has loaded: the old photo stays until then, never a blank tile. The id is Hearth's own; the browser never gets an Immich address.

The 5 s read stays for everything else on the page; the stream only says when to read sooner.

**What a tile shows without a photo.** A dashed shape: the Frame reads Can't tell. A solid grey shape: the Frame presents nothing (Resting, Not showing, Getting ready; the chip and its line say why). **"Photo not available"**: Central did not serve the picture (404, or 503 after one retry). It happens for a photo that no wanted pool selects any more (the thumbnail route serves only those) or while Central cannot fetch it from the library through the media worker within 2 s. The Frame is not at fault; its word says how it is. A Frame being set up has no picture region. While Home's read is failing, the last picture stays, faded, in the sunk tile.

**The changes stream behind the deployment's ingress.** The route answers `text/event-stream` with `Cache-Control: no-store` and `X-Accel-Buffering: no`, opens with `retry: 1000` and then sends one `home` event per wake, nothing in between. A proxy must pass it unbuffered: nginx honours `X-Accel-Buffering: no`; another ingress needs its own no-buffering setting for that path, or the events arrive late in bursts. A proxy that closes an idle stream does no harm: the browser reconnects about a second later by itself and the console reads Home again on every reconnect, since events sent while it was closed are lost. A reconnect the ingress answers with an error page (502 or 503 while Central rolls out) makes the browser give up on the stream; the console then opens it again after 1 s, doubling up to 30 s while it keeps failing, and the 5 s read carries Home meanwhile. Each console tab holds one open connection while it is signed in and visible. A stop waits up to 5 s for open streams (the image's `--timeout-graceful-shutdown`), then cuts them and runs Central's shutdown; the browsers reconnect to the new pod. To watch it by hand with a token: `curl -N -H "Authorization: Bearer $TOKEN" https://<central>/v1/operator/home/changes`, then skip a photo: one `event: home` arrives when the Node states the next photo.

**When a tile does not change after a Skip.** The tile says "Sent, waiting for the Frame" until the Node states the next photo. If it says that for long: read what the Player states (`nats kv get state_player frames` through the Pi's door; Central keeps no copy in its database); a `presenting` that changed while the tile did not points at the stream (the proxy, or the web process's `photo-wall-home` pool in `pg_stat_activity`); a `presenting` that did not change points at the Player or the Planner, and the Frame's word and Find the cause lead there.

**The bench step** (roadmap 3b-ii's acceptance): on the test Node, open Home on a phone and a computer, press **Skip this photo** on a Frame that shows, and time from the press to the tile's new picture, and from the Node's statement (the `frames` value's time in the Pi's `state_player` bucket, `nats kv history state_player frames`) to the swap. The decision's record keeps the result ([0039, as built](decisions/0039-the-live-map.md#as-built)).

### Restart Player

**Restart Player** stops the Player on one Node and starts it once. It is in the **Player** section of the [Node's page](#the-hardware-list-and-a-nodes-page) and nowhere else, with or without Frames, and also while the Player is Stopped; from Home it is two presses away, through [Find the cause](#find-the-cause). It is a person's request, never Central's own: nothing restarts the Player by itself (owner, issue #125: "No auto-restarts at all"), and this adds a fourth cause of a start beside the cold start and Display's purposeful Weston restart ([Player architecture](player-architecture.md#processes-and-supervision)).

- **What it does.** Every Frame of that Node goes to the holding slate while the Player is stopped, then the new run takes the displays. It does not apply a release or change the base; a reboot does.
- **It is asked once.** Central queues one job for the Pi and the worker asks the Pi's app broker once over its link. With no link the restart reads "not delivered" and nothing retries: press again. A second press while one is queued is refused. A request that reaches the Pi while a restart is in flight does nothing. The request names the boot and the run the Player stated when you pressed, so one that arrives after the Node restarted starts nothing. A request the worker only reaches more than 3 minutes after it was made (the worker was stopped, or its queue stalled) is not carried out at all: the Pi is not asked, and the restart reads "not delivered".
- **It is never repeated.** If the app dies again after the restart it stays down, with the card on the Frame. Then use **Reboot the Node**.
- **Progress** reads **Asked → Stopped → Starting up → Running**, each with the time Central recorded it (never the Pi's clock). It ends when the new Player says it is Running, whether or not a Frame shows: it finishes with the HDMI cable out, on a Pi that feeds no Frame, and under Night off ([0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-1-and-2)). A failure (the new Player stopped or does not respond, it could not be stopped or started, or "The Node restarted before this was done.") is a card, "Not restarted", with **Retry** (a new request). No Frame view says that a restart was asked; a Frame whose Player is starting up reads Getting ready. You can open another page and come back: the steps are still there and nothing is asked again (a reload of the browser tab forgets them; the restart itself goes on, and `GET` on its address still answers).
- **Who may ask.** The route asks for the `operate` permission ([0035](decisions/0035-operator-sign-in-through-an-identity-provider.md)), the first route that does; its progress read asks for `read`.
- **"Has not come back"** is said 3 minutes after the request when nothing has ended it (`central/fleet/player_restart.py` `PLAYER_RESTART_SECONDS`). The Pi can then be asked again. No timer runs and nothing is asked again by itself; the steps go on being read, and the Player's later word still ends the request.
- **Reboot the Node**, on its page, asks first (it cannot be taken back and blacks every Frame of the Node), then reads **Asked → Accepted → Online again**, each with the time Central recorded it. It ends when the Node says it is on another boot, whatever its Player or its Frames do ([0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-3-and-4)). It fails as "The Node did not answer", "The Node could not reboot" or, for an Install, "Started on another version"; after 10 minutes it reads late and the Node's later word still ends it. It is refused at the press while Central does not hear the Node (409 `node_not_heard`).

By hand, for an agent with the hub: the route is `POST /v1/operator/node/devices/<device-id>/player-restarts` with `{"request_id": "<a new uuid>"}`, and `GET` on the same address answers the Pi's newest restart (its state, its failure code and the four steps). It is refused 409 `node_player_not_heard` while Central hears nothing of the Player. On the Pi's bus the method is `apps.method.restart`; what the Player states is key `player` in bucket `state_apps`, each change also a record on `apps.record.player`, and the broker's journal says "broker: a person asked for the app to restart". Each press needs a new request id.

**The Player's states.** The Node states them, Central only repeats them, and the Node's page and Home Assistant show the same five words:

| The page says | It means | Do |
|---|---|---|
| Starting up | a Player was started and has not answered yet | wait |
| Running | it answers | nothing; notes beside it ("Running low on open files", "Out of open files", "Drawing without the graphics processor", "Could not start drawing") say what is wrong with it |
| Not responding | it runs and does not answer | Restart Player |
| Stopped | it ended, and nothing starts it by itself | Restart Player |
| Can't tell | Central does not reach the Node, or nothing on the Node speaks for the Player now; the page says which, or "See Node." | see the Node's own section |

The Node itself reads Online, Offline (Central's hub is up and does not hold its link) or Can't tell (Central's worker or hub is down, or has not read the Node since it started). Nothing the Node said before is shown while it is not Online. **After a deploy, a Node on an older release reads Can't tell for its health, its start and its Player, and can be neither rebooted nor restarted from here, until it runs this release** ([what to do](#a-node-on-an-older-release-and-the-deploy-order)).

**Not proven without a Node.** Restart Player has run only against fakes and a real nats-server pair, never on a Pi (bench step NOT RUN). Not seen: that stopping and starting the Player's unit under PID1 works and the old unit is collected; that the broker reaches the bus from inside its sandbox and stays inside its memory and task limits with the bus client loaded; that the bus's memory fence holds with the broker's line; that Display hands the Output to the new run and the old planes are released; that the screen shows no card during a normal restart and withdraws `app_absent` at the new start; the real time from request to Running, and whether 3 minutes is right; Treat the first restart on the test Pi as that bench step, and keep its journal.

### A Node on an older release, and the deploy order

A Node says what is wrong with it, how far its start got and which boot it is on since [0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-3-and-4). One on a release from before that says none of it, so, under a Central of this release:

- its health, start and version read Can't tell, and the Node section says why;
- **Reboot the Node** is refused at once: there is no boot to name (409 `node_not_heard`);
- **Install** keeps the version, says "The Node did not answer. It takes this version at its next power cycle", and ends. Switch the Node off and on;
- **going back to such a release** from this one works, but the Node never says it started again. For those 10 minutes Home reads Getting ready, "Restarting on a new version", for its Frames, though its photos may play again long before; then the install ends and keeps the version, and the Node section says it can't tell whether the Node restarted. Releases' **Running** line tells which version it is on;
- its pictures and Positions are not affected, and its photos keep playing;
- **its HDMI ports and its Displays** read Can't tell on its page, and it is not counted in "needs you";
- **its Frames** read Can't tell while their photos keep playing, because nothing says its Player runs. **Find the cause** opens the Node's page, which says it is on an older version and links to Releases. The card on a dark screen still names the cause;
- **Home Assistant**'s Showing is unknown for its Frames;
- **Update the wall** cannot tell its version and Central refuses its reboot, so its row says it cannot be rebooted and the update pauses there. Switch that Node off and on: the page then sees it state the new version and goes on when you resume;
- **a calibration photo of it** is refused: its code names its Player, and the reader reads codes that name the Node. Install first, then take the photo.

**The deploy order: every Node, then Central, then Galleria.** From the Central that runs today, Install the new release on every Node and let each boot it; then deploy the new Central; then update Galleria in HACS. The first two steps worked twice on the test Node on 2026-12-11 (builds `f230db6d` and `5fca4f08`), against a Central run on the owner's network. Two limits of that try: the Node did not netboot the branch's own base image, and no production data was used. What [steps 5 to 8](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-7-and-8-what-n3-does-not-hold) and [the last part](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-the-last-part) added since has not been on a Node (NOT RUN).

- **First, take a `pg_dump` of Central's database.** Migrations 134 to 139 re-key and drop in place, and the Central before them cannot run on the result: it starts, then Home and the Hardware list fail (`column "retired_at" does not exist`). Once the new Central has started, only restoring the dump goes back; reverting the deploy alone does not.
- **Keep the time between the two short.** Under the old Central such an install reads "restarting" until the new Central's migration 135 ends it. The old Central reads a new Node's report of the Frames it draws, but while any of that Node's Frames is dark for a reason the Player states, the report carries that reason, which the old Central refuses whole: until the new Central runs, such a Node's Frames read as if they had not reported.
- **Until the new Central is deployed, a new Node restarts only by switching it off and on:** it refuses the old Central's reboot ask, so the old Central can neither reboot it nor give it another Install.
- **If the order fails,** each Node takes the version when it is switched off and on by hand.
- A reboot the old Central asked is not shown under the new one (it did not record which boot it was to end). **One request can be lost by the deploy:** a reboot queued by the old Central and not yet asked. Ask again.
- **Until Galleria is updated,** each new Node's version and Install are unavailable in Home Assistant (the old Galleria reads the version from a key a new Node no longer writes; use Releases in the console), its Frames' sensors are unavailable, and Home Assistant shows the repair "A Player this Galleria cannot read". Only the light meter keeps working.

### A failed preparation

A Node whose start failed says so itself: **Could not start fully**, with the step (handing over, storage, or preparing the Player), the reason (in words, or a fault token such as `os:ENOSPC`), and, when the store was too small, the bytes needed and the room there was. Its Player then reads **Stopped**, because its software could not be prepared, and **Restart Player** does nothing for it: the Node refuses it. Fix what the reason names (a smaller release, or a Node with more memory), then reboot the Node. When the very first step fails, nothing can speak for the Player and it reads Can't tell. For the journal, `journalctl -b -u photo-wall-node-prepare.service` over [SSH](#reaching-a-node-over-ssh).

### The status step and its records

- **The step.** Central's scheduler runs a step named `status` on every tick (a Node's statement that can change a word makes one at once), after `runtime`, `planning` and `settle` and before `measurement`. It composes every Frame's status and records the ones whose word, setup step, matched rule or problem changed. A tick that changes nothing writes nothing. It runs whatever the steps before it did.
- **Its facet.** `/healthz` lists it with the others: `scheduler.steps.status` is `{"status": "ok" | "failing", "since", "reason"}`. While it fails `/healthz` answers 200 "degraded", Home still serves every word (they are worked out on each read), and what stops is the record: "since" and the events do not follow until it runs again.
- **The table.** `frame_status` (migration 132) holds one row per Frame: `word` or `setup`, `because` (the rule that matched), `problem`, and `since`, when that began on Central's clock. Only `since` is kept; the word is worked out on read. `SELECT frame_id, word, setup, because, problem, to_timestamp(since) FROM frame_status;`
- **The event.** Each change is one row of Central's event log, kind `frame-status`, body `{"frame_id", "word", "setup", "row", "problem", "since"}`, kept a week: `SELECT recorded_at, body FROM events WHERE kind = 'frame-status' AND body->>'frame_id' = '<frame-id>' ORDER BY recorded_at DESC;`. `problem` is Central's own code for the cause, which no page shows; this log is where a person reads it.
- **The read.** `GET /v1/operator/home` is Home's one document. Its `change` number is also its `ETag`; a store failure answers 500, never "all good".

### A dark Frame: read the card, then reboot

A Frame whose Player stopped, froze, ran out of open files, has nothing to show, or is black when a photo is due keeps the **debug overlay** on the Frame (on the whole Display when the Frame's region cannot be met): a dimmed tint with a two-line card, or the black holding slate with its reason. Nothing restarts the Player on its own (owner, 2026-10-20: "No auto-restarts at all"; [Player architecture](player-architecture.md#processes-and-supervision)), so it stays that way until you act.

1. **Read the card.** Line 1 is what happened and since when, on the Pi's clock ("Photos paused — the player stopped · since 08:10"); line 2 names the code and the Output (`app_absent · Output HDMI-A-1`). The Node's page says the same cause at the layer it belongs to; the Frame's **Find the cause** opens it there. The codes:

   | Card | Code | What it means |
   |---|---|---|
   | Photos paused — the player stopped | `app_absent` | The Player program exited (crash, kill) while its display server ran. |
   | Photos paused — the player stopped responding | `app_unresponsive` | The Player stopped answering its progress probe for 5 s (frozen or hung). |
   | Photos paused — the player ran out of open files | `app_descriptor_limit` | The Player is at its open-file limit and can open no photo (a leak, 2026-10-20). |
   | No Frame is placed on this screen | `no_frame_placed` | For 2 minutes the screen is on but no Frame is bound to its HDMI port, so nothing is meant to show there. Connect a Frame to this HDMI port in the console (the Frame's page, Hardware tab, or the Wall's To finish "needs a Node" link); a reboot does not help. |
   | Photos paused — the screen software has not heard from the player | `screen_not_told` | For 2 minutes a Frame is placed here but the Pi's screen software has not been told which Player to show (the app broker could not reach it). The port's line on the Node's page says "the Player has not reached this port". Keep the journal and reboot. |
   | Nothing to show on this Frame | `nothing_to_show` | For 2 minutes the Output is on but no picture of the Player's holds it, and none of the causes above or below is known. The Frame reads Not showing, "cause not known": read the Node's page, then the journal. |
   | Photos paused — no plan from Central | `frame_no_plan` | For 2 minutes the Player is alive and drawing only its dark fallback, and it holds no plan: Central has sent none, or the Player has not taken it. Check that Central is reachable and planning. |
   | Photos paused — no time from Central | `frame_no_time` | For 2 minutes a photo is due but the Player has no reading of Central's time it trusts (none yet, or none for over 16 minutes). Check that the Player can reach Central; the Pi's own clock does not matter here. |
   | Photos paused — the photo has not arrived | `frame_no_photo` | For 2 minutes a photo is due but is not ready on the Pi: its download failed or is not finished, or it is still being made ready to draw. The Frame reads Not showing, and its Find the cause opens the port, which says the same. Check Central's media and the Pi's network. |
   | Photos paused — the photo could not be drawn | `frame_cannot_draw` | A real failure, for 2 minutes: the photo could not be decoded or there was no room for it, or it was ready and allowed to start for more than 5 s and was still not drawn. A photo still being made ready never reads so. Keep the journal and reboot. |
   | Photos paused — waiting for Central to start it | `frame_not_started` | For 2 minutes a photo is prepared but Central has not started it on this Frame. Keep the journal; the Frame starts as soon as Central grants it. |
   | Photos paused — no photo for this Frame | `frame_no_content` | For 2 minutes the Scene wanted a photo here and Central could place none (no photo of the Scene fits this Frame, or its Sources are empty). Read the Scene's planning outcome on the console. |
   | Photos paused — the player could not start drawing | `frame_no_renderer` | For 2 minutes the Player runs but could not set up its drawing at start (no display server, no graphics device, or its drawing programs failed), so it can show nothing. Keep the journal and reboot. |

   The seven `frame_*` cards are the Player's own statement that its Frame is black while something should be showing ([0031](decisions/0031-show-clock-and-late-join.md)). They never show for Night off or a hold, a Scene that is black on purpose, a kept photo, a room-light black, a test pattern or calibration target, or a black layer: those are deliberate and show no card. Only `frame_no_content` is about the Scene; the others clear by themselves when the cause does, and rebooting is for a card that stays (`frame_no_renderer` stays until a reboot: the Player sets up its drawing only at start). When several are true the card names the first in this order: the Player's own state, what the HDMI port says, then the Player's reason for the Frame.

   A black slate without a card says why in words: "Player stopped or not responding - recover with Hardware > Restart Player" (the Player's grant was lost) or "Waiting for a picture" (it is alive but shows nothing; the card follows after 2 minutes). An amber tint over the whole Display means the overlay's own drawing program is down.
2. **Keep the evidence first, if you want the cause.** The Pi's journal is in RAM and a reboot loses it. Over SSH ([Reaching a Node over SSH](#reaching-a-node-over-ssh)): `sudo journalctl -b --no-pager -u photo-wall-node-player.service -u photo-wall-app-broker.service`, and the card's own status as the [display-control skill](../.claude/skills/display-control/SKILL.md#the-debug-overlay-on-a-pi) reads it.
3. **Restart Player, or Reboot the Node.** Press **Find the cause** on the Frame. For the three run causes (`app_absent`, `app_unresponsive`, `app_descriptor_limit`) it opens the Node's Player section with [Restart Player](#restart-player), the lighter one: on the test Pi (2026-12-11) it brought back a Player that had stopped responding; if the Player dies again it stays down. Otherwise, or when that does not help: press **Reboot the Node** on [the same page](#the-hardware-list-and-a-nodes-page). The Node netboots clean, the Player starts once, and the card goes when its new run holds the Frame.

If the same card comes back after a reboot, the cause is in the release or the Pi, not a passing fault: report it with the journal you kept.

**A light card labelled "Central" is not the Pi's.** It is Central's card: the Frame is black because Central can't stand behind a room light it uses, and the Pi draws what Central sent with Central's words over it. Do not reboot; [read Central's error](#centrals-error-on-a-frame).

### The Pi's clock and its time client

The base runs **systemd-timesyncd** ([0031](decisions/0031-show-clock-and-late-join.md)), so the Pi's wall clock becomes right by itself, about 30 s after a time server can be reached, with no reboot. It asks the DHCP option-42 servers first (the router's, when it offers one), then `debian.pool.ntp.org`, the same sources stage 1 tries once at boot. Nothing restarts it: its restart and watchdog are off, so a crashed time client stays down until a reboot, and only the wall clock suffers.

The show does not read this clock. The Player follows Central's time on its own monotonic clock (show time, for Frames on different Pis to change together), so a Pi with a wrong clock still shows photos, and neither clock ever stops a photo ([0032](decisions/0032-the-player-continues-centrals-plan.md)). What does read the wall clock is the display power timetable (until the clock is right it holds at Central's last word) and the card's "since" time (wrong until then). Read it over SSH ([Reaching a Node over SSH](#reaching-a-node-over-ssh)) with `timedatectl` (`System clock synchronized: yes`) and `timedatectl timesync-status`.

**Reading the kernel's verdict: the `wall_clock` host fact.** Host Management reports the kernel's own judgement of the wall clock with its host facts on its host line (`wall_clock`: `synchronised` while the time client disciplines it, `unsynchronised` otherwise, absent when it could not be read), when it changes. Nothing acts on it; it says whether the power timetable and the card's times can be trusted. Read it on the Pi's own bus (`nats kv get state_host facts` through the Pi's door), on the Pi's Hardware page, or on the Pi with `timedatectl` as above; Central keeps no copy in its database ([0042](decisions/0042-centrals-read-model-and-api-map.md)). `unsynchronised` for more than a minute after boot means no time server answers: check that the router hands out one over DHCP (option 42).

**After an outage with the internet down,** a Pi that booted with no time source keeps its clock at the build's floor until it can reach a time server: photos keep playing, but Night off follows Central's last word and the card's "since" is wrong. Offering the router's time server over DHCP (option 42) closes this. The first power cut with the internet down on a real Pi is a bench check that has not been run ([the render bench and Pi testing](#the-render-bench-and-pi-testing-before-merge)).

**After deploying Central, reboot the Pis.** An old Player refuses a plan that names a Frame with no photo, and, since [0032](decisions/0032-the-player-continues-centrals-plan.md), every state answer (each carries Central's time, `server_time`), so until it runs the new release it hears no plan, reboot command or release switch and keeps showing what it holds. A reboot is the only way a Pi changes release: reboot each Pi by power or over SSH. Nothing reboots one on its own.

### A Frame playing its continuation (Central slow or down)

Owner, 2026-11-15: a Frame cut off from Central cycles "its own next photos" from Central's plan, "as many as it has downloaded, at the Scene's pace, never a photo another Frame is using" ([0032](decisions/0032-the-player-continues-centrals-plan.md)). Past the layers its plan holds (about 5 minutes ahead), each Frame plays the continuation Central sent with that plan: the Run's photos on that Frame, cycling at the Scene's pace and Transition, until the next change Central knew of. It first shows again up to 12 photos it showed before in that Scene, the longest unseen first, when the wall has photos to spare and the Pi still has their copies ([0056](decisions/0056-spare-photos.md)). No card shows: a Frame still showing photos is not an error. The Frame goes black, with the card, only when it holds none of its listed photos.

- **See it.** The Pi's Player line states it: the `frames` key's `continuing_since` for that Frame is the show time it began (read by Central, and by Galleria through the Pi's read-only door; worded "playing Central's continuation since 14:02"). Null means the Frame plays its plan's own layers.
- **What it costs.** A list is the plan's photos of that Run on that Frame, about its 5-minute reach (about 100 photos at 3 s a photo, 30 at 10 s), and its spares, so during a long outage the same photos repeat every few minutes at a fast pace (`CoordinationLimits.horizon_seconds` sets the reach). A Run's first turn still waits for Central's start, so a Program that begins while Central is silent is not followed: the Frame keeps its continuation until Central answers. Schedule changes made while a Pi is cut off reach it when it hears Central again.
- **Rejoining.** Nothing to do: when Central answers, the Frame keeps what it draws until the new plan's photo on it is ready, then fades to it. No black frame in between.
- **Downloads go on.** A failed request no longer ends the Player's session: it is a fault (`central_error`, `connect_refused`, …) and the next turn tries again, and the held plan's photos keep downloading whenever Central answers media.

### Central's error on a Frame

Owner, 2026-10-27: "the error in this case is Centrals, not the Player"; it shows "when the issue induces blackness on the frame" ([0028](decisions/0028-room-light.md#centrals-doubt-travels-2026-10-27)). When Central can't stand behind a room light's brightness and a Frame lit by it is drawn black, the Frame shows **Central's card** in its area: a light card labelled "Central", with no tint ([Player architecture](player-architecture.md#centrals-card)). Any Pi card or slate wins over it; Central's card comes back when that ends.

1. **Read the card.** Line 1 says what is wrong and since when, on Central's clock in the house's zone; line 2 the last word the Frame is drawn with:

   | Line 1 | Central's doubt | What to do |
   |---|---|---|
   | Hearth can't read Family Room Lights · since 29 Oct 18:05 | **Can't read**: the source spoke and Central refused it (`unreadable`), mostly Galleria and Central built for different contracts | What House › Lights says: update Galleria in HACS, update Central, or (same contract) report a bug; a Pi's meter: install the current release on that Pi |
   | Daylight (windows): its sensor can't tell · since 26 Oct 18:02 | **Can't tell**: the source said unavailable or unknown | Check that entity in Home Assistant (or the Pi's light meter) |
   | Hearth lost the link to Family Room Lights · since … | **Link closed**: Galleria's connection to Central's hub closed | Check Home Assistant and its Galleria integration; it clears when Galleria reconnects |

   Line 2 reads "Its last word: off (26 Oct 15:35) · see Home in Hearth": the light keeps that value (an off light adds no light, so the Frame is black) until its source states a value Central reads.
2. **Home** (`#/home`) has one card for each room light reference in doubt, Node or no Node: its reason, since when, the one line of what to do, and the Frames that use it, linked to House › Lights. A read that failed says "Central did not answer".
3. **The Frame** reads Not showing, and its **Find the cause** opens House › Lights.
4. **House › Lights** has the same cards at its top (both read `GET /v1/operator/central-errors`), and shows each light's kept word with its doubt: "Can't read since 18:42 (keeping Off)", "Link closed since …", "Can't tell since …".

The doubt clears the moment the source states a value Central reads; the Pi's next document drops the words and the card goes with no restart. A Frame that is dim but not black gets no card: its doubts show on Home and House › Lights only. What still draws black with no card (a Galleria that stays connected but goes silent among them) is listed in [0028](decisions/0028-room-light.md#centrals-doubt-travels-2026-10-27).

## Operator console: placing, moving, and deleting Frames (and the Unplaced tray)

In the console (served at `/` since the cutover, aliased at `/console`) the wall plan is on the **Wall** section (`#/wall`). **Rename wall** changes the wall's name; with more than one wall, **Wall** chooses which is shown. The daily Wall moves nothing: one click on a tile (or an Unplaced tray entry) opens the Frame's page. Every write in this section happens in **Edit layout** (`#/wall/layout`), opened by the **Edit layout** button (or **Add first frame**, or a To finish "not on the plan" link). Its header reads "Editing layout" with **Done**, which returns to the daily face. Each Surface is a flat millimetre plan. A Frame is drawn with its top-left at `x_mm/y_mm` and at its physical size, worked out from its Position box and its Display's own size (`FrameInventory.size_mm`, [0030](decisions/0030-frame-box.md)); a Frame whose size is not known (unbound, or its Display states none) is a dashed 500 x 300 mm outline marked "size not known yet". Dragging or entering a position uses the operator routes documented above ([reposition and remove Frames](#operator-api-reposition-and-remove-frames)) or the existing `POST /v1/operator/frames`. Selecting a Surface *filters* the plan to that Surface's Frames; a Surface is a bare text label, not something you act on. This mirrors the "reading & building the wall" walkthrough (J3) in the [console design](operator-console-ux-design.md).

**Place a new Frame.** In Edit layout, a new installation with no Frames starts with one wall, named `wall`. Click or drag on the plan to place the Frame's top-left, or use the keyboard to enter it in millimetres. Both paths open the same form for the Frame's **id** (or name) and **Shows videos**. The console sends one `POST /v1/operator/frames` carrying the chosen `surface_id`, `x_mm`, `y_mm` and `video`; Central refuses a body with a profile, a width or a diagonal (422, an extra field). Position `(0, 0)` is reserved for old Unplaced frames; choose another position. A new Frame starts with the whole screen as its Position box. Its size, resolution and shape are never typed: they follow from the box and the Display it is bound to ([0030](decisions/0030-frame-box.md)).

**Frame ids are readable and permanent.** You name the Frame, for example `lobby-left`; every later screen shows that id, and it cannot be changed. The form checks it as you type: letters, digits, `-`, `_` or `.`, starting with a letter or digit, at most 96 characters, and no `:`. This is the same rule a Scene uses to target a Frame, defined once in `contracts/models.py` (`TARGET_ID_PATTERN`) and enforced by Central on create, so an id Central accepts can always be targeted ([slice 2 §8](operator-console-ux-pass2-onboarding.md#8-readable-frame-ids-one-rule-in-contracts)). An id already in use reads "A frame named lobby-left already exists." Frames created before the rule keep their ids and stay readable and deletable. There is no separate display name yet. **Replacing a display with a different size or resolution:** connect the new one; the Frame id, placement and Scene targets stay intact. The Frame reads **Display changed** and is not ready until its Position is checked on the new display; its pixels and physical size follow the new display's mode and size by themselves.

**Move a Frame.** In Edit layout, drag an existing Frame to move its top-left. For an exact position, select the Frame and press **Edit placement**; the form sends the entered millimetres through `PATCH /v1/operator/frames/{frame_id}`. Placement is **last-write-wins with no lock**: a concurrent edit of the same Frame by another operator can overwrite yours, and the plan corrects itself on the next snapshot refresh. Because geometry is operator-only metadata — it never reaches a Player and is independent of the Position box (fractions of the screen) — a placement edit **carries no concurrency token and never invalidates calibration or bumps `generation`**. This is the one deliberate exception to the console's "every write carries its token" rule.

**Delete a Frame.** The confirmation dialog lists live Runs, saved root Scenes (including nested child/outro targets) targeting the Frame, and upcoming Programs using those Scenes from the current snapshot. Central checks current references again when you confirm. It preserves the existing refusal while the Frame is bound (409 `frame_bound`) or targeted by a live Run (409 `frame_in_use`). It also refuses with 409 `frame_referenced` while saved Scene roots or queued activations still target the Frame, returning sorted server-side Scene, Program, and queued-activation IDs. A stale refusal says which references Central found and directs you to press Refresh, edit/remove the saved Scene and Program references, and review queued activations before retrying. With those references cleared, the Frame can be deleted. Recreating its id starts uncalibrated.

The reference guard does not ban explicit future Scene targets for a Frame id that is currently absent. That permits recovery: an operator can retain or author future content for an id and recreate the persistent Frame later. Until the Frame exists and is bound and calibrated, Central has no Output to receive that content.

**The Unplaced tray.** Frames created by the old UI all sit at `wall`/(0,0) with no distinct position; rather than pile them at the origin as permanent clutter, the console collects such geometry-less Frames in an **Unplaced tray** beside the plan, as a list. On the daily Wall, a tray entry opens the Frame's page, so a bound Frame that is not placed is still one click away. In Edit layout you can drag a Frame from the tray onto the plan or select it and use **Edit placement** to give it a measured position. Either sends the same `PATCH` as a move, and the Frame then leaves the tray and joins the plan. You can also delete it under the same delete checks above.

A freshly placed or moved Frame **settles to its final position on the next snapshot refresh**: the plan re-fits per Surface (it scales each Surface's millimetre space to the viewport), so a Frame placed or dragged optimistically can shift slightly once the authoritative snapshot returns, while its stored millimetre position is exactly what you entered.

## Operator console: onboarding, binding, and auto-recovery

New hardware appears in the console before it does any work. Following [decision 0006](decisions/0006-central-authority-and-stateless-players.md), Central is the source of truth and a Player is a replaceable box behind a Frame. The design of this flow, and its costs, are owned by [pass 2, slice 2](operator-console-ux-pass2-onboarding.md).

### The Hardware list and a Node's page

The **Hardware** section (`#/hardware`) shows each physical box (a **Node**) and Central itself. A Node is called by the name you give it on its page (**Name this Node…**), else by the Frames it feeds ("Fireplace Node"), else, feeding none, by the last six characters of its serial ("Node 3f2a9c") ([0062](decisions/0062-a-node-has-a-name-people-use.md)). Each part says its own state, and the console only words it ([0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-5-and-6)). The menu says how many need a person: **Hardware · 1 needs you** counts Nodes and Central, not faults, and on a phone the number is on **More**.

**Central** stands first, because with Central at fault every Node reads Can't tell:

| It says | It means | Do |
|---|---|---|
| Working, Starting | nothing is wrong | nothing |
| Can't tell, "Central did not answer." | the console gets no answer | wait, or check that Central runs |
| Can't reach its database | nothing can be changed or planned; the Nodes carry on with what they have | check the database where Central runs |
| Not planning the show | its regular work has stopped | restart Central |
| Part of its work keeps failing | the sentence names the job; Details has the reason and since when. Central tries again by itself | if it goes on, restart Central, and read its logs |
| Can't reach any Node | its background service has stopped, or its [hub](#the-node-bus-and-centrals-hub) does not answer | start the worker; the hub comes back by itself |
| Not set up to reach Nodes | no hub is configured; not counted | set `PHOTO_WALL_HUB_URL` for the worker and start it again ([the hub](#the-node-bus-and-centrals-hub)) |
| Could not plan everything | part of the coming hour could not be worked out by Central itself (a Scene it refused, a plan cut short); Details names each with its reason. A Scene with no photo that fits, or an empty or unreadable Photo source, is not Central's: the Scene's Photos step and the Source's card say it, and Central stays Working | **Open the Scene** when it names one, and change it |
| No instructions sent, Behind on instructions | it names the Frames | wait; if it stays, start the worker again, and read its logs |

**The Nodes** are in three groups, worst first: **Feeds a Frame**, **Feeds no Frame**, **Retired**. A row is the Node's reach (Online, Offline, Can't tell), one chip per thing to know ("Too hot", "Player: Not responding", "HDMI 1: Disconnected"), the Frames it feeds and the version it runs. A quiet row is one chip. A spare that is offline, or a port with no Frame and no cable, is grey and not counted. On a phone each row is a card. A new Node appears by itself.

**A Node's page** (`#/hardware/<device-id>`) has one section per part, each with its state, since when, why, its one fix and its **Details**. A word stands once: a section that depends on another says "See Player." Each section fails on its own ("This section could not be shown").

- **Node**: Online, Offline or Can't tell; Healthy, how far its start got, or what is wrong, each with what to do (Too hot, Low power, Storage low, Clock not set, Could not start fully, Part of its software stopped); its kind, its version and the one it starts next; **Reboot the Node**, and the newest reboot or Install with its steps. A start that failed names the step and, when storage was short, the two numbers ([a failed preparation](#a-failed-preparation)). Details: serial, device id, this start, the software parts that stopped, the last boot offer, and every reading as a plain value, with no verdict on it.
- **Player**: its state in one of [five words](#restart-player), its notes, and **Restart Player**, with or without Frames and while it is Stopped. It is not offered while the Player is Starting up, while Central does not reach the Node, or while the Node has said nothing of its Player. Details: its software version, this run, its enrollment, when Central last heard it, the house's lights.
- **HDMI 1, HDMI 2**: Connected with the picture size, Disconnected, or Can't tell; the Frame it feeds, as a link; and, when there is no picture, one line that says since when, by the Node's clock, and why, with what to do. Can't tell sends you to the Node's section when a part of it has stopped; otherwise the Node has said nothing of the port yet. A free port links to the Wall ("Connect it from a Frame's Hardware tab").
- **Display**, inside its port: On, Off, On another input, Not responding or Can't tell, always "when last asked": a display is asked only around a power change, so one switched off by its own button stays On here until the next. Details: make, model, serial, its last answer and its last power change.
- **Light Sensor**: the light meter wired to the Node ([room lights](#room-lights-and-home-assistant)).
- **Danger zone**: a Node that feeds a Frame offers **Disconnect every Frame…**, with "Retire is offered once this Node feeds no Frame."; any other offers **Retire Node…**, also one that never ran a Player (see [Confirmation dialogs](#confirmation-dialogs)).

While a reboot, an Install or a restart is under way both buttons wait. A failed ask is a card: "Not restarted" with Retry, or "Not rebooted", and says why once. Both buttons wait also for a reboot asked on another page, by another person or by an Install. When Central stops answering, every state reads Can't tell with one line saying since when; the Frame links, the Sensor and the Danger zone stay, since they are Central's own records. A retired Node shows its name, when it was retired and its identifiers.

The page and the list read `GET /v1/operator/node/hosts`, which the console sends every 15 s while the tab is visible; the page also reads its Node's reboots every 5 s.

### When a Node's own words are not enough

The Node says how it is; Central says how much it matters; the console only words the two ([0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-7-and-8-what-n3-does-not-hold)). No page judges a temperature or a silence, and no page outside Hardware says a Node's health. Its page lists every reading under Node › Details, as plain values:

- **Memory limits are not enforced** when the line `memcg present` under Every reported value reads 0. The Pi 5's device tree turns the memory controller off; the boot command line must turn it on again with `cgroup_enable=memory` ([step 2](#player-provisioning-stage-the-netboot-bundle-and-read-its-console-0014)). Usually the staged boot tree is older than that, or something in the staging (such as iac `cmdline_extra`) removes it. Stage `boot/` from a current release and reboot.
- **Memory kills:** the `oom kill` and `memory peak` lines under Every reported value, one per slice. A kill in the app slice means the release needs more memory than this Node has for it; report it with the release and the memory size. One in the base or the preparation slice is a defect: report it.
- **Could not start fully** names its step and reason ([a failed preparation](#a-failed-preparation)). "It needs … and has …" while preparing its storage means the Node has too little memory (the smallest supported is a Pi 5 with 4 GB, [requirements](requirements.md#supported-player-hardware)); while preparing the Player, that the release is too large for it.
- **Part of its software stopped:** Details names the units. A unit that keeps failing is stopped for good after 10 starts in 10 minutes; the Node never reboots itself for it. Reboot it once. A unit that fails again on a fresh start is a defect: report it with its name and the release.
- **"Last start: after a hardware watchdog reset"** means the kernel hung and the hardware reset the Node. The Pi 5's watchdog driver cannot report it, so today the line never shows there ([erratum](../.claude/errata.md)).

A reading's time says when the Node sent it, not when the Node last spoke. It sends its numbers when one changes band, at most every 15 s, and every minute whatever they read.

### A Node's everyday photos and what comes next

Pick a Photo source on the Node's page (Hardware › the Node › Everyday photos). The Node then keeps a queue of photos for each Frame, 8 ahead, fetched from the photo library itself, and shows them whenever nothing else plays on its Frames, with or without Central ([0063](decisions/0063-a-pi-keeps-a-show-of-its-own.md), [0067](decisions/0067-a-node-plays-its-own-queue.md)). With the photo library away it goes round the last eight or so. It must have heard from Central once since it was powered on. What its page says:

- **"Not sent to the Node yet":** Central sends it when it next reaches the Node, and tries again every minute.
- **"Can't reach the photo library":** the Node asks Immich itself, at the address in Settings › Photo library or, when the deployment sets one for the Pis, at [`PHOTO_WALL_IMMICH_NODE_URL`](#the-deployments-immich). Check that address from the Node: a name that only Central's own network resolves does not work from a Node.
- **"The photo library refused its key":** the key was changed in Immich. Paste the new one in Settings › Photo library; Central sends it on.
- **"No photo of this source suits its Frames":** every photo it tried was the wrong shape for the Frame, or its crop would cut a face.
- **"Not reported":** the Node runs a release without it.

**Up next** on the Frame's page is that queue, read from the Node every five seconds while the page is open, and changed there.

- **"Central can't ask the Node now":** it has no link to it now, or it runs a release that answers no questions. It goes on by itself; its own page says how it is.
- **"Can't be shown" on a photo:** it was deleted in Immich since, or its file cannot be read. The Node passes over it at its turn.
- **"Getting another Photo source ready" that stays:** nothing in that Photo source suits the Frame yet. Back to normal takes it off.

Its program is `photo-wall-content.service`; its log says what it fetched, never the key. The photos are made from their originals, as sharp as the Frame, by `photo-wall-media.service`, which runs only while there is one to make: its log says from which copy, and how long it took. Content's log says when it did not make one, and why; the Node then shows Immich's smaller copy.

### A media service

Optional ([0069](decisions/0069-media-work-anywhere.md)). Each Node makes its own pictures; a media service makes them for it, and converts the videos of its queue that a Node cannot play as recorded ([0070](decisions/0070-videos-in-the-queue.md), [0071](decisions/0071-videos-as-recorded.md)), on any machine that reaches Immich and that the Nodes reach. It is the media worker's image with another command, `python -m media.work.service`, on port 8095. Run one behind an address, not several: each keeps its own clips. It keeps those it made of videos, which it can make again; allow it 2 GB of memory.

| Variable of the service | Holds |
|---|---|
| `PHOTO_WALL_IMMICH_URL`, `PHOTO_WALL_IMMICH_API_KEY` or `PHOTO_WALL_IMMICH_API_KEY_FILE` | The library Central uses, as [Central takes them](#the-deployments-immich) |
| `PHOTO_WALL_MEDIA_SERVICE_KEY` or `PHOTO_WALL_MEDIA_SERVICE_KEY_FILE` | A key of your own making, 16 characters or more: what a Node must send |
| `PHOTO_WALL_MEDIA_SERVICE_AT_ONCE` | How many pictures it makes together (2; about 300 MB of memory each) |
| `PHOTO_WALL_MEDIA_SERVICE_CLIPS` | The folder of its clips. On a disk that lasts, a restart makes none of them again. Left out: a temporary folder |
| `PHOTO_WALL_MEDIA_SERVICE_CLIPS_MB` | The most they take there (1024); beside them, allow 300 MB for the video it works on |

**To turn it on:**

1. Start the service (`docker compose --profile media up -d media` with the repository's Compose file), and open `http://<its address>:8095/healthz` from the home network.
2. Give Central's **media worker** `PHOTO_WALL_MEDIA_SERVICE_URL` (the address the Nodes use) and the same `PHOTO_WALL_MEDIA_SERVICE_KEY` (or `_FILE`), and restart it. It sends each Node its setup again. A Node of an older release gets one without the service, until it is updated.

To turn it off, take the address away from the media worker and restart it. With the service down the Nodes go on with their photos and the videos they hold. A setting that is wrong offers nothing and is named in the worker's log ("media service not offered to the Nodes").

### The page a Node serves itself

Each Pi on this release or a later one answers `http://<its address>/` in any browser on the home network, with no sign-in and whether or not Central runs ([0055](decisions/0055-a-page-on-each-pi.md)). A Node's page in the console links to it ("See the page this Node serves itself"). It is titled with the Node's name and names each port's Frame, as Central last told it ([0064](decisions/0064-every-place-says-the-name.md)); "This Pi" means it was not told yet, because it or Central runs an earlier release. It shows what each HDMI port presents or why it shows nothing, whether Central answers, how the Player and the Node are, and recent faults. Its three buttons are the only thing it changes.

- **All off, All on and Resume schedule** hold this Pi's Frames, with or without Central ([0061](decisions/0061-night-off-buttons-on-the-pis-page.md)). Anyone on the home network can press them. "Central has not heard of the last press yet" goes once Central is back; the hold then shows in the console, set from "the Node's own page", and the newer of the two words on a Frame stands. **No buttons:** Central or this Pi runs a release without them, or the Pi has not heard from Central since it started, or no Frame is placed on it.
- **"This Pi could not do that just now":** the display program did not answer. `systemctl status photo-wall-display-controller.service`.
- **"Forbidden" after a press:** the browser did not say the press came from this page. Open the page by its address and press again.

- **Use it when the console is away,** or when Central calls a Node Offline: if the page opens, the Pi and its network are up.
- **"Can't tell" at the top** with everything else well: one layer has not spoken, a picture is missing but not yet for two minutes, or Central has not told the Pi since its bus last started whether a Frame is placed on a port.
- **Recent faults start over** when the Pi or its bus starts again: they are kept in memory only.
- **"Misdirected Request":** open it by the Pi's address. It answers to an address or a home name (`node-28d0c1`, or one ending in `.local`, `.lan` or `.home.arpa`), never to a name under a public domain.
- **The page does not open, and the Pi runs:** over SSH, `systemctl status photo-wall-page.socket photo-wall-page.service` and `journalctl -u photo-wall-page.service`. The wall does not need it.

### Releases and Update the wall

The console owns node releases; no step needs curl or a hand-written request. The design is owned by [Part E of the console DDD](operator-console-ddd.md#24-what-part-e-covers-and-why).

**Releases** (`#/releases`), top to bottom:

Each Pi boots **its own version** (a version per Pi, [0010](decisions/0010-github-release-sourcing.md#a-version-per-pi-2026-10-16)); there is no wall-wide boot selection. The page reads `GET /v1/operator/releases`:

- **Nodes**: every enrolled Node with the version it boots next, whether Central keeps one for it (a Pi with none yet boots the **default**, the newest stable release that is downloaded, and its first boot offer records it as its version; a newer release never moves it), its previous version, an install's progress (downloading, then restarting) and the base tag its host reports running. **Install** on one Pi (`POST /v1/operator/players/<serial>/install` `{"version":"vX.Y.Z"}`; Home Assistant's Install calls the same service through Central's hub) sets that Pi's version, downloads the release, then reboots that Pi once it is ready; the reboot is a `RebootPi` job the worker asks of the Pi's host over its bus link; a Pi Central does not hear is not asked: the reboot reads "The Node did not answer" at once, the install ends, and its next boot takes the version anyway. The install ends with that reboot, by what the Node says of itself alone ([0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-3-and-4)): started again on the version, or started on another one, or it did not answer or could not reboot. In the last two the version is kept and it takes it at its next power cycle. Refusals: 404 `unknown_player`, 404 `unknown_version`, 409 `not_deployable` ("Central cannot put this release on a Node: its upload was refused.").
- **Release catalog**: the releases GitHub releases reported, via the media worker. Central turns each valid release into its deployment by itself and keeps downloaded the newest three stable releases plus every Pi's version, its previous one and the last one it ran well on; pre-releases are listed but not downloaded ahead. Each row shows one download fact: **Ready**, **Downloading · N GB left**, **Not downloaded**, **Failed: reason**, or **Rejected: reason** (a malformed manifest or a tag conflict; only that release is affected). **Check GitHub releases now** queues a catalog check; new releases appear when the worker records them.
- **Update the wall** (`PUT /v1/operator/releases/wall` `{"version":"vX.Y.Z"}`) sets every enrolled Pi's version in one transaction and reboots none; the console's rollout below reboots them in turn. Refusals: 404 `unknown_version`, 409 `not_deployable`.

A rebooted Player is offered its version at its next boot. With no version and no stable release downloaded, a boot is refused `503 node_boot_policy_unconfigured` (the boot policy names no release for it; it retries); the release downloads in the background.

There is no Stage app and no Qualified fallback: a Pi's app is its version, taken at its next boot ([0034](decisions/0034-central-schema-consolidation.md); the app operations went with the Pi's old HTTP path).

**Update the wall** (Releases › **Update the wall…**, or **Put vX on the wall…** on a catalog row) puts one release on the wall in three steps: Choose, Put on the wall, Done. It asks for one confirmation, which names the Nodes it will reboot and says that each Frame is blank while its Node reboots. It then sets every Node's version and reboots the Nodes it named, one at a time; the first waits until Central has downloaded the release.

**More than four lights on a Frame** need every Pi on a release with [0047](decisions/0047-a-simpler-look.md): an earlier one refuses its whole setup when one of its Frames has a fifth. Update the wall first, then add the light. Before putting an earlier release back on a Pi, take its Frames' lights down to four.

**A Node is back** when three things hold. Each is what the Node states, or a Frame's word from Central; the page judges nothing else:

1. it states the release's version, on another start than the one it was rebooted from;
2. its Player is running;
3. every Frame it feeds that was available before the reboot (Showing, Resting or Needs a look) is available again. A Frame that was already Not showing is not waited for.

A Node this page did not reboot (after a reload, say) is back when it states the version, its Player runs and none of its Frames is Getting ready. When another release carries the same base, or the Node's version cannot be told, the page cannot recognise the release and reboots the Node to make sure. A Node on the release already whose Player is down is rebooted too.

| A row says | It means |
|---|---|
| Waiting | not rebooted yet; you can **Skip** it |
| Rebooting | asked, and not started again yet |
| Started again, or On vX · … | it started again; what it still waits for: the version, the Player, or Frames by name |
| On vX · Player running · its Frames are back | done: the next Node goes |
| Not back after 10 minutes: … | what is still missing. The update pauses |
| It started vY, not vX | the update pauses at once |
| Back on vY: vX did not come up: … | the Node [went back by itself](#a-node-that-went-back-to-its-earlier-version). The update pauses: skip it, or install a version on it from Releases |
| On vX, and its Player has stopped (or is not responding) | the update pauses at once: nothing starts it by itself. **Restart Player** on the Node's page, or reboot it |
| Cannot reboot: … | Central does not reach it, or it says nothing of its start. The update pauses |
| Skipped; Not in this update | you skipped it; or it appeared after the confirmation, and is never rebooted by this page |

**Stop** pauses the update; a paused one offers **Resume**, and **Retry** or **Skip** on the row that holds it. It pauses too when a reboot was not delivered or failed, and when the tab is hidden. What the Player reports of photos it could not prepare does not pause it. One reboot at a time holds per page only: another page, or a Reboot from a Node's page, can reboot another Node meanwhile. Nothing about the update is stored in Central: closing the page stops further reboots, and on reopening it works the rows out again, names the Nodes and waits for **Resume**. Every Node's version is set at the start, so any Node that restarts for any reason starts the new release. **Undo**, when it is done, puts each Node's previous version back.

### A Node that went back to its earlier version

**Upgrade one Node:** its page says when a newer release is ready ("v0.62.0 is available.") and installs it on that Node alone (**Install v0.62.0…**). Releases does the same for any release, and Update the wall for every Node.

A version that does not come up on a Node goes back by itself to the last one that Node ran well on ([0053](decisions/0053-a-version-that-does-not-come-up-goes-back.md)). Releases and the Node's page say so ("v0.61.0 did not come up: its Player was not running. Central put back the last version it ran well on, at 10:32 PM."), Update the wall pauses on its row, and the notification channels hear of it.

- **Why it did not come up:** the Node's page, under Log, at that time. A Node that never got far enough to send its log has none.
- **Its Frames are still dark:** switch the Node off and on; it starts the earlier version.
- **Try the version again:** Install it on that Node from Releases. It is judged afresh.
- **The rest of the wall** still has the new version chosen. If it is a bad release, put the earlier one on the wall.
- **What Central counts on:** `SELECT device_id, deployment_id, proven_deployment_id, went_back_from, went_back_because, to_timestamp(went_back_at) FROM devices;`. After this release first starts, each running Node's version is marked within about a minute; until then it has nothing to go back to.

### Bind an HDMI port to a Frame

Each port in the chooser names the Node, the port and the display on it (make, model and serial, when the display states them), and says whether the port is free. **To tell two new Nodes apart,** plug them in one at a time: the one that just appeared under Hardware › Feeds no Frame is the one you plugged in. Or match the display's make, model and serial, under the Display's Details on the Node's page, with the label on the screen. There is no Identify button: the owner had it removed on 2026-12-11 ([0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-the-last-part)).

**Outputs with no Panel connected are not offered.** The Pi's Display Host reports each HDMI port as a screen comes and goes. An Output with none reads "No Panel connected now" and is not offered; connect and power the Panel, and the Output becomes Free by itself, with no restart. A Player with no Display Host (a demo Player) has only what it listed when it enrolled: there it reads "No Panel listed at the last enrollment", and the Player must be restarted once the Panel is on. The Player enrolls each Output with its mode as built (Weston's, before any turn), so Central can size photos and check a Position against the real screen.

A port is connected to a Frame from one place, the Frame's **Hardware** tab (one home per setting, [design language P1](design-language.md#1-principles)); the Node's page shows its ports read-only and links a free port to the Wall. The write carries the Frame's `generation` token and is refused rather than applied when something changed:

Open the Frame's page, open its **Hardware** tab, and choose a port from "Choose a Node and HDMI port". Nothing is pre-selected, even when there is one option. Then press "Connect Frame <frame>". If a refresh removes the port you chose, the choice is cleared and announced. If the connection is refused ("That output was just bound elsewhere", "That Player is no longer available", or "This Frame changed — reload and review its binding."), your choice is cleared; choose again from the current list.

**After a bind, calibrate the Frame again.** A successful bind or unbind bumps the Frame's `generation`, clears any live calibration lease, and **invalidates calibration**, so after a connection the Hardware tab says "Connected. Set this Frame's position on its Display." with a **"Set its position"** button that opens the [Position tab](#operator-console-calibration-and-conflict-states) (no page changes by itself). The Hardware tab also shows the Node and HDMI port that feed it and, under Details, the display at the Player's last enrollment. This is a forced re-validation, not data loss: a Frame's readiness is worked out, never stored, and a bind or unbind leaves its latest Position commit behind the new `generation`, so it reads not ready until Position is committed again. Neither writes the `calibration` column, so the committed calibration persists and is available to re-confirm. Only a fresh save overwrites it. Retire changes no binding and no calibration. If the Frame changed underneath you (a concurrent bind or unbind bumped its `generation`), the write is refused with **409 `binding_generation_conflict`** and nothing is applied.

### Confirmation dialogs

**Disconnect** (the Frame's Hardware tab), **Disconnect every Frame…** and **Retire Node…** (a Node's page, Danger zone), and Delete frame each open a confirmation dialog. It names the target, says what will happen, and records what you saw when you opened it; the write uses exactly that, never a later refresh. Its confirm repeats the verb and the object ("Disconnect Kitchen", "Disconnect 2 Frames", "Retire Mantel Pi").

- **Disconnect** ("Disconnect Kitchen from Pi 3f2a9c?") is a plain confirm, not a danger one, and says what it loses: the Frame goes dark at once on its HDMI port; its position is kept but must be checked again once it is connected; the Scenes on it now are planned again without it and do not resume where they were if it is connected again; the Pi's other Frames are planned again too. There is no Undo: connecting again cannot put back what the Scenes were showing.
- **Disconnect every Frame…** (a Pi that feeds a Frame) opens "Disconnect every Frame from Pi 3f2a9c?", disconnects each Frame in turn and ends as "Disconnected K of N Frames from Pi 3f2a9c" with a result for each Frame and, when some were not, how to go on. A Frame that changed or was already disconnected is skipped and the rest continue; an unknown outcome stops the sequence, and the remaining Frames are marked not attempted. Nothing is resent.
- **Delete frame** lists live Runs; the delete is refused until they finish.
- **Retire Pi…** (a Pi that feeds no Frame) requires typing what the Node is called (case does not matter): its confirm stays disabled until then. It is the only dialog that asks you to type.

While a write is in flight, Esc and Cancel do nothing. Then the dialog shows one of these results:

| Result | What it means | What to do |
|---|---|---|
| Done | Central applied the write. The dialog closes and a status line confirms it. | Nothing. "Not updating" under the header means only the read after the write failed; the write stands. |
| Refused, with a reason | Central refused the write and changed nothing. | Read the reason, fix it, and confirm again, or cancel. |
| "Changed since you opened this. Reopen to review." | Someone changed the Frame after you opened the dialog. Nothing was written. | Close, reopen, and review the current state. |
| "Already done." | The Frame was already unbound or deleted. | Nothing. |
| "Central did not answer. Check this after the next refresh." (outcome unknown) | The request timed out, the network failed, or Central answered with a server error (5xx). The write may or may not have been applied. | Wait for the next refresh and check before trying again. |

### Retire, replace, and revoke

**Retire only a Player you will never use again.** Retire is offered only on a Node that feeds no Frame, and Central refuses to retire one with any bound HDMI port (409 `node_bound`, "This Node still feeds a Frame. Disconnect every Frame first."). It has **no undo, even after re-imaging**: the device id comes from the hardware serial, and a retired serial is refused at enrollment. A retired Node's ports can no longer be bound.

A Node and its Player are retired together, in one place: `devices.retired_at` (since migration 137; `players.retired_at` is gone). The Player's open session is refused at its next call, because its `authority_epoch` moves on. To list them: `SELECT device_id, serial, to_timestamp(retired_at) FROM devices WHERE retired_at IS NOT NULL;`

**To replace a Pi, unbind it; do not retire it.** Disconnect the old Pi's Frames (or use **Disconnect every Frame…** on its page), then connect each Frame to the new Pi's port from the Frame's Hardware tab. The old Pi returns to Unbound and can be bound again later. **Unbind** (`DELETE /v1/operator/frames/{frame_id}/binding`) changes no Player record.

**To revoke a compromised bound Pi, unbind it, then retire it immediately.** Unbind alone leaves its session token valid and its serial free to enroll. Retire (`POST /v1/operator/node/devices/{device_id}/retire`) revokes its authority and refuses its serial from then on. **If that Pi had an own show, it also held the Immich key** ([0063](decisions/0063-a-pi-keeps-a-show-of-its-own.md#the-immich-key)): make a new key in Immich, put it in Central ([Settings › Photo library](#the-library-key), or [the deployment's secret](#the-deployments-immich)), and delete the old one in Immich. Central sends the new key to every other Pi that has an own show. Its serial can still netboot ([the removed V1 base selection](#base-image-auto-mirror-0012-removed); owner Question 4 of the [slice 2 design](operator-console-ux-pass2-onboarding.md#12-costs-deferrals-and-questions) is pending).

### Returning known Pi

**Returning known Pi.** When a Pi central already knows reboots, it re-enrolls by hardware serial and central self-heals it straight back to its old bindings — so it reappears already feeding its Frames (a Frame is bound to the Node's HDMI port, `frames.device_id` and `output_id`) instead of reading Unbound. Recovery is a **serial-match convenience, not cryptographic identity** — the serial is not a secret and central does not prove the box is the same box, only that it presents the same serial. The console shows no banner for it: the enrollment under the Node's page, Player › Details, is Central's durable record of the latest enrollment, and every boot mints a fresh `authority_epoch`, so a new epoch on its own is normal, not an incident.

## Operator console: calibration and conflict states

Every Frame has **one page** (`#/wall/frames/<id>/<tab>`), opened with one click on its tile on the Wall plan (or its Unplaced tray entry, a To finish link, Home's tile or row, or a Node page's Frame link). Its heading is the Frame's name (**More › Rename** changes it), with a link back to the Wall, its word and since when, **[Find the cause](#find-the-cause)** when it needs a look, and "Fed by Node 3f2a9c, HDMI 1", a link. While Central can't tell about the Frame, a setting tab says "Not applied yet: this Frame can't be reached." over its controls. It has five tabs: **Overview** (what Hearth sends to it now and what waits underneath, and how to put content on it; Central's own account, its Runs and their priorities, is under **Details**), **Position**, **Picture**, **Power** ([display identity and power](#display-identity-and-power)) and **Hardware**. Position and Picture are reachable **only from the Wall section**; calibration is a hardware concern deliberately hidden from show programming, which sees only a Frame-health label ([R4](#operator-console-sections-links-and-drafts)). The page is `central/console/src/pages/frame-page.tsx`.

**Position** sets where the picture sits on the Display: one upright box on the screen as it hangs, its left, top, width and height ([0030](decisions/0030-frame-box.md); owner, 2026-10-19: "I need to be able to set width and height independently, along with the position of that box on the display"). The box is the Frame's shape and size: its pixels, its shape and its size on the wall are worked out from it, never typed. The tab names how the screen hangs ("This screen hangs with its top to the right.") with a link to the Hardware tab, where it is set. Drag the picture to move it, or any edge or corner to change its width and height; choose a **Step** of 1, 10 or 50 pixels and press the arrows (or the arrow keys on the focused drawing); type **Left**, **Top**, **Width** and **Height** in whole pixels of the screen as it hangs; **Fill the screen** makes the box the whole screen; **Centre** centres it. Under the drawing, **This Frame** reads its shape ("1,920 × 1,080 pixels, 16:9") and, when the Display states its size, its size on the wall. A box always lies on its screen, so nothing is refused for running off it. With the screen's size not known, the drawing stands in at 16:9 and the tab says the numbers are pixels of that stand-in, kept as shares of the screen. There is no corner, angle or skew: the picture is never turned within the screen. **Picture** has two sections that never affect each other ([0022](decisions/0022-picture-hardware-and-software-apart.md)). **Display (hardware)** holds the display's own picture settings, the ones on the picture list it answered when its Pi asked over the HDMI cable's settings channel (DDC/CI), in the display's own count; **As the display has it** hands one back to the display's buttons, and nothing is written for it. **Hearth (software)** holds the four the Player applies to the picture it sends: brightness and contrast 0–150 % (100 % changes nothing), colour temperature and gamma. Both belong to the Display, so they follow it to another Pi. The controls act live with their own session, **Done** and **Revert**, and **Copy to other Frames** copies the four Hearth values and each display value set in Hearth that the target's display offers the same way, naming the rest as skipped, never a position ([display-control skill](../.claude/skills/display-control/SKILL.md)).

**Changes show on the Display as you make them.** While the Position tab is open (and the browser tab is shown), the page keeps a live session with Central (Central calls it a calibration trial): each change is sent to Display Host on the Frame's Pi. The bar at the bottom of the tab reads "Sent, waiting for the Frame" until the latest change is presented, then "Presented · 21:04:07" (Central's time of the acknowledgement). **Done**, in the same bar, saves the change and is offered only once the Pi has presented the latest change (Central refuses a save otherwise); the bar says why when it is not. **Revert** ends the session and returns the controls to the saved values. The session does not time out while the tab is open: the page sends `keepalive` (with its status read) every half second, and before Central's hard limit (110 s, under the Node's own 120 s cap) it hands the session over with `renew`, which ends it and begins the next one at your draft in one step, so the Display never shows the saved values in between. Your draft keeps the saved revision it was made from and sends it with every change, `begin` and `renew`, so a save made elsewhere meanwhile is never overwritten: Central refuses the draft and the page asks you to Revert. Leaving the tab with changes not kept asks **Keep** (Done), **Revert** or **Stay**; leaving the page reverts them, and the page says when on your next visit; hiding the browser tab ends the session at once and showing it again resumes your draft; a closed browser tab ends within Central's 5 s idle window. A refusal that passes (the Pi briefly away) shows while the page keeps trying and goes by itself. The drawing places the box by **the same pixel rule Central and the Player use** (`contracts/frame_fit.py` `place_box`, mirrored by the console's `src/placement.js` `placeBox` and held to it by `tests/test_console_placement.py`), so the box drawn is the pixels the Pi shows. With no size reported, the steps are pixels of a 1,920 x 1,080 stand-in and the tab says so. A background refresh never overwrites the draft.

An unbound Frame says "Choose which Node and HDMI port feed this Frame first (Hardware tab)."

| What happened | What you see | What to do |
|---|---|---|
| Another window or operator is adjusting the same Frame | "Someone else is adjusting this Frame. Hearth connects as soon as they finish." | Wait; an abandoned session ends within 5 s. |
| Someone saved this Frame's position or picture after your session began | "Someone saved a different position or picture for this Frame meanwhile. Press Revert to load it, then adjust again." | Revert, then adjust again; your stale Done was **refused**, not applied. |
| Your latest change is not presented yet | Done stays disabled ("Sent, waiting for the Frame") | Wait; check the Display and its Node if it does not change. |
| The Pi or its Display is not reporting | The refusal in plain words ("Retrying"), while the page keeps trying; Central's code under **Details** | Check the Pi is on and the Display plugged in; it clears by itself. |

**Hardware** holds the Node and HDMI port feeding the Frame (**Connect Frame …** from a free port, **Disconnect from this Node**, and the Display on it now, as the Node reports it; who said so and when is under **Details**) the **Display** the Pi reports on that port (make, model, serial or "Recognised by make and model on this Frame", and the modes it lists, read-only; with a **Display changed** card when it is not the one the Position was set against), the Display's **Size** (from its EDID: "95 × 54 cm", or "Does not state its size"), the **Frame** section (**Shows videos**, a switch saved at once; **Size on screen**, the Frame's pixels and shape from its Position box; **Size on the wall**, the box's share of the Display's size, or "Not known (this display does not state its size)"; and a link to change both on the Position tab) and **How the screen hangs**: Upright, Top to the right, Upside down or Top to the left, where the screen's own top edge is as you face it ([0029](decisions/0029-render-planes.md); owner, gate answer Q3, 2026-10-17: the turn belongs to the spot on the wall, so it stays with the Frame through a Pi swap or a port change). A choice applies at once (no Done): the Pi turns the screen, the picture turns with it, and the Position becomes one to check ("The picture turns now. Check its position on the Position tab, then press Done there."), because a box is fractions of the screen as it hangs. Nothing about the Frame's size is typed on this tab: there is no pixel, diagonal or wall-size field ([0030](decisions/0030-frame-box.md)).

A Frame whose Pi did not start from Hearth (Central holds no node boot for it, `not_admitted`: a Compose or demo Player) cannot be positioned from the console: it is told so and linked to its Node's page. Central has no other calibration path; the legacy preview and its `POST /v1/operator/frames/{id}/calibration` route were deleted in PR 45. The wall demo and the tests save a Frame's Position through Registry's Save compare-and-set, the one a trial's Save crosses (`tests/support/position.py`).

Power is on the Power tab.

### A display's picture with Central away

Each Pi keeps the picture of its displays and shows it by itself ([0060](decisions/0060-picture-settings-live-on-the-pi.md)). With Central away it goes back from a change someone was trying within 3 minutes (its journal: "goes back to its display's kept picture"), and ends "Just for now" on time. `nats kv get state_display pictures` through the Pi's door gives what it keeps, `desired_display pictures` what Central asks; apart from `trying`, the two are equal once it has a change. `null` means it could not read what it was sent (its journal: "the displays' pictures refused") and follows the picture documents.

After a **Copy to other Frames**, "Not on every Frame yet" names each Frame whose Node does not have the copy (`GET /v1/operator/pictures/unreached`), with the same meanings as [Night off's](#night-off-and-the-week). **After taking Central back to an older release, restart the Pis**, or a picture changed in the console does not show.

### Set up a Frame by eye (0048, 0066)

**What you need:** the TV's remote, a phone with the console open, a sheet of plain white paper, folded in four, with tape that lifts off, and an evening. Nothing printed, no meter. For lamps that switch by themselves: Home Assistant with Galleria; without it the page says which lamp to switch. Where Adaptive Lighting runs, it stops driving a lamp while that lamp is matched and takes it back afterwards.

1. Open the Frame's **Overview** and find **Set up**, with the Frame's name. Press **First evening**: it goes through the TV's settings, Does it hold?, Black, Fine detail, Contrast and color and Brightness against paper, then Tonight's room, Greys and See the difference. Each step shows what the Frame should look like. At the TV's steps the Frame shows a test picture that nothing of Hearth's changes, and it stays up while the remote is turned; after Brightness the remote is done.
2. **Each lamp**, after dark, that evening or another: three cards hang once, then each lamp is matched alone. Stop whenever you like; each lamp is kept as it ends.
3. **Daylight**, once by day: one match. Until then daytime is a guess that leans dull.

Any tool opens at any time, in any order ([0066](decisions/0066-setup-as-a-toolbox.md)). After a change with the remote that no tool asked for, open **Something changed**: Hearth can't see the remote.

Matches are rows of `setup_matches`; nothing edits one, and Undo withdraws it. The values follow from all of them, so do not correct a value in the database: withdraw the match or make it again. Each row says which tool, which Central and which setup file it was made with.

**To change what a step says,** a TV's name for a control, the checklist or a sample picture: edit `central/frame_setup/setup.json` and raise its `number`. `pytest tests/test_frame_setup_file.py` checks it. It reaches the house with the next release of Central.

| What you see | Why | What to do |
|---|---|---|
| Does it hold?: "This TV changes its own light." Your matches count, and may drift | The TV dims dark pictures (an energy saver, a local dimming mode) | Nothing, or switch that off and open the tool again |
| Fine detail: "This TV draws fine patterns its own way." | The TV scales or sharpens the picture | Nothing, or set the picture size to the whole picture and sharpness to 0, then look again. Greys comes from the lamps meanwhile |
| "The TV's light or signal may have changed since" or "Made before the TV changed" | The matches belong to another setting of the TV; they stay in use | One card match: **Tonight's room** |
| "… while you matched, so this match started again" | The named room light went on or off, or changed its level or color, during a card match | If that light does not matter, **Carry on where I was**: the match goes on and light changes are ignored from then on (**If a light changes during a match**, at the end of the list of tools, turns that back). Otherwise leave the lights as they are and match again. If its light does not fall on the Frame, open the tool again while it is on and untick it. If it keeps changing, pause what changes it (a schedule, an adaptive-lighting integration) |
| "The lamps do not add up" | The lamps matched one by one do not make the lamps together | Do **Greys**, then **Tonight's room** again; no value was changed |
| "Not followed yet: Sofa lamp" | Home Assistant did not report it within 30 s | **I switched it**, or **They share one switch**, or **Skip this one** |
| "… closed Fri 21:56, when its page was left" (or its page was closed or asleep for too long, or the TV it was for went away) | Nobody pressed **Stop for now**: another page or tab of the console was opened, the phone slept for 10 minutes, or the TV's connection went away or another TV was plugged in | Open the tool again. What was matched, and what was said of each of the TV's settings, is kept, for the TV it was for |
| A tool says "After dark" | Lamps can't be told from daylight | Come back after dark |
| Lamps stay as a step left them | Central stopped mid-step | Galleria gives them back when the ask runs out (10 minutes at most) |
| Every picture on a Pi went neutral after an upgrade | Central or that Pi is older than display line schema 14 | Upgrade every Pi, then Central |

The toolbox was tried with a pretend Frame only. On a real display: NOT RUN.

### Set up a display with the meter (0041)

**What you need:** a spare Pi 5 enrolled as a Node, with a Camera Module 3 on a tripod facing the Frame (the whole screen and a grey card beside it in view), the camera stack installed on it (`python3-picamera2`; the image does not carry it yet), and, for Exact colour, a colorimeter with ArgyllCMS `spotread`. Room lights are switched through Home Assistant and the Galleria integration, which must be loaded.

1. Open the Frame's **Picture** tab. **Measure with the meter** appears once the meter has sent a picture in the last 90 s; without one, [set the Frame up by eye](#set-up-a-frame-by-eye-0048-0066).
2. Tap the grey card's cells on the meter's picture, then **Start measuring**. Keep out of the camera's view. The steps show as they go; **Stop** ends the run and Galleria puts every lamp back as it was.
3. When the steps end, set **Shadows** on the grey ramp, look at the photos, then **Done** (keeps everything) or **Revert** (keeps the house's lamp and daylight facts, drops the display's changes).

| What you see | Why | What to do |
|---|---|---|
| "Setup stopped": the display's light kept changing | The screen or the room moved during the steady check (auto brightness, an eco mode, a passing cloud) | Turn off the display's automatic picture features in its menu, then start again |
| "Setup stopped": the meter stopped sending pictures | No reading newer than the pattern within 45 s | Check the meter Node is online and its camera is seen (`journalctl -u` the host service: "no camera" is logged once) |
| A lamp says "check after dark" | Daylight moved too much while it was learned | Run setup again after dark; lamps are learned again, the rest is quick |
| Lamps stayed in the run's state | Central stopped mid-run | Galleria restores them within 2 minutes of the last ask; a Home Assistant restart mid-run loses the saved states, so set them back by hand |
| A run shows as failed after a Central restart | Runs live in Central's web process; a restart fails any open run | Start again |

## Operator console: running the show

The Show sections (**Now**, **Scenes**, **Schedule** and **Sources**) are the content-and-schedule layer: Sources, Scenes, Programs and Runs. The wording and states below are owned by the [slice 3 design](operator-console-ux-pass2-showrunner.md), and the step flows by [passes C and D](operator-console-ux-pass2-flow.md#7-the-flows-defaults-have-a-source); this section is how to use them, job by job.

**Show sections never show a Frame's Position or Picture (R4).** Hardware setup (position, brightness and the Frame's Shows videos) lives only on [the Frame's page](#operator-console-calibration-and-conflict-states) on the Wall. The **only** hardware fact the Show sections see is each Frame's **health label**, the same one the Wall shows ([wall health](#operator-console-home-a-frames-status-and-what-is-wrong)), including "Needs calibration" when the Frame is not ready (its worked-out `readiness` is not `ready`; [display identity and power](#display-identity-and-power)): a Frame that cannot present matters at show time. The label is **status, not a control**; you fix the cause on the Wall.

### Step flows: one question at a time

Making a Scene, scheduling it, adding a Source and showing a Scene now are **step flows**. Each step asks one thing. A stepper above it names the steps (under 850 px it reads, for example, "Step 3 of 5 · Frames"), and earlier steps in it are buttons that go back to them. **Back** and **Continue** sit below the step; Back on the first step returns to the section. Values that have a stated default sit under a collapsed **Advanced** on their step, whose summary line says what is inside. The last step, **Review**, lists every answer, the advanced ones included, each with **Change**, which opens its step.

- **Continue checks only the step you are on.** Its reasons appear beside its fields and focus moves to the first one; later steps say nothing until you reach them. After a Change, Continue returns toward Review, stopping at any step that still has a problem.
- **The final button** (Save Scene, Replace Scene, Schedule Program, Add separate windows, Save Source, and Show now's “Show for 1 hour”, “Show until 23:00” or “Show until I stop it”) checks every step. With problems it sends nothing: a list at the top of the step names each, and choosing one opens its step (and its Advanced) with focus on the field.
- **A button is never disabled over a problem.** Only a write in flight disables one, and the step is read-only meanwhile; Replace Scene also waits while the Scene is stale (below). **Finish** on a Run that is already finishing is disabled, and its card's "Finishing: requested 20 s ago" says why.

Drafts, addresses and browser Back are described in [sections, links and drafts](#operator-console-sections-links-and-drafts).

### Names and ids

You **name** Scenes and Programs on their Review step; the console derives the id Central stores. Accents are dropped, letters are lowercased, every other run of characters becomes `-`, and the id is cut at 96 characters: "Family Evening" is shown as "Saved as `family-evening` · Change". Central keeps only the id (there is no stored display name), so cards and Runs show ids.

Type an id yourself, with **Change** (it opens Review's **Advanced** with its **Id** field), when:
- the name has no Latin letter or digit: Advanced stays open with "This name needs a Latin letter or digit for its id; type an id."; or
- you want a particular id. An id starts with a letter or digit, then letters, digits, `-`, `_`, `.` or `:`, up to 128 characters.

A name whose id already exists is refused before anything is sent ("A Scene called `family-evening` already exists; choose another name."). The check uses the last refresh, so two operators can still pick the same new id within a few seconds of each other. For a **Scene**, Central refuses the later save: "A Scene with this id was saved meanwhile; nothing was replaced." Choose another name, or Edit the stored Scene. For a **Program**, the later save still replaces the earlier one (Program saves have no guard; slice 3 Question 4). Activation ids are never shown.

### Now: show a Scene now

Press **Show now** on Now, on a Scene's card, or after saving a Scene. The flow is **Scene → Review** (`#/now/show/scene`, `#/now/show/review`):

1. **Scene to activate**, with the frames it reaches and their health. A Frame that needs attention links to its Frame page's recovery tab; a healthy Frame remains informational. The health label is Central's latest accepted Player readiness report, not confirmation of visible pixels. Opening a recovery link and returning keeps the Show now draft. From a Scene's card or a Scene's Save it is already chosen.

Both Show now steps also show a **Saved Sources** panel: "A Source keeps playing what it has found while it is checked, and while Immich cannot be read." It lists each live Source of the selected Scene with its check state in the [media pipeline's](#the-media-pipeline) words and **Check now**. Check now asks Central once (`POST /v1/operator/sources/{ref}/checks`) and shows "Check requested. Photos keep playing while Hearth reads Immich." until Central serves a different check for that Source; then the row shows the new state. The comparison is with what Central served, never with the browser's clock. If the request's outcome is unknown, it says "The request's outcome is unknown. Look at the Source's state before asking again." The state does not mean media is prepared for a Frame, or that anything is visible. A hand-picked Scene reads "This Scene uses hand-picked media; checking a Source does not change its chosen items." The state is advisory: it does not block Show now.
2. **Review** lists the Scene, its frames, the **Priority** and **If it is already running**. Under **Advanced** are **Activation priority** and **If it is already running**. Press the button that names the outcome: **Show for 1 hour**, **Show until 23:00** or **Show until I stop it**.

**The priority defaults to the Run already on top.** Review reads, for example, "5 (the default: the highest Run on its frames has priority 5; at equal priority the newer Run shows on top)", or "0 (the default: no Run covers its frames)". It is the highest priority among the live Runs covering any of the Scene's frames. That is enough to show on top, and one more is not needed: Central ranks layers by priority, then by admission order, and at equal priority the Run admitted later wins, so the new Run shows over the one already there ([flow design §7 J7](operator-console-ux-pass2-flow.md#7-the-flows-defaults-have-a-source)). Until you type a priority, the default follows the Runs as they change, even while Review is showing. A priority below it holds Advanced open and says where the Run would stay, for example "At priority 3 this stays underneath the Run of evening (priority 5) on lobby-left." No priority shows it on top of a Run that **protects** one of its frames: Central refuses the activation at any priority, so Review drops "shows on top", holds Advanced open and says, for example, "Central will refuse this at any priority: lobby-left is protected by the Run of evening." Finish or cancel that Run first.

**If it is already running:**
- **Leave it running** (default): nothing changes; the outcome reads "Not started: evening is already running, left as is."
- **Restart it:** ends the current Run and starts a new one now. A restarted Run has **no Program end**. A Scene with Keep playing on plays until you finish or stop it; one with Keep playing off plays one cycle, then ends.

Show now (`POST /v1/operator/activations`) answers synchronously, and the console shows exactly that answer on Now:

| Outcome | Reads | What to do |
|---|---|---|
| Admitted | "Started: Central admitted a Run of evening." | Nothing. It is Central's Run, not confirmation from the panels. |
| Refused by protection | "Not started: lobby-left is protected by the Run of evening." | The Run named is the one Central reported as blocking. Finish or cancel it, or wait until it ends. A Scene that itself protects a frame covered by a higher-priority Run reads "Not started: this Scene protects frames that evening's Run (priority 5) covers; use priority at least 5." |
| Other refusal | "Not started: 16 activations are already waiting.", or "Not started: `<error>`." | Correct the cause and try again. |
| Outcome unknown | "Outcome unknown. Try again; it will not start twice. Changing the form makes this a new activation." | The request timed out, failed, or Central answered with a server error, so the Run may or may not have started. **Press the same button again, unchanged.** |
| Session ended | "Not started: the session ended. Sign in again, then activate." | Sign in; the draft is still there. |

**Why a retry cannot start the Scene twice.** Each activation carries a hidden key. It is made when the draft opens and again whenever you change a value (choosing the value already there changes nothing). It stays with the draft across steps, sections, a Wall visit and the sign-in screen. After an unknown outcome the flow stays on Review with the same key, and Central answers a key it already knows with its stored result. A known outcome ends the flow. The flow never replaces a draft that holds changes or awaits a retry; a clean one follows the Scene you last saved or picked.

Queueing an activation and overriding protection ("force") are not offered: design bead 3B-3 is deferred until the owner answers its Question 6 ([slice 3 design](operator-console-ux-pass2-showrunner.md#18-costs-deferrals-and-questions)).

### Now: what is playing, and why

Now starts with **Playing now**: a card for each Scene that is playing, with its first photos, the Frames it plays on by name, how often the photo changes, and one line on why it is there: "Started 5 min ago by Schedule Weekday evenings", "… as the Default Scene", or "… by Show now or the API". **Details** on the card holds its priority, what it protects and the Scenes it started. With nothing playing it reads "Nothing is playing. Show now starts a Scene." The card says what Central asked for; it is not a readback of the panels.

- **Finish** (`POST /v1/operator/runs/{id}/finish`) lets the Scene end the natural way, with its ending.
- **Stop now** (`…/cancel`) asks first, then stops it at once, without its ending; Scenes it started stop too.

Scenes that ended in the last day are under a closed "Recently ended (N)".

Below, **Each Frame now** has one row per Frame: its name (a link to its page), its health word and what it plays, with two questions, **Why?** and **Why nothing new?**. **Why?** lists the Scenes Central has for that Frame, the one on top first. Each layer underneath gets one sentence, always with its **priority N**:
- a lower priority: "morning (priority 1) is underneath: evening has priority 5.";
- the same priority: the Scene Central **started later** is on top. This is the order Central admitted them, not the Schedule's start time; Schedules starting at the same instant are admitted in id order;
- the same Scene Run: the later child Scene is on top.

The Frame page's Overview shows the same answer as one `planned` fact. It names Central's projection, made before any media is chosen, never what the Panel shows. Each layer underneath gets one sentence, always with its **priority N**:
- a lower priority: "morning (priority 1) is underneath: evening has priority 5.";
- the same priority: the Run Central **admitted later** is on top. This is admission order, not the Program's start time; Programs starting at the same instant are admitted in Program-id order;
- the same Run: the later child Scene is on top.

**Its limits are always shown.** If the winner has no usable media for this frame (none eligible, still preparing, or no compatible variant), Central plans the next layer down instead. An unbound frame gets no layers at all. A partly transparent or fading layer shows what is underneath. The panel reports what Central intends; it never says a frame is LIVE or confirms what a panel displays (R2). **Why nothing new?** is the next section.

### Why nothing new on a frame?

On Now, open **Why nothing new?**on the Frame's row. It opens under the row as **"Why nothing new on lobby-left?"**. It walks from intent to equipment; each step restates a served fact, and the first step that is not ok is marked **Stops here**. Fix that one first.

| Step | Stops when | What to do at that stop |
|---|---|---|
| 1. Intended? | "On top: nothing · no Run puts a layer on this Frame now". (If a Run on the frame ended, this step is only informational and the chain stops at step 2.) | [Show a Scene now](#now-show-a-scene-now), or [schedule a Scene](#schedule-a-repeating-schedule-step-by-step), that targets the frame. |
| 2. Run ended? | The last Run on the frame ended ("evening's Run ended at 18:00:30 after one cycle") or was cancelled. If the Scene keeps its last still, it adds "if its last item was a photo, the frame keeps that still (a video is not kept)". | "After one cycle" means Keep playing was off: edit the Scene and turn it on, then start it again. |
| 3. Authored? | The winning Scene uses fixed, hand-picked media ("new photos never appear by design"), or shows black by design. | Nothing is wrong. To show new photos, use a live-source Scene. |
| 4. The Source | None of the Scene's Sources has photos in its pool: "None of this Scene's Sources has photos yet.", or "Hearth is still reading this Scene's Sources." while a check runs. Each Source is named with its pool's count and its check state. A Source whose last check failed but whose pool has photos passes: its photos keep playing. | Read the [Source states](#the-media-pipeline) below; an empty complete check means the Source matches nothing, so widen it. |
| 5. Check this frame | Press **Check this frame**. It reads every Source's pool items that fit the frame's shape and counts what Central would do with them: "12 usable · 3 still preparing · 1 failed to prepare · 2 with no compatible version". It stops on "Nothing usable yet: …" or "No item in the Source fits lobby-left's shape." | Still preparing: wait for the worker. Failed to prepare: read the worker line. No compatible version, or nothing fits: the frame's shape (for example portrait) excludes the Source's items; widen the Source. An item two Sources share is counted once; a Source whose last check failed still counts, as planning still plays its pool. |
| 6. The worker | The worker is not ok. | See the worker line below. |
| 7. Frame health | The frame's health is not ok. | Fix it on the Wall ([wall health](#operator-console-home-a-frames-status-and-what-is-wrong)). |

**Limit:** the check is a count of each item's standing. It does not report which item Central picks for the next cycle; with some items usable and others not ready, a cycle that lands on one not ready plans the next layer down, as the step's note says.

### The media pipeline

The **Media pipeline** panel is at the foot of Now (it is left out while the Show now flow shows a step). Central fetches media from the photo library and prepares it; Players get it only from Central. All media ages are on one clock, the database's: the worker's and Central's times are both stamped by it, so a skewed server clock cannot raise a false "quiet" or "overdue" ([one media clock](module-media-worker.md#one-media-clock)).

**Worker.** One line:
- "Media worker last reported 40 s ago · preparing 3 · waiting 12 · failed 2 · failed, retry pending 1 · cache 4.1 of 8 GB" when it is healthy. Preparing is running or publishing; waiting is queued; "failed, retry pending" appears only when a failed job is waiting to be retried (planning treats it as failed until then). Only jobs of the **current preparation recipe** are counted; a recipe change fails the old recipe's queued jobs and planning asks for them again.
- "never checked in", "reported: storage is full" (or another reported error), or "quiet for 14 min" (no check-in for over 11 min; it checks in every 5 min) is an alarm, and a separate **Jobs and cache** line shows the counts. Check the worker process and its logs; for storage pressure, free space or raise the cache limit.

**Each Source** gets a row: its plain name, its state, how far a running check has read ("Checking: 12,400 photos so far") and "Last complete check 21:04". A **check** is one complete read of the Source's queries from Immich, which runs every 15 minutes, on Save and on **Check now** ([how a check works](module-media.md#live-discovery-pagination-and-metadata)). The pool is what the checks confirmed; **a check removes photos only when it completes**, so a failed or half-done check never empties a Source, and the wall keeps playing the pool it has. That is why a failed check is a notice, never an alarm.

| Check | Reads | What to do |
|---|---|---|
| Never checked (to-do) | "Not checked yet" | A new Source, or one on a connection that has no key yet ([connecting Immich](#connecting-immich)). |
| Checking | "Checking: 12,400 photos so far", with " · last complete check 21:04" after an earlier one | Nothing: photos join page by page and play from the first page. |
| Complete | "Checked 21:04" (with its day when not today) | Nothing. |
| Incomplete | "Checked part of it: more than 1,000 photos share one moment" | Nothing removed; the pool keeps what it found. Narrow the Source (for example by dates) around that moment. |
| Failed | "Immich could not be read: see Photo library. Photos keep playing." | The connection needs a look; its card on [Settings › Photo library](#connecting-immich) names the fix. |
| Failed | "An album, person or tag in this Source was deleted in Immich. Photos keep playing." | Edit the Source and choose again. |

<a id="why-videos-were-converted"></a>**Why videos were converted.** The worker logs each video's outcome, and each copy keeps it. To count the library by it (no reason is repackaged; a video with several reasons counts once under all of them), in Central's database:

```sql
SELECT produced_detail->'converted_because' AS because, count(*) FROM assets
WHERE kind = 'media-variant' AND jsonb_typeof(produced_detail->'converted_because') = 'array'
GROUP BY 1 ORDER BY 2 DESC;
```

A video that ended `worker_died` was running when its worker died, twice ([0045](decisions/0045-convert-only-what-does-not-fit.md#a-job-that-kills-its-worker)); it is not tried again until the video recipe changes.

**A check never stays stuck.** A check whose next step has not begun for 15 minutes (its worker died, say) is resumed from where it stopped by the next 30-second tick, and a dead worker's unfinished media job, preparation included, is handed back to the queue within about a minute ([the media queue's rescue](module-media-worker.md#the-media-queues-rescue)). Neither needs Check now or a restart.

**The pool beside the Photo source editor** words the same check with its counts: "12,400 in the pool so far · up to 41,203 in Immich" while checking ("up to" is Immich's own count, which includes partners' photos, stacked copies and exclusions), "2,301 photos · 14 videos · checked 21:04" when complete (zero here is truly empty: "No photos match."; widen the Source). Under the counts: "Immich is still reading 37 photos" (Immich has not read their size yet; they join once it has), and the photos left out by reason, "2 could not be read" (Immich's answer for that photo did not parse) and "1 is too large" (over Hearth's pixel, size or video-length limits). The counts are photos in the pool, not photos ready for a particular Frame.

### Scenes: make a Scene step by step

A Scene is a per-frame composition. Scenes lists every stored Scene as a card, then **New Scene**. The flow (`#/scenes/new/<step>`) asks:

| Step | Asks | Default |
|---|---|---|
| 1 Kind | **Live from a Source** (each frame shows the Source's media as it changes, re-checked centrally) or **Hand-picked per frame** (you choose one item for each frame). It comes first because it decides whether step 3b is asked. | Live |
| 2 Frames | The target frames, grouped **"Frames on `<surface>`"** and **"Frames not on any wall"**, each with its [health label](#operator-console-home-a-frames-status-and-what-is-wrong). Asked before Photos (follow-ups C1), so Photos can show what fits them. | none: required |
| 3 Photos | **Photos from**: one or more saved Photo sources as cards, chosen by checkbox; several Sources play the photos of all of them. **New Photo source** opens the [Photo source editor](#sources-add-and-manage-a-source) and brings you back with it chosen. Under them the Fit board: how the chosen Sources' photos fit the chosen Frames. | none: at least one |
| 3b Media per frame | Hand-picked only: one chooser per frame. | none: required per frame |
| 4 Playback | **Each photo shows for** (seconds); the Crop limit (unset follows Settings › Photo fit) with the Fit board answering it as you drag; under Advanced, **Keep repeating**. | 30 s; Keep repeating on |
| 5 Review | **Scene name** first; under Advanced, its **Id** (derived from the name); every answer grouped by step, one **Change** per step; the compact Fit board, with **Raise the crop limit to N %** for a Frame nothing fits. Then **Save Scene**. | — |

- **Source readiness.** Photos and Review show each chosen Source with its check state in the [media pipeline's](#the-media-pipeline) words, **Check now** (with the same receipt as on Show now), **Remove** on Photos, and its readiness: "Still being read: what is found so far plays." while a check runs, or "This Source has no photos." when its pool is empty. **Manage in Sources** opens the Source list, and the Scene draft stays in this tab for when you return. Live Scenes can be saved while a Source is not ready; saving does not guarantee a panel has usable content. Every Frame of the Scene gets the same Sources, in the order chosen. Hand-picked Scenes still require that each choice is in its Source's pool and compatible at save time.
- **Frames.** A legacy frame id containing `:` (or longer than 96 characters) is listed with the reason no Scene can target it, and cannot be ticked. A frame you ticked that is deleted while you draft is dropped and announced on whichever step shows ("lobby-left was deleted and removed from this Scene.").
- **Media per frame.** Each chooser lists **only media compatible with that frame**: Central hard-filters the candidates by the Frame's output, the shape and pixels of its Position box on its screen (`GET /v1/operator/sources/{ref}/candidates?frame_id=`), so an incompatible item cannot be chosen; for a frame whose screen size is not known Central answers `frame_size_unknown` and nothing can be chosen. While they load it reads "Loading compatible media…"; a frame with none is a problem routed to Frames; a failed read offers Retry. **Reload compatible media** rereads a successful list, for example after a check or when another operator changes the Source. Each choice is labelled with its kind, size, capture time and what Central would do with it on that frame, for example "Photo 108×192 · dated 3 Mar 2025 14:02 · ready" (or "preparing", "failed to prepare", "no compatible version"); "(2)" is added only when two labels would otherwise read the same. A chosen item that is no longer among a frame's candidates is dropped from the draft, whichever step shows.
- **Save** stores the Scene and every per-frame choice in **one request** (`PUT /v1/operator/scenes/{id}`, or `…/authored` for a hand-picked Scene); Central re-checks pool membership and compatibility. The flow returns to the cards with "Saved Scene X." and offers **Show now** and **Schedule it**.

**Keep repeating** (until the Program's window ends) is **on by default** for new Scenes (slice 3 Question 1, pending owner confirmation):
- **On.** In a Program, the Run keeps cycling until the window ends, then stops at the end of the cycle running at that moment, so it can **overrun the window by up to one cycle**. Shown without a Program, it plays until you finish or stop it.
- **Off.** The Run plays **one cycle, then ends**: a 30 s Scene in an 18:00–20:00 Program ends at 18:00:30. Its Run card reads "plays one 30 s cycle, then ends". Scenes saved by earlier console versions were always saved this way.

Playback also holds the Scene settings Central already played but the console could not reach ([roadmap 1x](roadmap.md#1x-expose-what-already-exists)). Each row shows its default and offers **Reset** once changed; the flow's Save applies them like every other Scene value:

| Setting | Default | What Central plays |
|---|---|---|
| **Transition**: Cross-fade or Fade out and in | Cross-fade | How one photo gives way to the next, on every Frame of the Scene (the Scene's `transition`). **Cross-fade**: the next photo appears over the current one, which stays at full until the next is fully in, so each photo shows alone for the fade's seconds less. **Fade out and in**: each photo fades out over half the fade and the next fades in over the other half, through black or what plays beneath. Central plans both ([execution contract](execution-contract.md#a-scenes-transition-when-a-photo-starts-to-show)). Scenes saved before the cross-fade delivery became Cross-fade at their seconds; a Scene playing then keeps its old fade until it next starts. |
| **Fade between photos** (0–5 s) | 1.5 s for a new Scene | The Transition's seconds; Off is a cut. It must leave 5 s of each photo without a fade (at most **Each photo shows for** less 5 s), so a Pi never holds more than two photos per screen while it gets the next one ready; Central refuses a longer one. |
| **How it ends**: Stops, Black or Fades out, with **Ending length** (0.5–10 s) | Stops; 3 s once chosen | The Scene's outro after a Finish or its Program's end: **Black** is opaque black covering the Frames for the length; **Fades out**: one more photo enters by the Transition (a cross-fade dissolves it in over the last photo before the ending starts; fade out and in brings it up over half the fade, so the length must be at least half the fade), then fades out over the rest of the length to reveal what plays beneath. Either ending keeps nothing after it (`after_end: keep_nothing`): the Frame is then black, never this Scene's kept photo again, during an outage too. When another Scene plays beneath, the ending gets out of its way instead: that Scene takes over, its own kept photo included ([what a Frame keeps](execution-contract.md#what-a-frame-keeps)). |
| **Keep the last photo up** (Advanced) | On | When nothing new can play on a Frame, even after the Scene stops, it keeps its last photo instead of going dark (`after_end: keep_this_photo`); when nothing else plays on the Frame after the Scene, Central plans its last cycle with no fade-out, so the kept photo never dips to black and snaps back. While another Scene plays beneath it, the photo is that Scene's to keep: when this Scene ends, the one beneath takes over, its own kept photo included. Central owns these rules and the Player applies them ([what a Frame keeps](execution-contract.md#what-a-frame-keeps)). |
| **Keep these Frames together** (Advanced) | Off | While the Scene plays, Central turns away other Scenes that need any of its Frames, and does not start it while something more important covers them (`protect_frames`). |

### Viewing and editing a Scene

Each Scene card, `Scene X`, shows the first photos of what feeds it, its Photo sources (or how many photos were picked by hand), its Frames by name, how often the photo changes, the Schedules that use it, and a **Playing** chip while it plays. Its actions are **Edit** and **Show now**; **Schedule it** and **Delete Scene** are in its **More** menu. Saved revision numbers are used by Central to protect concurrent work, but are not shown on Scene cards.

**Delete Scene** confirms removal from future choices. It does not stop a Run or erase completed Run history. Central refuses deletion while a Program refers to the Scene, a live Run or queued activation has captured it, or another stored Scene embeds it. The refusal names the blockers; remove or edit those references first. The console checks that the Scene has not changed since its card was loaded. If the Scene being edited has unsaved changes, the confirmation says they will be discarded; a successful deletion closes that draft.

**Edit** is offered only when the console can save the Scene back **without losing anything**. A Scene written through the API with features the flow cannot author (child Scenes, opacity, settings that differ per Frame, values the sliders cannot show exactly, and similar) reads "Edit unavailable: Uses features the console can't edit yet (child Scenes, see-through photos, different settings per Frame, or values outside its ranges)." instead; change that Scene through the API, since a save from the flow would silently drop those features.

To edit:
1. Press **Edit**. The flow opens at **Review** (`#/scenes/<id>/edit/review`), filled from the saved Scene: "Editing `evening`. Its name stays the same." To use a different name, make a new Scene. Back from Review goes to Playback.
2. Use **Change** for any answer. For a hand-picked Scene, each frame's stored item is pre-selected while it is still in the Source; a frame whose item left the Source has no choice, so pick again.
3. Press **Replace Scene**, then **Confirm replace** in the dialog; or press **Save and apply now** (in Review's Apply now bar), then **Confirm save and apply now**, to change what plays the Scene at once.

**Stale: Reload.** When a refresh shows that someone saved the Scene since you opened the edit, Review reads "This Scene changed since you opened it. Reload it to review the latest saved Scene; Replace waits until you do." and Replace is disabled. **Reload** refills the draft from storage and names what changed ("Reloaded the latest saved Scene. Changed: Frames."), adding when it replaced your unsaved changes.

**What Replace changes.** It saves the new Scene definition for future starts. **Runs already going keep what they started with**, and so do activations already queued: each captured its Scene when Central admitted or queued it. Programs that start later, and new activations, use the saved changes; the Default Scene restarts on them at once. Replace does not touch Programs, Sources or other Scenes. When a Schedule or a Show now still plays the earlier version, the Scenes list says which ("Still playing the earlier version of Scene evening: Schedule Evenings. Save and apply now changes it at once.") with **Save and apply now**.

**What Save and apply now changes.** It saves the Scene and, in the same request (`POST /v1/operator/scenes/{id}/apply-now`, or `…/authored/apply-now`), starts each Run playing an earlier version afresh on the saved one at once: the new Run is drawn over the old with the Scene's fade, then the old finishes beneath it. A new first photo shows, its order continuing from what was shown. A Schedule's Run keeps its window's end; a Show now keeps its end too (its start plus the Scene's length, if it has one). Queued activations take the saved version. If the new Run is refused (another Scene protects the Frames), the old one keeps playing and the list names it ("Scene evening saved, but not applied everywhere: …"). Pressing it again, or on an unchanged Scene, replaces only what still plays an earlier version.

| The dialog ends | Means | What to do |
|---|---|---|
| "Scene evening saved." | Stored. | Nothing, unless the list names what still plays the earlier version: **Save and apply now** there changes it. |
| "Scene evening saved and applied now." | Stored, and what played the earlier version now plays this one. | Nothing. |
| "Scene evening saved, but not applied everywhere." | Stored; a Scene that keeps its Frames refused the new version where it plays, so the list names what still plays the earlier one. | Press **Save and apply now** again once that Scene ends, or leave it: the next start uses the saved version. |
| "This Scene was changed since you opened it; nothing was replaced. Review now offers Reload." | Someone replaced this Scene between two refreshes. Central refused yours (409 `changed`), so their version stands. | Close; focus moves to **Reload**. Reload, then redo your change if it still applies. |
| "Not replaced. That item is no longer in the Source; choose again." | A chosen item left the Source's pool. The choosers reload. | Pick again and Replace. |
| "Not replaced. Fade between photos must leave 5 s of each photo without a fade." | Central refused the fade as too long for each photo (422 `transition_too_long`). The editor says so before saving, so this is rare. | Shorten the fade or lengthen each photo, then Replace. |
| "Central did not answer. Check this after the next refresh." | Central answered with a server error, so the save may or may not have been stored. | After the next refresh, review the Scene card and its saved answers. An identical retry is safe if the outcome is still unclear. |

Pressing Replace again with exactly the same Scene after an outcome you did not see is safe: Central accepts an identical save of the stored revision.

### Schedule: a repeating Schedule step by step

A Schedule (Central's and the API's **Program**) plays one Scene every week on its days, from its start to its end, at a named priority (`POST /v1/operator/programs`, `PUT …/{id}` to save, `POST …/{id}/apply-now`, `DELETE …/{id}?revision=`). Its windows are worked out by Central on the house clock (Settings › House), never by the browser ([module-runtime](module-runtime.md), [0021](decisions/0021-power-timetable-and-repeating-schedules.md)). The Schedule page (`#/schedule`) shows the week, then the Schedules as cards, then the Default Scene and Night off. **New Schedule**, or **Schedule it** on a Scene's card or after saving a Scene, opens the flow (`#/schedule/new/<step>`):

| Step | Asks | Default |
|---|---|---|
| 1 Scene | **Scene** | the Scene you last saved or picked |
| 2 When | **Days**, **Starts** and **Ends**, each a clock time or sunrise or sunset plus or minus minutes; an end at or before the start is the next day, shown as "(ends next day)" | every day; none: required |
| 3 Review | Every answer with Change; the **Schedule name**; **Priority** (Normal, Special event, Always wins) | Normal |

- **The Default Scene** (the week page) plays wherever no Schedule does, beneath every one; Nothing leaves those Frames with their last photo. It never protects its Frames.
- **Saving a change applies from the next window**: a window playing now keeps its end, and the card names it until it ends, then the new rule's next window. **Save and apply now** finishes the window playing now and plays the new rule's window at once. A Schedule made during one of its own windows plays at once, for the rest of that window (owner, 2026-10-12: "Start right away, for the rest of tonight's window"); a window of a saved rule that started before the save does not play, and the week draws it dashed and says so in its name.
- **A handed-over Scene never replaces your changes.** Pressing Schedule it for another Scene while a draft holds changes keeps the draft and offers "Schedule Scene X instead".
- **Removing** a Schedule whose window is playing asks first: its Scene finishes at the end of its current cycle, after any outro, and no later window plays. The card says whether Central accepted, refused or gave no answer; after a refusal or no answer, check the card before retrying.
- **Edits are compared** with the Schedule you opened: a change made elsewhere since is refused ("changed since you opened it"), and the flow offers Reload.

### Reading a Schedule's card

Each card names the Schedule, its Scene, its days and times, the window playing now or the next one (Central's, on the house clock), its priority and a state. "Playing" (ok), "Refused" (alarm: a protected Scene on one of its Frames kept the window out; the card names it) and "No window" (to-do: none in the coming week, as a sunrise time on days without one) carry a chip. Why is this playing on the Frame page names the Schedule on top and what it beat. If Central was down during a window, it catches up when it is back: the card reads the window as played even though the wall showed nothing, because it describes Central's plan, never what the panels showed.

### Sources: add and manage a Source

The page opens with: "A Photo source asks Immich for photos: albums, people, a place, dates, favourites and tags, minus what you leave out. Hearth never uploads, edits or deletes anything there." A Photo source is **a saved question to Immich** with a plain name (for example, `holiday`): never a downloaded album and never something a Player browses or opens. Its answer, the **pool**, updates by itself ([how a check works](module-media.md#live-discovery-pagination-and-metadata)). Sources lists each Source with its [check](#the-media-pipeline), what it includes in one line ("Anna and Ben · last 3 years · no screenshots"), **Check now**, **Edit** and **Delete**. Central manages internal Source revisions; the console does not ask you to number them.

**New Source** and **Edit** both open the **Photo source editor**. Every change is checked by Immich straight away: the editor keeps an unsaved **draft** whose check really runs, so the pool beside the form fills page by page as Immich is read, before you save. Name it and **Save Source** (or **Save changes** when editing) at any time, even mid-check; the saved Source keeps the pool found so far. An unsaved draft is removed after a day.

| Part | Asks | Default |
|---|---|---|
| Photo library | Which Immich (#14). Hidden when there is only one; choosing another starts the query again. | the only one |
| **Include** | Albums (#15) and people (#16): "All of these must be in the photo", with "For any of them, add another Source to the Scene" (#17). A place (#18): city, state and country chosen together. Dates (#19, #20): **Any time**, **Between** two dates (in this browser's time zone), or **In the last** N years and months (counted back from each check on the house calendar, Settings › House). **Favourites only** (#22). Tags (#23): every chosen tag, each including its nested tags. Media types (#25): **Photos**, **Live photos**, **Videos** (at least one). **Include partners' photos** (#32). | everything in the library; all three media types; partners off |
| **Exclude** | **Leave out albums** (#26), **Leave out people** (#27), **Leave out tags** (#28), **Leave out screenshots** (#31) | none; screenshots left out |
| The fixed line | "Archived, hidden and locked photos are never included" (#29, #30): not a switch | — |
| Name | **Name**: what Scenes and Show now call this Source (like `holiday`) | none: required to save |

- **The pool beside the form** shows the check as the [media pipeline](#the-media-pipeline) words it, the counts by outcome, and the photos in the pool as thumbnails, newest first, 60 at a time with **Show more**. The thumbnails are Immich's own, edits included, fetched by the media worker; the browser never talks to Immich. Changing the query starts its pool again from the top (a query you had before reuses what was found for it).
- **Pickers.** Albums, people, places and tags are searched by name from lists the media worker reads from Immich with each connection check (every 15 minutes). Something made in Immich a moment ago may need up to 15 minutes, or **Check now** on Settings › Photo library, to appear.
- **"Any of them".** Several albums, people or tags in one Source mean all of them, as Immich searches. For photos of Anna *or* Ben, make one Source for each and put both on the Scene (Scene editor › Photos).
- **Screenshots** are files whose name contains "screenshot", and PNGs with no camera model (the editor's hint says "camera maker"; Immich can only be asked for a missing model). A scanned PNG with no camera details is therefore left out too; turn Screenshots off for a Source that needs one.
- **Save** makes the Source (or its next revision, keeping its name) and returns to the list with "Saved Source holiday.". Scenes that use the Source move to the new revision for future Runs; already admitted Runs keep their prior selection.
- **Check now** on a saved Source asks for a check at once and shows "Check requested. Photos keep playing while Hearth reads Immich." until Central serves the new check.
- **Delete** asks for confirmation ("Delete Source holiday?", "Hearth stops using Source holiday. Nothing in Immich changes.", **Confirm delete**) and removes the Source from new selections. If a Scene still uses it, the delete is refused: "Used by Scenes evening, morning. Edit them to choose another Source first."
- **From a Scene.** **New Source…** on the Scene editor's Photos step opens this editor for your Scene; Save returns there with the new Source chosen.

There is deliberately **no** "open in Immich" link and no key field in the editor: the key lives only on the connection ([connecting Immich](#connecting-immich)). On this day (#21) waits for delivery 5a's Order; a minimum rating (#24) and skipping blurry photos and duplicates (#33) are deferred.

## Tests and local development

Install the free `uv` Python package manager, then:

```sh
uv sync --frozen
export PHOTO_WALL_SUBJECT_MODEL="$(python3 scripts/subject_model.py fetch --dest <dir>)"
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check .
python3 scripts/check_docs.py
```

The subject model (`media/subject_model.env`, [key content](module-media-worker.md#key-content)) is a required dependency: the key-content tests and every test that boots a real `python -m media.worker` fail, never skip, without `PHOTO_WALL_SUBJECT_MODEL`. The fetch downloads the pinned 4.6 MB file once into `<dir>` (put it on a roomy volume), refuses it unless its SHA-256 is the pin's, and prints its path; CI's `unit`, `db` and `photo-sources` legs fetch it the same way (`.github/actions/subject-model`, cached by the pin).

The portable command reports PostgreSQL integration tests as **skipped** unless `PHOTO_WALL_TEST_DATABASE_URL` is set. To run all tests, start the disposable test database and run the suite through the wrapper:

```sh
docker compose -f tests/integration/compose.test-database.yml up -d --wait
.venv/bin/python scripts/test_local.py -q -n auto
```

The [test database](../tests/integration/compose.test-database.yml) runs the deployment's pinned PostgreSQL image on loopback port 54330 (`PHOTO_WALL_TEST_DB_PORT` overrides it), in tmpfs with every durability setting off; it holds only throwaway databases and a fixed test-only credential, and `docker compose -f tests/integration/compose.test-database.yml down` discards it. The wrapper points `PHOTO_WALL_TEST_DATABASE_URL` at it unless that variable is already set; any server where the user may `CREATE DATABASE` serves. Keep it away from deployment data. A [template database](../tests/support/database.py) holding every migration is built once per migration set, under a name derived from the migrations and their runner, and each database test runs in its own clone (`pw_t_*`), dropped after the test; a later run drops clones a crashed run left behind once they are an hour old. Nothing touches a deployment database.

**Test tiers.** `tests/conftest.py` gives every test exactly one tier: `browser` for `tests/browser/`, `db` for any test whose fixtures reach the database (all of them build on `database_provisioner`), and unit for the rest. Select a tier with `-m db`, `-m "not db and not browser"`, or the `tests/browser` path, and parallelize with `-n` ([pytest-xdist](https://pytest-xdist.readthedocs.io/)); `-m db` needs `--dist loadgroup`, which keeps a module sharing one `module_registry` on one worker. Two rules keep a tier from silently losing tests:

- With `PHOTO_WALL_TEST_REQUIRE_DATABASE=1`, a test that reaches a database fixture without `PHOTO_WALL_TEST_DATABASE_URL` fails instead of skipping. Every CI job sets it, so a database test that escaped the `db` tier fails the unit job.
- Under `CI`, a skip whose reason no entry of `CI_SKIP_ALLOWLIST` (tests/conftest.py) owns fails the run. Each entry names a capability that the CI job running the test deliberately lacks (FFmpeg, root, `dtc`, a locally built image, a fork's missing token, the opt-in dpkg-deb build). Add one only with that justification.

A browser test that hangs fails by its name instead of stalling its leg: one still running after `TEST_SECONDS` (tests/browser/hang_guard.py) writes where the test itself waits, the last steps Playwright took in the browser, then every thread's stack, to stderr and ends its process, and xdist reports `worker 'gwN' crashed while running '<test>'` and replaces the worker. Read the dumped stacks for the wait that never ended. The other tiers have no per-test limit, only their job's timeout.

A test that observes a lock wait counts only its own database's waiters through `support.database.waiting_backends`; `pg_locks` is cluster-wide, so an unscoped count also sees other workers' tests. `tests/test_lock_observation_scope.py` refuses unscoped queries of `pg_locks` or `pg_stat_activity`.

CI runs the [checks](../.github/workflows/checks.yml) as parallel jobs: `static` (ruff, import contracts, documentation links), `unit` and `db` (four xdist workers each), `browser` (below), `image-smoke` (builds the central and media worker images, starts Compose and checks central HTTP health, the served console, and that the worker reached the hub and created WALL, which also proves the image's subject model loads: the worker stops at boot without it), `node-bus` and `bus-fence` ([the Node bus](#the-node-bus-and-centrals-hub)), and `linux-media`, which runs all preparation tests inside the pinned Linux worker image, so missing host FFmpeg cannot silently remove that gate. Each tier job's timeout is about twice its expected time and it prints its 25 slowest test phases. The named photo-source tests against one real Immich (the `photo-sources` job, [Immich fixture](module-immich-fixture.md#the-photo-source-content-set)) and the two fault segments of the two-Player/three-Output wall scenario run as three parallel jobs of the [software e2e](../.github/workflows/software-e2e.yml) (see the [wall demo](module-wall-demo.md)); the `db` job leaves the `immich` tests to it. Passing CI does not establish physical Pi/PXE, rendering or visible timing.

Every pull request runs its suites. The push to `main` that merges it does not run them again when the pull request's newest run tested exactly the merged tree: the `plan` job's summary then reads "Reused from <run>: …", and only the release builds (`node-components`, `base-image`) and the publishing jobs run. When `main` moved before the merge, the merge runs every suite as before ([the reuse rule](module-appliance-ci.md#shared-service-and-test-dependencies)). Re-running a failed leg on the pull request is therefore also the merge's verdict.

All CI worker builds reuse the architecture-matched native media base through
the [shared dependency workflow](module-appliance-ci.md#shared-service-and-test-dependencies).
Application edits do not permit a missing OS dependency to be rebuilt. To
prepare an unchanged missing definition explicitly, dispatch `service-base.yml`
with its architecture and `prepare_base=true`. Fork runs require the definition to have
been published by a trusted run. Ordinary local Compose builds retain their
explicit cold native target.

The real-browser walkthroughs of the [binding and calibration](../tests/browser/test_operator_binding_browser.py) and [showrunner content](../tests/browser/test_operator_showrunner_browser.py) surfaces drive the production React operator console (served at `/`, aliased at `/console`) and its HTTP API against their own disposable PostgreSQL databases. The shell, the look and each step flow have their own walkthroughs (`tests/browser/test_console_*_browser.py`, `test_scene_flow_browser.py`, `test_source_flow_browser.py`, `test_schedule_flow_browser.py`, `test_show_now_browser.py`), built on the task-level helpers in `tests/browser/console_tasks.py`. The console's pure modules run under Node in ordinary pytest (`tests/test_console_flow.py`, `test_console_schedule_flow.py`, `test_console_show_now.py`); without Node they skip on a developer machine but fail under `CI` or `PHOTO_WALL_BROWSER_TESTS` (the route round trip in `test_console_routes_r4.py` only skips). Install the locked development dependencies and their matching Chromium build, then run:

```sh
uv sync --frozen
.venv/bin/python -m playwright install chromium
PHOTO_WALL_BROWSER_TESTS=1 .venv/bin/python scripts/test_local.py -q tests/browser -n 4 \
  --browser chromium --tracing retain-on-failure --output artifacts/operator-browser
```

Pass `tests/browser` as the path even under `-n`: its conftest gathers the evidence report from every worker's test reports in the process that writes it, and that process loads the conftest only for a path argument.

CI runs these checks in the official Playwright Python 1.62.0 Noble container,
pinned by digest in `checks.yml`. That image already contains Chromium and its
Linux dependencies, so CI does not run a browser APT installation. A separate
container environment installs the repository's frozen Python dependencies and
connects to the job's disposable test database; CI requires the report to say
`passed`. Reports and failure traces are
written to the existing artifact directory. Ordinary test runs skip browser
checks unless opted in. Playwright 1.62.0 and pytest-playwright 0.9.0 are pinned
in the development dependency group and `uv.lock`; neither enters production
services or the Player package. Update the image and locked Playwright version
together so the browser binaries match. See the official
[container contract](https://playwright.dev/python/docs/docker) and
[pytest runner](https://playwright.dev/python/docs/intro).

The registry walkthrough proves rejected/accepted authentication, reconnection after a rejected token, rejection of delayed failures from an earlier login attempt even when the same token is reused, two-Player/three-Output inventory, Frame creation/binding, calibration preview/revert/commit, stale-tab conflict recovery, replacement/retirement, and persistence through a fresh server/connection pool. It checks preview expiry using controlled time. The content walkthrough creates a Source, saves live and per-Frame authored Scenes, checks compatible prepared-photo choices and current selection guidance, schedules and removes Programs using the browser's local time zone, and starts, ignores, queues, naturally finishes, and cancels Runs. Definitions, Programs, and Run history survive a fresh server/connection pool.

All operator mutations use browser controls, and every page rejects uncaught JavaScript errors. The fixtures supply simulated equipment and generated public JPEGs through the photo library store's worker side (pool check steps written as the worker would), acquisition-request, and publication transactions with an explicitly synthetic recipe and preparation metadata. Elapsed time advances through the production Runtime owner; natural finish waits for the current cycle boundary. The server binds an ephemeral loopback port, preserving the separate full demo's network isolation. These checks qualify operator controls and persistence. They do not run an upstream adapter, conversion worker, background scheduler, Player, or renderer, and do not qualify scheduled playback, PXE, or physical output. Run browser checks separately from the ordinary suite: synchronous Playwright owns an event loop for its session, while ordinary Player integration tests create their own loops.

The bounded schema-2 `operator-browser.json` report records named assertions, pass/failure status, browser version, PostgreSQL/fixture scope, generated-media and controlled-time inputs, checkout revision, dirty state, and GitHub event/SHA. CI always uploads available reports and retains traces only for failed tests. Pull-request runs identify the synthetic merge checkout. A dirty local run is diagnostic evidence, not final committed-revision acceptance. Reports and failure traces contain only the disposable fixture's public test token and synthetic records; keep unrelated deployment data out of the fixture.

## Deploying the render planes release

The release of [0029](decisions/0029-render-planes.md) (pull request #115) converts every stored Position to a rectangle in place (migration 102) and changes the display line's documents (schema 9, with the turn). In order:

1. **Take a `pg_dump` of Central's database.** Migration 102 keeps no Cover or Corners body, and the code before it reads nothing else, so reverting the merge and redeploying cannot bring the old Positions back: restoring the dump can.
2. **Deploy Central** through the usual pull request to the deployment repository.
3. **Apply the Pi release at once** (Releases, **Update the wall**). Until a Pi runs it, its Display Host refuses every Output document (an unknown field, `turn`), so power, Night off and picture changes do not reach it, and its Player refuses plans whose bindings carry a rectangle: its screens keep what they show.
4. Open each Frame's Position tab. A Frame whose conversion was exact (upright, its screen's size known from its Pi or its display's EDID report) stays ready; any other shows its Position to check: press **Done** once it looks right.

## Deploying the frame box release

The release of [0030](decisions/0030-frame-box.md) makes the Position a box (left, top, width and height) and removes the Frame profile and the wall placement's width and height. Migrations 103 to 108 run at Central's start: 103 adds the Display's size (`displays.width_mm`, `height_mm`), 104 converts every stored Position to a box (Frames, Position history, both copies in Position trials, Players' last configurations and plan offers; trials in flight end), 105 adds **Shows videos** (`frames.video`, from the profile's), 106 moves stored bindings to the Display's size (`display_mm`), 107 drops the Position history's profile columns and 108 drops `frames.profile`, `width_mm` and `height_mm`. In order:

1. **Take a `pg_dump` of Central's database.** Migrations 104 and 108 rewrite and drop in place, and the code before them reads only rectangles and profiles, so reverting the merge and redeploying cannot bring them back: restoring the dump can.
2. **Deploy Central** through the usual pull request to the deployment repository.
3. **Apply the Pi release at once** (Releases, **Update the wall**). Until a Pi runs it, it and Central disagree on the display line's schema (10 carries the Display's size) and on the binding (a box and `display_mm`, no profile): its Player refuses every plan Central sends, so its screens keep what they show. Releases do not follow by themselves.
4. Open each Frame's Hardware tab: once its Pi runs the release, the Display's **Size** reads from its EDID (the Samsung QN43Q8F: 95 × 54 cm). Until then the Frame gets only even room light and counts as large for video. The Frame's physical size now comes from that stated size, no longer from the profile's diagonal: a Frame whose profile said another size than its Display states changes its lights (close lights are placed in millimetres from its centre), its mat shadow's depth relative to the picture, its size on the wall plan and whether low-resolution videos are chosen for it (the large-Frame rule). Production's Frame goes from 24 in to the QN43Q8F's 43 in: re-check its **Lighting** tab, and expect videos under the large-Frame rows (1,080 by default) to stop playing there.
5. Open each Frame's Position tab. A Frame whose screen size was known (from its Pi's report or its display's preferred mode) converted to exactly the pixels it drew and stays ready; a Frame whose rectangle ran off its screen was clipped onto it, and one with no known screen became the whole screen: both show their Position to check; press **Done** once it looks right. A draft made before the deploy is refused as stale: Revert and adjust again.

## Deploying the write-load release

The release of [0033](decisions/0033-central-write-load.md) stops the pool check rewriting unchanged rows (migration 112) and keeps node records a week (migration 113). Both run at Central's start, in one transaction:

1. **Take a `pg_dump` of Central's database** if the node records matter: migration 113 truncates the node tables in place and keeps only what Central reads now (unfinished work, every Output loss and event, each Output's newest 128 exchanges, each device generation's current link, the newest 8 samples per producer of a current or previous boot). It frees about 4.5 GB at once.
2. **Deploy Central** through the usual pull request to the deployment repository. 113 waits up to 9 s for the tables it empties; if a write holds them longer, Central's start fails with nothing changed and the pod tries again. While it holds them, a Pi's posts are answered 503 `lock_busy` and retried. Its copies read whole node tables, which were never timed on the deployment's disk; they may take up to 300 s (the migration's own statement timeout, in place of Central's 10 s), and Central serves nothing until they finish.
   - **If Central's log repeats `canceling statement due to statement timeout` at migration 113**, the start rolls back whole (112 and 113 together, nothing changed) and every restart repeats it: Central is down. Revert the deploy pull request, so the previous release starts on the unchanged schema, then time 113's copy statements on the replica (`EXPLAIN (ANALYZE, BUFFERS)`, read-only) and raise its `statement_timeout` in a new pull request before deploying again (113 was never applied, so it may still change).
3. **Watch `/healthz`**: `node-retention` and `retention` read `ok`. The first hours drain the queue's backlog of finished media jobs (about 20,000 an hour); after that each node table commits a trim about twice an hour.

## Deploying the schema consolidation release

The release of [0034](decisions/0034-central-schema-consolidation.md) (pull request #156) is deployed Central first, then each Pi rebooted once by hand ([0034, Deploying it](decisions/0034-central-schema-consolidation.md#deploying-it)): its releases name no manager root, which the Central before it cannot ingest, and the software before it has no bus reboot.

1. **Take a `pg_dump` of Central's database.** Migrations 116 to 129 merge and drop tables in place, and 129 forgets every stored release, deployment and boot offer; only the dump brings them back.
2. **Check what the deployment repository's boot-tree stager stages** before deploying: it must stage the boot tree (`photo-wall-boot-<revision>.tar.gz`) of this release in the same deploy as Central. Stage 1 parses a boot offer strictly, so an old `initrd.img` refuses the new offers and a new one the old.
3. **Deploy Central** stop-then-start (Kubernetes `Recreate`: every old pod stops before the new one starts) through the usual pull request to the deployment repository. Migrations 116 to 129 run at its start in one transaction, with no statement time limit (a migration run is not a request: `central/db.py` `MIGRATION_LOCK_TIMEOUT`); on a local copy at production's size (86,567 bus records) they took 7 s, more on the deployment's disk. Central is down about a minute.
4. **Wait for the release to be ready** on the Releases page (Central's release sync ingests it and fetches its files). Every Pi now has no version and is offered the newest ready stable release at its next boot.
5. **Reboot each Pi once over SSH** (`sudo systemctl reboot`; the Pi's name and key are in [Reaching a Node over SSH](#reaching-a-node-over-ssh)). Software from before this release has no bus reboot, so neither Install nor the console's reboot reaches it. It boots this release and appears on the bus; from then on Install and the console's reboot reach it. Check its Hardware page: host line live, its version this release.
6. **Measure the write load** on the primary, read-only, as [0034](decisions/0034-central-schema-consolidation.md#one-fix-per-class) estimates it (about 25 to 35 row writes and 60 to 100 flush-taking transactions a minute): take `pg_stat_user_tables` (`n_tup_ins + n_tup_upd + n_tup_del` per table) and `pg_stat_database.xact_commit` twice, five minutes apart, and attribute the transactions holding an id by sampling `SELECT application_name, count(*) FROM pg_stat_activity WHERE backend_xid IS NOT NULL GROUP BY 1` once a second for a minute: every pool names its source (`central/db.py` `PoolName`).

**The window.** Between steps 3 and 5 a Pi still on the old release keeps its last plan while its programs call routes this Central no longer serves: it may show its last picture or go dark until its reboot (not verified). Calibration mode reads `not_admitted` until each Pi's next boot. Every older tag shows on the Releases page as one Central cannot ingest.

**If the order breaks:**

- **Central's start fails at a migration.** The migrations run in one transaction, so nothing changed: revert the deploy pull request, so the previous release starts on the unchanged schema, and fix forward before deploying again. The Pis are untouched.
- **A Pi rebooted before the release was ready** (by itself or by hand) is refused a boot offer, and stage 1 retries; it boots the release once it is ready. Nothing to do but wait.
- **The boot tree was not restaged** (an old `initrd.img` with the new Central, or the other way round): each boot offer is refused by stage 1, and the Pi retries without booting. Stage this release's boot tree, then reboot the Pi.
- **An old pod ran beside the new one** (a rolling deploy): its SQL fails against the merged tables. Stop it; the new pod is unaffected.
- **A Pi cannot be reached over SSH:** power-cycle it. Its next boot takes this release.
- **After step 3 there is no going back:** a rollback is a forward fix. Restoring the step-1 dump also needs the previous release's Central and boot tree, and the Pis rebooted again.


## Recovery

```sh
docker compose restart central worker
docker compose logs --tail 100 central worker database
docker compose up -d --build --wait
```

Restart preserves the database volume. `docker compose down` stops this deployment without removing the volume. Back up PostgreSQL using `pg_dump` before migration or deployment changes; restoring production backups has not yet been qualified. Never use `down --volumes` on a deployment whose registry must be retained.

If an Output moves, bind the destination persistent Frame. Returning recognized equipment automatically receives its centrally stored binding after fresh enrollment. For replacement equipment, explicitly unbind the Frame from the old equipment Output and bind the new registered Output ([retire, replace, and revoke](#retire-replace-and-revoke)); observations alone never transfer operator intent. Frame geometry survives, generation increases, and playback requires revalidated calibration. Starting or reconnecting a Player rotates session credentials/authority without creating another Frame or changing desired geometry.

Preview carries a 30-second expiry and both proposed/committed settings in current process memory so the Executor can revert during a running-process outage. Commit and revert use optimistic revision and binding-generation checks. A stale browser must refresh before retrying. Partitioned equipment respects the bounded plan lease and rejects obsolete work when it obtains fresh session authority. Cold reboot requires central time/release/enrollment/control/media connectivity. A surviving cache file can avoid a media request only after the new process validates it against the current assignment; it cannot restore authority.

The [real Immich fixture](module-immich-fixture.md), [full media-path demo](module-wall-demo.md), [Player package](module-player-package.md) and [Debian packaging module](module-debian-packaging.md), and [central release contract](module-appliance-release.md) provide commands and evidence boundaries. The [appliance builder/bootstrap](module-appliance-builder.md), [GitHub ARM image workflow](module-appliance-ci.md), and [headless image e2e gate](module-appliance-e2e.md) describe exact-artifact checks and their limits. Earlier signed image and hosted boot evidence remains useful for artifact identity and generic-VM behavior, but its durable-Player/local-update assumptions are superseded. Complete current-image native rendering, valid-cache reuse, corrupt-cache reacquisition, real automatic reboot/central rollback, and physical measurements remain pending until recorded against the final revision.


## Node control

The V2 node composition uses the same database, cache layout, dependency lock, and
content worker as Central. Deploy Central and its worker from the same revision
so both know migrations 053–054 and the sealed-environment job kind. Keep the
ordinary `PHOTO_WALL_DATABASE_URL` and `PHOTO_WALL_ADMIN_TOKEN` configuration in
its existing protected deployment settings. No token is placed in a command line.

Central always runs node control; there is no switch to turn it off and no
other factory. Run Central with its one factory (the image's own command):

```sh
uvicorn central.app:create_app --factory --host 0.0.0.0 --port 8000 --ws-max-size 16777216
```

Keep `--ws-max-size` at 16 MiB: a Node's bus leaf rides Central's WebSocket, and nats-server sends a connection's whole backlog as one frame ([the Node bus](#the-node-bus-and-centrals-hub)).

**Locks.** There is no fleet-wide lock: each device has its own fence ([coordination module](module-coordination.md)). A boot offer or a retirement takes it exclusively and waits for the device's open requests; one not granted within 5 s answers 503 `node_device_busy` with `Retry-After: 1`, and the Node retries. The operator's reboot takes it shared. The Wall-wide Coordination lock is unchanged and can still time out while the disk stalls. (Before [0034](decisions/0034-central-schema-consolidation.md) the Pi's old HTTP path also took these locks: its posts, the display exchange's Node lock, its app link and the reconciler; all are gone.)

**`lock_busy` 503s.** A request whose lock wait timed out answers 503 `{"error": "lock_busy"}` with `Retry-After: 1` on every operator and node route, never a raw 500 (2026-10-20: Central answered node requests with 500s for hours, 382 lock timeouts on `POST /v2/node/display`). Nodes retry on their own; the console's read retries at its next refresh. Each one logs who held the lock, once, on Central's log as a warning:

```text
lock_busy: a lock wait timed out; holders: pid=4711 application='photo-wall-web' transaction_seconds=5.1 state=active waiting_for=Lock:advisory blocked_by=[4702] query='SELECT pg_advisory_xact_lock(…)'; pid=4702 application='photo-wall-web' transaction_seconds=6.3 state=active waiting_for=None blocked_by=[] query='SELECT …'
```

The pid, application name, transaction age (on the database's clock at the read), state, what the holder itself waits for (`waiting_for`, with `blocked_by` the pids it waits on) and the first 200 characters of the query name each holder (several are joined by `; `). Central's own locks (Coordination, Runtime and the media lock) are listed whether or not anyone still waits for them, so a holder that is itself waiting points at the one that kept the line waiting: in the example, 4711 holds Coordination and waits for the media lock that 4702 holds. A read takes none of these locks ([coordination](module-coordination.md)), so a holder is always a transaction that writes; `none still held` means the holder had finished by the time it was read, and `lock_busy: could not read the lock holders` means that read failed (the 503 is sent either way). A few in a burst during a slow commit are expected (the holders show `query='COMMIT'` for seconds while the database's disk is slow); a steady stream with the same holder is a stuck transaction: find it with `SELECT * FROM pg_stat_activity WHERE pid = <pid>`. PostgreSQL's own `log_lock_waits` (every wait past `deadlock_timeout`) is server configuration, off in production and outside this repository: turning it on is an iac change.

**Upgrading to observations sent once (migration 114).** A Player reports an assignment's state once per change and numbers each report (`Observation.sequence`); Central writes each number once ([execution contract](execution-contract.md#what-a-frame-shows-its-crop-and-when-a-photo-is-on-screen), Shown history). Before it, a still photo was reported `presented` every half second, each a row in `execution_events` and a commit under the Coordination lock (2026-11-16: 553 rows in six minutes for one photo, while Central answered `lock_busy`). A Player built before it sends reports without a number: Central refuses them (422), the Player drops each and goes on playing, and its Frames' shown history is not recorded until the Pi runs the new release. Deploy Central, select the new release and reboot the Pis.

**Upgrading to readiness sent once and liveness heard (migration 115).** A Player sends readiness once per change and acknowledges a delivery once; Central's session socket pushes a state only when it changed; liveness is `player_contacts` ([execution contract](execution-contract.md#control-channel-semantics), "Sent and written only on a change"). Before it, an idle Pi made Central commit under the Coordination lock about six times a second. A Player built before it still posts readiness every half second (each a new number, so Central still writes each) and acknowledges every state (now answered without a write); it reads as heard through its polls. Deploy Central, select the new release and reboot the Pis; the console reads every Player as never heard for its first half second after Central starts on migration 115.

**Upgrading across lost grants (migration 095).** Readiness reports now carry `lost_grants`; a Player built before it is refused (422) by a Central after it, and the other way round. An older Player does not sit quietly through this: the 422 ends its control loop, so it drops its Central session, is marked retrying, and locates and reconnects again and again (`player/service.py`, the session loop), each cycle another Coordination transaction; no new cue starts. The window lasts until the Pi runs the new release: the release sync has ingested it, it is selected (Pis never follow a release on their own) and the Pi has rebooted. Deploy Central, select the new release and reboot every Pi at once.

The boot offer's audience is the product constant `photo-wall` (`NODE_AUDIENCE` in
`central/fleet/node_boot.py`), one Central per wall; no environment variable sets it.
Every Pi boots by the node path: the V1 boot offer
and the `photowall.node=v2` switch are gone ([0019](decisions/0019-debian-packaging-with-debhelper.md)),
so the command line needs no flag. Do not add `cgroup_enable=memory`: every release's
command line carries it, once, and it must stay. Boot trees staged from an earlier
release do not; restage them. Without the memory controller, which the Pi 5's device
tree turns off, the base still mounts its store but no memory limit is enforced, and
the console warns
([step 2](#player-provisioning-stage-the-netboot-bundle-and-read-its-console-0014)).
Node control serves immutable V2 boot offers and their files; everything else a Pi
says travels on its bus ([the Node bus](#the-node-bus-and-centrals-hub)). The operator's
word admits Reboot: there is no effect gate (owner answer G-A). `/healthz` remains
process/service health. A running HTTP server, a boot offer or a catalogued artifact is not
authenticated physical identity, verified downloaded bytes, or observed pixels.

Put a release on the wall from the console
([Releases](#releases-and-update-the-wall)). Under the hood, the release sync creates an
immutable deployment from each valid catalogued release; each Pi boots its own version. A
release names the base and, when selected, the Player app root; no other root (a release
naming a manager root, from before [0034](decisions/0034-central-schema-consolidation.md),
is refused). Environment sources feed the existing content worker. A missing byte artifact
is reported unavailable until the worker acquires and verifies it. An explicit no-app
deployment still boots the independent base. Every Node boots by the node path; there is
no other boot offer and no legacy manifest to fall back to.

For ambiguity, `GET /v1/operator/node/devices/{device_id}` serves the box's host line as
Central keeps it (`host`: the line's start, when Central recorded its birth and its newest
metrics or facts), its boot claims (each boot offer, issued or refused, "not proof the Player
booted") and its newest reboot (`reboot`, the person's or an Install's: its state, why it failed,
and its steps asked, accepted and online again, each with the time Central recorded it; `GET …/reboots`
answers the same). `read_at` is the database's clock, the clock those records were stamped by.
`POST …/reboots` (`{"command_id", "reason"}`) queues a `RebootPi` job the worker asks of the Node
over its bus link, once, naming the boot the Node states; the same command id again answers
`duplicate`, a new one while a reboot of the Node is queued (the operator's or Install's) answers
409 `node_reboot_outstanding`, and one for a Node Central does not hear answers 409
`node_not_heard`. Earlier reboots stay a week in `events` (kinds `reboot-asked` and `reboot`),
with no page. The latest boot of a box is its current boot; two Pis
claiming one serial flap visibly. This does not prove which physical Pi exists. The automated
node scenarios and their limits are listed in [validation](validation.md).


### Node storage: release images and memory lines

Each release root on a Node is a squashfs image in the image pool, mounted read-only by PID1 at its root directory; the design is in the [Player architecture](player-architecture.md#release-roots-as-images-e2c) and the memory lines in the [Player node domain model](player-node-domain-model.md#memory-classes-and-the-node-store-2026-10-03).

**Where things are on a Node.**

| Path | Holds |
|---|---|
| `/run/photo-wall-node-storage/root-images/<sha>.squashfs` | One image per staged root, root:root 0444 |
| `/run/photo-wall-node-storage/root-images/.cold-staging/` | The prepare step's downloads in flight (removed at the next prepare) |
| `/run/photo-wall-node-storage/app-roots/<sha>` | The mount points; the Player runs from `<sha>/rootfs` |

**Is a root mounted read-only?** Do not trust `findmnt` OPTIONS: a squashfs superblock always says `ro`, even under a writable mount. Read the mount's own line and its loop device:

```sh
grep ' /run/photo-wall-node-storage/app-roots/' /proc/self/mountinfo   # field 3 is maj:min, field 6 must contain ro, fstype squashfs
cat /sys/dev/block/<maj:min>/ro                                          # must be 1
cat /sys/dev/block/<maj:min>/loop/backing_file                           # must be .../root-images/<sha>.squashfs
systemctl list-units --type=mount | grep photo                         # the transient mount units
```

**Memory readings.** On the Node's page, Node › Details › Every reported value:

- `memory_peak:preparation` is the preparation slice's peak. Images are page cache charged to the slice that wrote them, so the peak includes reclaimable cache and sits near the images held plus the preparing process. It is not by itself a problem.
- `oom_kill:preparation` above 0 is the signal that the preparation line (864 MiB) is too low: the prepare step was killed. Report it with the release and the board's memory size.
- `memory_peak:app` and `oom_kill:app` cover the Player, whose file pages (its libraries, read from the image) now count against the app slice. Refaults show on the box, not in a metric: `cat /sys/fs/cgroup/photowallapp.slice/memory.events`, where rising `high` or `max` counts mean the Player's working set is pressing its line. These are clean file pages, so they slow the Player rather than kill it.

- `memory_peak:content` is the most memory the program behind a Pi's own show has used since the Pi started ([0063](decisions/0063-a-pi-keeps-a-show-of-its-own.md)). Its limit is 224 MiB (234,881,024). `oom_kill:content` above 0 means it reached that limit and was stopped; it starts again with the photos it had. Report both with the release.
- `memory_peak:media` and `oom_kill:media` are the same for the Node's media work ([0069](decisions/0069-media-work-anywhere.md)); its limit is 288 MiB. A kill there is one photo shown smaller, not a fault of the Node.
- `memory_peak:logs` and `oom_kill:logs` are the same for the log reader; its limit is 48 MiB.

**Where a Node's work goes.** `cpu_seconds:<part>` is the processor time a part has used since the Node started, and `gpu_seconds:<queue>` the GPU's. They only rise, so read them in Prometheus as a rate, which is the share of one core (a Pi 5 has four) or of the GPU:

```promql
rate(photo_wall_node_reading{reading=~"(cpu|gpu)_seconds:.*"}[15m])
```

`app` is the Player, `display` Weston (inside `base`), `content` the program behind a Pi's own show, `bus` the Node's bus, `hostcore` what measures this, and `all` the whole machine: what `all` has beyond the parts is the system's own (roughly: the kernel counts the two in different ways). Compare an hour of clips with an hour of Night off.

**Staging faults.** These appear as a prepare-step fault on the Node's page, in its Node section.

| Fault | Meaning | What to do |
|---|---|---|
| `environment_abi_mismatch` | The release was built for another base, graphics or plugin ABI than this Node measured; refused before any download or mount, and again at every launch | Select a release built for this base |
| `root_image_digest_mismatch` | The pool file's sha256 is not the release's; the file was unlinked | Retry; a repeat points at Central's cached bytes |
| `root_image_ownership` | A pool or incoming file is not a sealed regular file (owner, mode, link count or size); it was unlinked | Retry; a repeat is a defect |
| `root_image_missing` | The fetched file was not where the stager expected it | Retry; a repeat is a defect |
| `root_image_adopt_cross_device` | Moving the download into the pool would cross mounts (a unit's binds are wrong); nothing is copied | A base defect: report it with the release |
| `image_mount_failed` | PID1 refused the mount (no loop device, no squashfs support, a timeout) | Reboot once; a repeat is a kernel or base defect |
| `image_mount_not_visible` | PID1 mounted it but the stager's sandbox does not see it (mount propagation) | A base defect: report it |
| `image_mount_conflict` | Something else is mounted at the root directory (another image, another type, or a writable mount); it is never unmounted | Reboot; a repeat is a defect |
| `root_image_not_staged` | At launch, the root is not a read-only squashfs mount of its sealed pool image | Reboot; a repeat is a defect |
| `environment_reference_mismatch`, `environment_provenance_mismatch`, `environment_entrypoint_missing` and the other `environment_*` checks | The image is mounted but does not match the ref Central paired it with; the image and mount stay, and a corrected ref for the same digest stages without a download | Report it with the release: a Central or release fault |

A root is staged only at boot, by the prepare step; the pool is emptied at each reboot.

## Reaching a Node over SSH

Every Node's base OS runs Debian's OpenSSH server, so an agent or the operator on the LAN can read a Node's journal and units directly. It comes from rpi-image-gen's own `openssh-server` layer, enabled in the base build's [config](../appliance/rpi_image_gen/config/photo-wall-base.yaml), like any other OS dependency, not from a Hearth package. It starts with the OS, apart from the app, the display and Central, so it works when those are broken.

- **The login.** One user, `photowall`, logs in with the agent key only: no password, no keyboard-interactive login, no root login. It has passwordless `sudo` and is in the `systemd-journal` group.
- **The key.** The one authorized public key is [`appliance/rpi_image_gen/photo_wall_agent.pub`](../appliance/rpi_image_gen/photo_wall_agent.pub); the base build bakes it into `photowall`'s `authorized_keys`. Its private half lives only on the agent's machine, at `~/.ssh/photo_wall_agent`, never in the repo. Changing the key is a PR to that file, and a Node gets the new key only by booting a base from a release built after it.
- **The host key changes at every boot.** The base carries no host key, and a Node's root is a RAM overlay, so each boot makes new host keys. Skip host-key checking for these boxes rather than editing `known_hosts` after each reboot:

```sh
ssh -i ~/.ssh/photo_wall_agent -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null photowall@<pi-ip>
```

- **Finding the Pi's address.** Central does not record a Node's IP yet. Read it from the DHCP server's lease table (the router's client list; a Pi's vendor shows as Raspberry Pi), or scan the LAN for an open port 22: `nmap -p 22 --open 192.168.1.0/24` (your subnet). On the box, `cat /run/photo-wall-node/host.json` shows the serial the Node claims, which its page on Hardware names.
- **The Pi's name.** Each Node is `photo-wall-<serial>`, where `<serial>` is the 8-hex serial of its TFTP directory (the last eight digits of `/proc/device-tree/serial-number`), for example `photo-wall-75628d0c`. Stage 1 sets it at every boot ([`hand_over_hostname`](../appliance/netboot_init.py)); the base image bakes only `localhost`.
- **What to read.** `systemctl --failed`; `systemctl status photo-wall-display.service photo-wall-display-controller.service`; the display units' journal for this boot: `sudo journalctl -b --no-pager -u photo-wall-display.service -u photo-wall-display-controller.service`. The same `-u` form reads any other node unit (`photo-wall-host-core`, `photo-wall-app-broker`, `photo-wall-node-player`, `photo-wall-bus`).

The journal lives in RAM and is lost at reboot, so read it before rebooting a broken Node. Shipping failed units' status and journal tail to Central is [issue 53](https://github.com/mcurcio/photo-wall/issues/53).

## The render bench and Pi testing before merge

The Player's pictures are display planes ([plane renderer](module-plane-renderer.md), [0029](decisions/0029-render-planes.md)), and nothing in CI has the Pi's display controller, its GPU (V3D) or its HEVC decoder. So **a change to `player/`'s render path, to `appliance/display_host/` (the shell, the frame client), to Hearth's Weston or to the Player's graphics Depends (Mesa, GStreamer, libgbm) runs the render bench on the test Pi before its pull request is marked ready**, and the pull request gets the verdict, the plane log and the register record. The agent drives it over SSH ([Reaching a Node over SSH](#reaching-a-node-over-ssh)); the owner is never asked to read the screen.

**What the bench is.** `python -m scripts.render_bench` ([`scripts/render_bench/`](../scripts/render_bench/), never shipped) stands in for Central and for Display Host's controller: it grants itself the Output over the shell's control socket, drives the Player's own renderer (`PlaneRenderer` with the real screens, GPU, fit and pattern passes and decoders) through the tracer: photos dissolving, a dip to black, a photo dissolving into a 1080p30 HEVC video, an overload of five full-width pictures, then the screen turned 90 degrees, then a soak. Ten times a second it records a moment: the strength each picture must have (its own sRGB curve, from bench T3's measured alphas, never `player/planes.py`'s rule), the kernel's planes and their `alpha` and `pixel blend mode` properties (debugfs state plus libdrm, read-only), the glitch registers, whether a picture was being finished and the GPU's busy share. It writes `moments.jsonl` and `verdict.json` and exits 0 when the verdict passes, 1 when it fails, 2 when it could not run.

**Before a run (as root on the Pi):**

1. Install the branch's packages from CI's `photo-wall-node-debs-<sha>` artifact: Hearth's Weston and `photo-wall-node-display` on the base; `photo-wall-player`, `photo-wall-frame-client`, `photo-wall-common` and their Depends in an overlay over the Player's app root (`/run/photo-wall-node-storage/app-roots/*/rootfs`, mounted read-only), with `/dev`, `/proc`, `/sys`, `/sys/kernel/debug`, `/run/dbus` and the two display runtime directories bound in, and `pw-display` copied into its `passwd` and `group`. `dpkg -i` installs no Depends: a Player installed without `libgles2` fails to start its GPU (tracer 2).
2. Restart Weston with `--debug` (a runtime drop-in under `/run/systemd/system/photo-wall-display.service.d/`, gone on reboot): the bench records Weston's drm-backend stream (`weston-debug drm-backend`), the one witness of which framebuffers are Weston's own composites.
3. Stop `photo-wall-display-controller.service` and the Player. The bench **freezes** `photo-wall-app-broker.service` itself (`--freeze`, systemd's FreezeUnit over D-Bus) and thaws it after: a running broker launches the stopped Player again, whose health tint then covers the screen.
4. Copy four 4K photos and a 1080p30 HEVC clip into the overlay.

**A broker-run Player from the overlay** (a bench of the wall itself, not the render bench): a Player that already runs keeps the root it started from; the app broker does not adopt one whose root changed under it (`app_process_root_mismatch`), and one that already knows the run does not notice while the Player is Running ([0046](decisions/0046-hold-the-players-process.md)); and no automatic restart starts one after Display's Weston restart ([no automatic restarts](player-architecture.md#processes-and-supervision)). After overlaying the app root, press **Restart Player** on the Node's page (or ask it through Central's `…/player-restarts` route) to start the branch's Player.

**A run:** `python3 -m scripts.render_bench --output HDMI-A-1 --photo P1 --photo P2 --photo P3 --photo P4 --video V.mp4 --out DIR [--soak 600]` inside the overlay (chroot), with the branch's source beside it.

**The verdict** fails a moment that shows: a picture not on its own plane, or any framebuffer Weston composited (`composited`); the screen's ground missing beneath uncovered pictures (`ground`); planes whose alphas, stacked top over bottom with pre-multiplied blending, give any picture a share of the screen more than one level of 256 from the share its strengths give (`alpha`; the kernel's planes name no picture, so the shares are matched as a set: a dissolve whose incoming picture sits beneath at full strength and outgoing on top at 1 - s passes, as it shows the same screen, and so would the same fade run backwards) or a blend mode other than pre-multiplied (`blend`); a newly set glitch bit (`glitch`); the GPU working while nothing is being finished (`gpu`).

**What a video frame costs the GPU:** `python3 -m scripts.render_bench.look_cost --video V.mp4 [--size 2995x2140]`, in the same overlay with the Player stopped, times the look ([0047](decisions/0047-a-simpler-look.md)) with 1, 3 and 16 lights at 1080p and at `--size`, two videos, a room light changing with every frame (`changing`) and a light moved with every frame (`moved`: each should cost little more than a steady one), and prints one JSON line per case with the Pi's temperature. It needs no screen. With `--soak 300` it measures heat instead: 30 frames a second for five minutes at each size, each with the GPU's busy share, the temperature before and after, and the seconds the firmware slowed the Pi down. That last value is null on a kernel without the firmware's `get_throttled` file, as on the fireplace Pi: ask `vcgencmd get_throttled` once a second beside it. **Stop the Player for this, never pause it with a signal**: paused for an hour it lost its connection to Weston and the Frame stayed dark until the display software was restarted (2026-12-30). Stop the display software and the Player, and afterwards start the display software. A size is good for 30 frames a second when its `keeps_30` is true with the lights the wall uses; leave room for the rest of the Player's work.

**The glitch registers.** The Pi 5's display controller never refuses an overload; it glitches, and the kernel's `hvs_underrun` counter is dead on this chip. The bench reads pixel valve 0's status register (HDMI-A-1, `0x107C410000 + 0x2C`, from `/dev/mem`) and fails on a newly set sticky bit of `0xA00` ([`registers.py`](../scripts/render_bench/registers.py)). The bits stay set until the next full modeset, so ten reads a second miss none, and a run that set them leaves them set for the next: **reboot the Pi after every bench run** (its root is in RAM, so a reboot also removes every package and drop-in the run installed).

**Mutation probes** (each run once on a throwaway build, then restored, the Pi rebooted after each): every strength forced to 1 fails `alpha` in the dip; `--budget unlimited` lets the overload's five full-width pictures reach the controller and sets the glitch bits (run it last); a picture committed with buffer transform 0 on the turned screen is composited by Weston (`composited`).

**Fade cadence** is read from Weston's drm-backend stream (repaints with a view below full strength): 60 a second with nothing else loading the Pi; a photo fading into a playing video ran at 56-57 (open, [0029](decisions/0029-render-planes.md)). The bench's own KMS reads add load; judge cadence from a run's quiet stretches.

## The Node bus and Central's hub

Each V2 Node runs its own NATS server, the **bus**, and dials one leaf link to Central's **hub**; Central reads every Node's streams and state through that link and records them in PostgreSQL. The shape and its reasons are [decision 0017](decisions/0017-node-redesign-r3.md) C3–C5, C13, C19 and C20. Since [0034](decisions/0034-central-schema-consolidation.md) the bus is a Pi's only way to tell Central anything after its boot offer: its host, display, health and Player lines, and the host's `reboot` method.

**What runs where.**

| Piece | Runs as | What it does |
|---|---|---|
| Bus | `photo-wall-bus.service` on every Node, in `photowallbus.slice` (256 MiB) | nats-server on `127.0.0.1:4222`, memory store only: every start is empty, and each writer refills what it owns. `Restart=always`; nothing waits on it |
| Leaf | the bus's one remote | dials the origin the Node booted from, `ws://` for http or `wss://` for https, host and explicit port, path `/photo-wall/bus/leafnode` |
| Leaf bridge | Central's HTTP app, when `PHOTO_WALL_HUB_LEAF_URL` is set | relays that WebSocket, unchanged, to the hub's leaf listener; without the variable the route refuses |
| Hub | Compose service `hub` (production: a pod sidecar) | nats-server from the file the worker writes, memory store only; no LAN port |
| Bus side | one task in the media worker, when `PHOTO_WALL_HUB_URL` is set | at each Player state or release commit (its NOTIFY), whenever the hub's server id or its leaves change (asked of the hub every 2 s) and at least every 60 s: writes the hub configuration for the enrolled Players, reloads the hub when the file or the hub's server id changed, re-creates WALL after a hub restart, closes leaves of Players no longer enrolled, and runs one fleet and one show link per enrolled Player |

**Configuration.**

| Variable | Service | Compose value | Meaning |
|---|---|---|---|
| `PHOTO_WALL_HUB_URL` | worker | `nats://photo-wall-hub:4222` | the hub's client URL. Unset: no bus side, the worker runs as before |
| `PHOTO_WALL_HUB_CONFIG` | worker | `/var/lib/photo-wall/hub/hub.json` | the file the worker writes and the hub starts from (the shared `hub-config` volume; the hub mounts it read-only) |
| `PHOTO_WALL_HUB_LEAF_URL` | central | `ws://photo-wall-hub:8080/leafnode` | the hub's leaf WebSocket. Unset: no leaf bridge |
| `PHOTO_WALL_HUB_MONITOR_PORT` | Compose | `8222` | the host port of the hub's monitor, bound to `127.0.0.1` only |

`docker compose up -d --wait` starts the hub after the worker; the hub waits until the worker's first file exists, which follows the worker's migrations, so its healthcheck allows 120 s. Central's command keeps `--ws-max-size 16777216`. The hub configuration turns leaf compression off: the relay cannot carry nats-server's S2 compression, which sits below the WebSocket framing.

**Checking the hub.** The monitor answers on `http://127.0.0.1:8222` (Compose):

```sh
curl -s 'http://127.0.0.1:8222/connz?auth=true' | python3 -m json.tool   # the worker's clients: fleet, central-wall, and its links in each Player's account
curl -s 'http://127.0.0.1:8222/leafz' | python3 -m json.tool             # every Node leaf linked now, by account
curl -s 'http://127.0.0.1:8222/jsz?accounts=true&streams=true' | python3 -m json.tool   # stream WALL
docker compose exec -T worker cat /var/lib/photo-wall/hub/hub.json | python3 -m json.tool   # one account per enrolled Player
docker compose logs --tail 100 worker hub
```

The Node's page says it as Online, Offline (with when it was last heard) or Can't tell, Central's inference from its last look at the hub. Presence is written only when it changes, so it reads Can't tell when the worker is not running (its queue heartbeat lapsed), Central cannot reach its hub, or no hub runs. It never gates anything.

**What to expect.**

- **Enrol or retire a Node:** within a look (2 s) the hub's file gains or loses its account and the hub reloads. A retired Node's leaf is closed and its links stop; its records stay.
- **Hub restart or Central deploy** (production restarts the whole pod): the hub starts empty, the worker sees a new server id, reloads it and re-creates WALL. Leaves relink in about a second; Node WALL mirrors catch up within about 60 s. A Node whose leaf dialled before its account existed gets its first WALL about 40 s later. All self-recovering.
- **Bus restart on a Node** (crash, OOM, reboot): the bus starts empty; Central records the unread tail as one gap row with count unknown per stream, and each Node program re-puts its state.
- **No hub reachable:** the worker logs it, keeps the file, retries every look, and keeps media and jobs running. A failure of the bus side itself ends the worker non-zero, as a media or job loop failure does.

**What Central keeps** ([0034](decisions/0034-central-schema-consolidation.md)): one `node_links` row per Node (each stream's cursor, the adopted documents, and presence: whether the hub holds its leaf, written when it changes); no state value (each Central process watches every Node and keeps what it states in memory, [0042](decisions/0042-centrals-read-model-and-api-map.md#as-built-step-2)); `events`, every event record once (keyed Node, stream, epoch, sequence), every counted gap (`lost` is an upper bound if two workers overlapped during a deploy) and every link action (the `RebootPi` asks and outcomes among them), kept a week and trimmed on the scheduler's `node-retention` step; and two `singletons` documents, the WALL mark (`wall_mark`) and the hub's reachability (`hub_reachability`, written when it changes). Nothing else of the Pi's is stored: the old path's tables went in migration 128.

**On a Node.** `journalctl -u photo-wall-bus` shows the bus; `/run/photo-wall-node/bus.env` holds its environment, written by the handoff stage from the located origin and the serial. HostCore reports `oom_kill:bus` and `memory_peak:bus` from the slice, so an OOM survives the restart it causes. A bus that cannot reach its hub keeps serving its Node; leaf redials are log noise only.

**Kubernetes.** The hub is a native sidecar ordered after the worker, sharing an `emptyDir` for the configuration file; the worker and Central reach it on `127.0.0.1`, and a Node's leaf arrives on Central's existing port at `/photo-wall/bus/leafnode`, so no Service port or route is added. Deployment changes go through an iac PR the owner merges.

**Tests.** The bus tests start real nats-server processes; fetch the pinned binary once:

```sh
export PHOTO_WALL_NATS_SERVER="$(python3 scripts/nats_server.py fetch --dest /tmp/nats)"
.venv/bin/python -m pytest -q tests/integration -k node_bus -n 4
.venv/bin/python scripts/test_local.py -q -m db -n 4 --dist loadgroup   # includes tests/integration/test_central_*.py
```

`test_central_worker_hub.py` binds the deployed hub ports (4222, 8080 and 8222 on all interfaces), so it fails while a local Compose hub or anything else holds them. The memory fence (`tests/integration/test_bus_memory_fence.py`, `PHOTO_WALL_BUS_FENCE_SERVER`) needs Docker on linux-arm64; CI's `bus-fence` job runs it.

## Display identity and power

Roadmap 1b: each Pi reports the display on each HDMI port, Central recognises it, and a Frame's Power tab turns it off and on. The rules live in the [operator console design](operator-console-design.md#6-display-identity) (what the operator sees, the identity rule) and the [Player architecture](player-architecture.md#display-identity-and-power-1b) (the Node side); operating the tools on a Pi by hand is the repo skill [display-control](../.claude/skills/display-control/SKILL.md).

**What moves where.** Both ride the Node bus's `display` line, per HDMI port (`output-HDMI-A-1`, …), through the fleet link ([the Node bus](#the-node-bus-and-centrals-hub)):

| What | Writer | Reader | Kept in Central |
|---|---|---|---|
| Output report (connected, EDID identity, modes and size, methods that answered, what is in force, last result) | the Pi's display controller | the worker's report judge | the Pi's own bus (the newest per port, read by each Central process's watch), `displays` (with `width_mm`, `height_mm`, `shared_serial`), `outputs` (one row per port: `display_id`, the Display last seen there, and `display_report`) |
| Power attempt (`display.record.power`) | the Pi's display controller | recorded only | `events` (a week) |
| Output document (the power timetable with the test on top, method, switches) | the worker, from Displays, bindings, Night off, holds and `power_requests` (the test) | the Pi's display controller | `outputs.document` (the latest per port, `document_change`) |
| Picture document (`picture-HDMI-A-1`, …: the hardware values set in Hearth by code, every software value (the print look's included, [0023](decisions/0023-print-look.md)), the `signal_range`, the live session's `test_pattern` ask ([0024](decisions/0024-display-tuning.md)), `picture_change`) | the worker, from the Display recorded on the port and its open picture session | the Pi's display controller | `outputs.picture_document` (the latest per port; `picture_change` rises only when the picture differs) |
| Kept pictures (`pictures`, one value for the Pi, [0060](decisions/0060-picture-settings-live-on-the-pi.md): per port the display on it, its stored picture, "Just for now" and its end, and whether a change is being tried) | the worker asks, from the Displays, the holds and the open picture sessions; the Pi's display controller states what it keeps | the Pi's display controller; Central, for which Nodes lack a change | the Pi's own bus; Central works it out from `displays` and `frame_holds` |
| Picture report (`picture-HDMI-A-1`, …: what the display offers from the picture list, each write's result for `for_change`, the Player's `presented_change`, the `signal` answer (range in force, `applied`, `unsupported` or `failed`) and `test_pattern_shown`) | the Pi's display controller | the worker's report judge | `outputs.picture_report` (the latest per port; a report whose list is not known yet keeps the known list of the same display) |

**The Display's size.** Display Host reads each display's picture area from its EDID's base block (bytes 21 and 22, whole centimetres; never a detailed timing's millimetres, which the Samsung QN43Q8F states as 1872 x 1053 mm against its true 95 x 54 cm) and sends it as the Output report's `size_mm` (the display line's schema 10). Central keeps the latest size a report states on the Display (`displays.width_mm`, `height_mm`, migration 103; a report stating none keeps the last known), shows it on the Hardware tab ("95 × 54 cm", or "Does not state its size") and sends it on each binding (`OutputBinding.display_mm`). A Frame's size on the wall is its Position box's share of it; a Display that states no size gets only even room light, counts as large for video and is a dashed outline on the wall plan ([0030](decisions/0030-frame-box.md)). The screen's resolution follows one rule (`central/displays/model.py` `screen_px`): the mode the Pi reported for the Output when at least 1 x 1, else the preferred mode of the Display seen there; with neither, the Frame has no shape and gets no photos.

**Readiness.** Nothing stores whether a Frame is ready: `frames.position_generation` and `frames.position_display_id` record each Position commit, and readiness is worked out when read (`unbound`, `display-changed`, `position-needed`, `ready`; `central/displays/model.py`). Migration 073 dropped `frames.calibration_valid`, marking every Frame that was ready as committed at its current generation; at the first report each Frame adopts the display on its port. **Rolling Central back past 073 is not supported:** the previous build reads `calibration_valid`, which no longer exists, and no reverse SQL is kept.

**A console test, end to end.** **Test: turn off** posts `POST /v1/operator/frames/{id}/power-tests` (no body); Central keeps one live test per Frame in `power_requests` for 5 minutes on its own clock and sends `pg_notify('photo_wall_output_documents', <device id>)` in the same transaction. The worker's one LISTEN connection (`DisplayWakes.listen`, reconnecting after a second, waking every Node at each connect) wakes that Pi's links, which put the new document; the Pi acts and reports, and `GET /v1/operator/frames/{id}/power` reads "Waiting for the Pi" until the report names the change that carried the test. **Turn on** is `DELETE` on the same path (204): it deletes the live test, so the power timetable underneath takes over, and the tab waits until the Pi reports the timetable in force on the change that dropped the test. Settings are `PUT /v1/operator/displays/{display_id}/power-settings`; the Hardware tab reads `GET /v1/operator/frames/{id}/display`. All are operator routes behind the admin token.

| What you see | What it means | What to do |
|---|---|---|
| "Waiting for the Pi" does not go away | The Pi has not reported acting on the change. The tab says when it last heard from the Pi when the bus link is down. | Check that its page says Online (Hardware › the Node); on the Pi, read the controller's journal (below). |
| "Display didn't answer" | The method in use got no answer. After an off, the Pi shows black until the next on, if its display program confirms the black; the display's own light is probably still on. | Check the display is on its HDMI input; choose another power method, then press **Test: turn off** (a new method alone is first used at the next off or on). |
| "Picture stopped; the display may sleep" | Signal off: the Pi stopped its picture; nothing is claimed about the display. | Expected when the display answers neither HDMI-CEC nor DDC/CI. |
| "Picture back on" | Turn on through signal off: the Pi sent its picture again. | Expected after Turn on with signal off. |
| No power method answered (`not-supported`) | Nothing the Pi can drive. | If a switch in Home Assistant turns the display off, choose **External controller** ([below](#a-display-home-assistant-switches)). |
| The Frame reads **Display changed** | A readable, different display is on its port. | On Hardware, **Re-check Position** on the new display, then press Done. |

**On the Pi.** The display controller (`photo-wall-display-controller.service`) runs the display session and the power methods. Read it with `sudo journalctl -b --no-pager -u photo-wall-display-controller.service` ([Reaching a Node over SSH](#reaching-a-node-over-ssh)). Its device access: `DevicePolicy=closed` with `DeviceAllow=char-cec rw` and `DeviceAllow=char-i2c rw`, the `video` group for `/dev/cecN` and the `i2c` group for `/dev/i2c-N` (declared by `debian/photo-wall-node.sysusers`; [gap G15](player-architecture.md#observed-gaps)). `id pw-display` does not list them: the groups are the unit's own, so check the running process with `grep Groups /proc/$(systemctl show -p MainPID --value photo-wall-display-controller.service)/status`. The base loads `i2c-dev` at boot (`/etc/modules-load.d/photo-wall-ddc.conf`); `ls /dev/i2c-*` shows `/dev/i2c-13` and `/dev/i2c-14` on a Pi 5 when it did.

**Picture.** The Picture tab reads `GET /v1/operator/frames/{id}/picture`: the status (`no-display`, `waiting`, `shown`), whether the display's list is known (`offered_known`), one row per hardware setting (offered, the value in force, the last write's result) and the software values. A session posts each change to `…/picture-sessions/{session_id}/hardware-edits` (`code`, `value`, `null` to hand it back) or `…/software-edits` (`setting`: `contrast`, `colour-temperature`, `gamma`), the Display's light to `…/light-edits` (`matched_lux`, `black`; [0028](decisions/0028-room-light.md)), the signal range to `…/signal-range-edits` (`signal_range`: `auto`, `full`, `limited`) and the test pattern to `…/test-pattern-edits` (`test_pattern`: `white`, `grey-ramp`, `black-level`, or `null` for Off), each body with its `expected_sequence`; each answers `{sequence}` ([0024](decisions/0024-display-tuning.md)). The route table at the top of `central/display_routes.py` is the one home of every body and answer. Done is refused (`not_presented_yet`) until the Pi reports the latest picture change written, presented (its test pattern included) and its signal range answered. To see what a display answered, read `outputs.picture_report->'offered'` for its Pi and port. "Checking what this display offers" that never clears means the Pi has not finished asking: the display gives no EDID identity, or a batch keeps timing out (read the controller's journal); the Hearth (software) section works meanwhile.

**Not built:** setting the HDMI mode ([roadmap 1b](roadmap.md#1b-display-identity-and-power)); Night off, All off and holds came with 2a ([below](#night-off-and-the-week)). The bench check (Test off and on against the test Pi's monitor) waits for a deployed release.

### A display Home Assistant switches

For a display that answers neither HDMI-CEC nor DDC/CI from the Pi but that a switch in Home Assistant can turn off: a smart plug, a CEC box, a TV integration ([0065](decisions/0065-a-display-home-assistant-switches.md)).

1. **Try the switch in Home Assistant first:** off, wait a minute, on. The display must go dark and come back to the Pi's input by itself.
2. Update Central, then the Pi, then Galleria in HACS (restart Home Assistant). In any other order the choice below is missing or nothing answers.
3. On the Frame's **Power** tab set **Power method** to **External controller**, then choose the **Home Assistant switch**.
4. Press **Test: turn off**. Within about 15 seconds the tab says "Home Assistant says its switch is off". Look at the display too: nobody asked it. **Turn on** puts it back.

| What you see | What it means | What to do |
|---|---|---|
| **External controller** is not offered | The Pi's release has none, or Central has not heard from the Pi. | Install this release on the Pi. |
| "Home Assistant did not turn its switch off" | The switch refused or did not read as asked within 30 seconds, or nothing answered for 60. The picture is black meanwhile. | Try the switch in Home Assistant; check that Galleria is updated and runs. Then **Test: turn off** again: it is not retried by itself. |
| "Its switch is unavailable in Home Assistant" | The ask waits for it. | Bring the switch back; it is then sent the newest ask. |
| The tab says off, the display is lit | The switch says off and is believed. | Another switch, or another method. |

Before taking Central or the Pi back to a release without this, choose another power method: an older Pi otherwise refuses everything Central sends for that HDMI port, and shows no photos there after a restart.

## Tune a display with no controls

For a display that hides its picture settings or answers no DDC/CI, with a bright backlight: everything here is on the Frame's Picture tab, decided in [0024](decisions/0024-display-tuning.md); what each control says is the [console design](operator-console-design.md#5-the-frame-page) (§5 Picture).

1. **The paper sheet.** Tape a sheet of white paper beside the Frame, lit as the Frame is. Choose Test pattern › **White**: every Frame of that display shows the TV's full white through Hearth's white balance, contrast and gamma (no room light acts on it). Light the paper with daylight or a 6500 K lamp only, and move Hearth's colour temperature (and the display's own, where it offers them) until the white's colour sits with the paper's: the colour temperature makes the TV's white neutral, never warm or cool, because a warm room is its room lights' kelvin ([0028](decisions/0028-room-light.md)). Then change the light at the Frame until the two read equally bright, measure it there with a light meter and type it as the Display's matched light.
2. **The Black level.** Choose Test pattern › **Black level** (the raw signal: no Hearth step and no mat acts on it) and read it by the tab's own line, which is the one home of that reading ([console design §5](operator-console-design.md#5-the-frame-page), Picture row): it compares Signal range **Full** with **Limited**.
3. **Full versus Limited.** Full sends black as 0 and white as 255; Limited sends 16 and 235 and labels the signal so; Auto is the Pi's choice, Limited for every TV mode (4K and 1080p). A display that expects one and gets the other shows black as grey (Limited into a Full display) or merges its darkest steps into black (Full into a Limited display).
4. **The Grey ramp.** Choose Test pattern › **Grey ramp** to check the steps from black to white through Hearth's values: every step distinct, no step merged, no bands in the smooth ramp.
5. **Done** keeps the range (and the other values); Revert or leaving the tab puts the range back and takes the pattern off. A pattern also goes off by itself 10 minutes after the Pi received it. While a pattern is shown, hiding the browser tab (switching to the phone's camera) does not end the session: Central keeps it a minute without the tab's keepalives, and the tab carries on when shown again; with no pattern, hiding the tab ends the session at once (Revert) and Central's net is 5 s.

**Each range change costs about 10 s without photos on every display of that Pi** (not measured since the broker fix; to re-measure on the bench). The Pi sets the range before Weston starts, and one Weston drives both HDMI ports, so a change restarts the Weston and Player of every display on the Pi, and a test pattern on the other display starts its 10 minutes again ([display host backend](display-host-backend.md#units-and-weston-incarnations)); the display shows black, and the TV may take its own time to re-sync. A Pi start with a Display not on Auto pays it once. A range the Pi could not set shows on the tab with the range the display still gets; read the controller's journal ([Display identity and power](#display-identity-and-power)).

**A Samsung TV (the owner's QN43Q8F) and its PC input.** Nothing here needs a TV menu: the range, the test patterns and every Hearth value act from Central. The QN43Q8F's EDID says it follows the range the Pi labels (quantization selectable; the [display-control skill](../.claude/skills/display-control/SKILL.md) shows how to read it), so Full and Limited should look the same on it and a glow left on the Black level is its backlight. Samsung TVs show more or fewer picture settings by the input's type (the Source list's Edit, type PC) and by Game Mode, and name their own range setting HDMI Black Level where they show it; which settings the QN43Q8F shows in each is NOT checked on the bench. If a TV does show its own range setting, leave it on its automatic choice so the Pi's label decides.

**What the kernel sends**, on the Pi with sudo ([Reaching a Node over SSH](#reaching-a-node-over-ssh)):

```sh
sudo sh -c 'grep -A11 "^connector\[.*HDMI-A" /sys/kernel/debug/dri/*/state' | grep -E 'connector|broadcast_rgb|is_limited_range|output_bpc'
```

`broadcast_rgb` is the connector's setting (`Automatic`, `Full`, `Limited 16:235`); `is_limited_range` is what the kernel sends now (`y`: black at 16); `output_bpc` the bits per channel. `debugfs` is root-only. More, and the traps, in the repo skill [display-control](../.claude/skills/display-control/SKILL.md).

## Configuration snapshots

What a Display's picture and a Frame's Position were at any time, for the Picture and Position tabs' History and for the agent reading the owner's photos while he tunes. Why it is shaped so, the kinds and Restore's rules are [0025](decisions/0025-configuration-snapshots.md); what the tabs say is the [console design](operator-console-design.md#5-the-frame-page) (§5 Position and Picture); the agent's procedure is the [display-control skill](../.claude/skills/display-control/SKILL.md#reading-the-values-while-the-owner-tunes).

**Tables** (migrations 096 and 122b; each a record of what was, never current state: `displays`, `outputs.picture_document` and `frames` stay the truth):

| Table | One row per | Columns |
|---|---|---|
| `picture_history`, `kind` 'kept' | Done, Copy or an unrecorded change on a Display | `id`, `display_id`, `number` (the Display's commit order), `entry_kind` (`kept-done`, `kept-copied`, `kept-unrecorded`), `at`, `by` (who appended it; `unknown` before 122b), `session_id`, `restored_from`, `picture` |
| `picture_history`, `kind` 'sent' | rise of a port's `picture_change` (what Central sent the Pi) | `id`, `device_id`, `output_id`, `picture_change` (its number), `display_id` (seen on the port), `frame_id` (bound to it then; NULL if none or deleted since), `entry_kind` (`sent-draft`, `sent-back`, `sent-kept`), `at`, `by`, `session_id`, `restored_from`, `picture`, `test_pattern` (`white`, `grey-ramp`, `black-level`, `target-pre-software`, `target-post-software` (migration 097, [0026](decisions/0026-calibration-targets.md)); NULL: off) |
| `position_entries` | Save, turn change, unrecorded change, or change in what the Node is handed | `id`, `frame_id`, `number` (the Frame's commit order), `kind` (`kept-created`, `kept-saved`, `kept-turn-changed`, `kept-unrecorded`, `sent-draft`, `sent-back`; stored `kept-profile-changed` entries from before migration 107 stay readable, nothing writes the kind now), `at`, `session_id`, `restored_from`, `fit` (`contracts/models.py` PositionBox's JSON: `mode` "box", `left`, `top`, `width`, `height`; every older entry was converted by migration 104, [0030](decisions/0030-frame-box.md)), `mat` (Mat's JSON: depth and lights), `turn` and `display_id` (what it was made for: how the screen hung and the Display seen on its port then) |

`picture` is the Display's picture under the `displays` columns' names (`hardware_picture` by MCCS code, `software_brightness_percent` … `software_lut_profile`, `software_lut_amount_percent`, `signal_range`), as a session's `draft` is; `lut_recipe_id` is the recipe its LUT was baked under then (NULL: no LUT). `session_id` groups one picture session's or one Position trial's entries (a trial keeps it across renewals: `frame_trials.session_id`); `restored_from` names the entry a Restore loaded (also on a Display's open `picture_session` and `frame_trials`).

**Routes** (operator, admin token; the table at the top of `central/tuning_history_routes.py` is the one home of each answer and refusal). Times are ISO 8601 with a zone, answered in UTC; lists are newest first, `limit` 1 to 500 (default 100), `before` an exclusive time for the next page:

```sh
T='Authorization: Bearer <admin-token>'
curl -H "$T" "$CENTRAL/v1/operator/displays/<display-id>/picture-history?limit=50"
curl -H "$T" "$CENTRAL/v1/operator/frames/<frame-id>/position-history?before=2026-10-13T21:00:00Z"
curl -H "$T" "$CENTRAL/v1/operator/frames/<frame-id>/tuning-snapshot?at=2026-10-13T21:04:07Z"
# One port's sent entry by its picture change (what a calibration target's QR names; 404 unknown_entry)
curl -H "$T" "$CENTRAL/v1/operator/node/devices/<device-id>/outputs/HDMI-A-1/picture-changes/<n>"
# Restore: loads an entry into an open session's or trial's draft; Done still keeps it
curl -X POST -H "$T" -H 'Content-Type: application/json' \
  -d '{"entry_id":"<entry-id>","expected_sequence":7}' \
  "$CENTRAL/v1/operator/picture-sessions/<session-id>/restores"
curl -X POST -H "$T" -H 'Content-Type: application/json' \
  -d '{"entry_id":"<entry-id>","expected_sequence":7}' \
  "$CENTRAL/v1/operator/frames/<frame-id>/calibration-trials/<trial-id>/restores"
```

The snapshot answers the Frame's newest Position entry at or before `at`, and its picture: the newest sent entry naming the Frame at or before `at`, else the newest kept entry at or before `at` of the Display seen on its port now. A history answers `unrecorded_change: true` while the stored values differ from the newest kept entry (changed outside Hearth; the next kept write records it). Each Position entry carries `restore_refusal` (`other_frame`, `made_for_other_turn`, `made_for_other_display`, or null; an entry's box is its own shape, so no entry is refused for another Frame size). A picture Restore answers `hardware_skipped` (codes this display does not offer now), `lut_skipped` (the LUT is off the list; the draft kept its own) and `lut_recipe_changed` (today's recipe renders it); it refuses `other_display` (use Copy).

**Reading with SQL** (a read-only session is enough; `SET TIME ZONE 'UTC'` first so every `at` reads in UTC). A Frame at a time, its Position and its picture (when the second query finds nothing, the snapshot route falls back to the Display's kept entries):

```sql
SET TIME ZONE 'UTC';
\set frame 'living-room'
\set t '2026-10-13T21:04:07Z'
SELECT kind, number, at, session_id, fit, mat FROM position_entries
 WHERE frame_id = :'frame' AND at <= :'t' ORDER BY at DESC, number DESC LIMIT 1;
SELECT entry_kind, picture_change, at, by, session_id, picture, test_pattern FROM picture_history
 WHERE kind = 'sent' AND frame_id = :'frame' AND at <= :'t' ORDER BY at DESC, picture_change DESC LIMIT 1;
```

A Display's last hour, kept and sent together:

```sql
SET TIME ZONE 'UTC';
\set display '<display-id>'
SELECT at, entry_kind, coalesce(number, picture_change) AS number, frame_id, by, picture, test_pattern
  FROM picture_history WHERE display_id = :'display' AND at > now() - interval '1 hour'
 ORDER BY at DESC, number DESC;
```

**Retention.** Per key, the newest 500 kept and 20,000 sent entries (a Display's kept, a port's sent, a Frame's of each); each writer trims its own key when it appends, and nothing else deletes them. A deleted Frame takes its Position history. History starts at the upgrade to 096: nothing is written for the past.

**The clock.** Every `at` is PostgreSQL's clock when Central recorded the change, never the Pi's or a phone's. Match a photo on Central's clock: as it arrives, read Central's time (`SELECT now()`) or the newest entries, and step back from there; never by the photo's own timestamp. A sent entry is what Central sent; the Pi shows it seconds later, about 10 s for a signal range change ([Tune a display with no controls](#tune-a-display-with-no-controls)). A change made with the TV's own remote or menus is never in the history.

## Calibration targets

Two targets read together from one phone photo, so the agent can say what to change on a display: the **screen board** the Player draws in each Frame's opening and the **paper board** Central prints, both OpenCV ChArUco boards. Why they are shaped so is [0027](decisions/0027-calibration-targets-v2.md); both stages and what each aims at are [0026](decisions/0026-calibration-targets.md)'s; the layout is `contracts/calibration_target.py`'s; the operator's instructions have one home, the Picture tab's words under each target ([console design §5](operator-console-design.md#5-the-frame-page)); the agent's procedure and what each refusal asks is the [display-control skill](../.claude/skills/display-control/SKILL.md#reading-the-calibration-targets).

1. **Print the paper.** Letter, A4 or a 4 × 6 in photo print: from the Picture tab's print link, the [README](../README.md)'s links, or the operator route (admin token):

   ```sh
   curl -o target.pdf -H 'Authorization: Bearer <admin-token>' "$CENTRAL/v1/operator/calibration-target/paper.pdf?paper=letter"
   ```

   All three are the same committed files (`central/displays/calibration_sheets/`): the route serves them as they are. Every sheet keeps 15 mm squares (`PAPER_SQUARE_MM`); a small sheet carries fewer of them, the 4 × 6 in print the board's top-left 9 × 5 squares (`sheet_squares`), which reads as any cut piece does. Any printer and any ink (grey or colour black reads: the reader measures the ink in the same photo), at any size. For a screen smaller than the sheet, cut a piece, or print it smaller. Refusal: 422 `bad_paper` (not `letter`, `a4` or `4x6`).
2. **Lay it on the screen**, anywhere and at any turn, under the glass when the Frame has glass, with a black card behind it: the paper must lie in the screen's plane. It may cover part of the screen board; those squares are skipped.
3. **Pick a stage.** On the Frame's Picture tab, Test pattern › Show:
   - **Target: pre-software** (stage 1, the display): the screen board drawn raw, every Hearth step skipped (the signal range still applies). The suggestion is for the display's own controls (its menu, or on a display that answers DDC/CI the tab's Display (hardware) sliders), as a direction and a rough size.
   - **Target: post-software** (stage 2, Hearth): the screen board drawn through Hearth's settings (all but the mat shadow). The suggestion covers only what the display left over, in Hearth's contrast, colour temperature and gamma, and prefers no change: a display right on its own reads "no change", the best result, once the photo proves it. The Frame's paper (its whiteness, ink and paper profile, [0028](decisions/0028-room-light.md)) is the intended look and never moves.

   Either, in any order: nothing enforces one before the other or remembers an earlier reading. The session's usual rules hold (live while the tab runs, off by Done, Revert, leaving the tab or after 10 minutes on the Pi). You can photograph with the phone the tab runs on: while a test pattern is shown, hiding the tab keeps it up for a minute, and coming back within it keeps the same session ([0024](decisions/0024-display-tuning.md)).
4. **Take one photo** holding the paper and some of the screen, at a reasonable angle, your shadow off the paper. ProRAW reads white, tone and black; a normal photo (JPEG, HEIC) gives a rough white only. A small display is photographed close: its QR copies read from about 30 px a square. AirDrop it to the Mac (`~/Downloads`).
5. **Read it** on the Mac, from the repository, with the admin token (and, for a post-software reading with a LUT on, a read-only database address) from 1Password:

   ```sh
   op run -- .venv/bin/python -m scripts.calibration_target ~/Downloads/IMG_1234.DNG --central <url>
   ```

   `op run` resolves `PHOTO_WALL_ADMIN_TOKEN` and, optionally, `PHOTO_WALL_READ_DATABASE_URL` from their `op://` references in the environment (or `--env-file`); never put either on the command line. It prints one JSON object, `{"reading": …, "suggestion": …}` or `{"refused": …}`, and exits 0 for a reading, 2 for a refusal, 1 for an error (a file unreadable, Central unreachable). The reader only reads: the code in the photo (`PWCT3 <Node's serial> <port> <picture change>`) names the Node, and it fetches the sent entry it names ([Configuration snapshots](#configuration-snapshots)) and never writes to Central.
6. **Change, then read again.** Move what the suggestion says, take a new photo, and press **Done** on the tab when it reads right.

**Keep, no change, or retake** (owner, 2026-10-14: "It shouldn’t say “change nothing” unless it can prove the system is perfectly calibrated. “Retake the photo” is closer to the truth"). A step reads `keep` (pre-software), and a post-software suggestion `no_change`, only when the gap, widened by `KEEP_SPREADS` of its spread, lies within the property's match tolerance (`MATCH_TOLERANCE`, a placeholder for the bench like every threshold there). A gap over `KEEP_SPREADS` of its spread is named (raise, lower, warmer, cooler). Otherwise the photo cannot tell, and the answer is `retake` (pre-software, with the step's `spread`) or the property in the post-software `retake` list: take the photo again with the light moved off the paper (the reading's `dropped` says where). The rule's one home is `scripts/calibration_target/model.py` `judged`.

**Refusals, and what to do** (each stands for a real failure, [0027](decisions/0027-calibration-targets-v2.md#the-refusals-that-remain-each-for-a-real-failure)):

| Refusal | Do |
|---|---|
| `target-not-found` | get more of the screen in the photo, or come closer; for the paper, come closer or print it larger (the detail gives the squares' size) |
| `paper-off-screen` | lay the paper on the screen, not beside it |
| `code-unreadable` | the detail says which: the screen's squares too small for a QR (come closer), or no whole QR clear of the paper in the photo (take more of the screen, keep the paper off a copy, glare off it) |
| `unknown-entry` | pick the target again on the tab and retake (another Central, or the entry trimmed) |
| `not-a-target` | the tab had moved on: pick a target again and retake |
| `white-unread` | move the light, lamp or yourself away from the places named, and retake |

Dropped squares in a reading (`reflection-edge`, `covered`, `clipped`, `copy-unlike-the-rest`, …) are not refusals: each has its place, so the light can be moved next time.

**Regenerating the boards and the sheets.** The rasters and the printable sheets (one PDF per paper size and the README's PNG preview, in `central/displays/calibration_sheets/`) are drawn at build time, the same for the same layout; after changing the boards' constants or a sheet, rewrite them and commit the result. A test regenerates them all and compares the bytes, so CI never rewrites them:

```sh
.venv/bin/python -m scripts.calibration_boards          # rewrite contracts/calibration_boards.py and the sheets
.venv/bin/python -m scripts.calibration_boards --check  # exit 1 when any file differs
```

The reader (`scripts/calibration_target/`) is the agent's tool and is never shipped; its thresholds have one home, `scripts/calibration_target/model.py`. **NOT RUN on real hardware yet:** [0027](decisions/0027-calibration-targets-v2.md#not-run) lists the bench steps. CI reads synthetic photos only.

## Paper profiles

The print look's LUT ([0023](decisions/0023-print-look.md)) is made from a **paper profile**: the free ICC file a paper maker publishes for each paper and printer (search the maker's site for "ICC profiles", for example Hahnemühle, Canson or Ilford, and take the profile for your paper on any printer; the printer matters little here). Central keeps the profile (`paper_profiles`, migrations 093 and 099) and bakes the LUT from it whenever a Player asks, so there is nothing else to keep or back up.

**Add one.** In the console, the paper profiles page › **Add a paper profile**, then choose it as the paper profile of a Frame's paper (its lighting, [room light](#room-lights-and-home-assistant); since [0028](decisions/0028-room-light.md) the Display has no LUT); the page lists each paper profile with the Frames whose paper names it and removes one none uses. The same through the operator route:

```sh
curl --fail-with-body -X POST -H 'Authorization: Bearer <admin-token>' \
  --data-binary @'Hahnemuhle Photo Rag.icc' http://<central>/v1/operator/paper-profiles
curl -H 'Authorization: Bearer <admin-token>' http://<central>/v1/operator/paper-profiles     # the list, with each one's Frames
curl -X DELETE -H 'Authorization: Bearer <admin-token>' http://<central>/v1/operator/paper-profiles/<profile sha256>
```

Add answers 201 with the paper profile (its name is the profile's own description), or 200 when the same file is already listed.

| Refusal | Means | What to do |
|---|---|---|
| 413 `too_large` | The file is over 8 MiB | A paper profile is a few hundred KB: check it is the `.icc`/`.icm` file and not an archive |
| 422 `not_a_colour_profile` | Not an ICC file | Unzip the maker's download and send the profile itself |
| 422 `not_a_printer_profile` | An ICC file, but not an RGB or CMYK printer (output) profile, or it does not bake | A monitor or camera profile is not a paper; take the paper's printer profile |
| 409 `named_by_a_frame` (with `frames`, the Frames' names) | A Frame's paper names it, saved or drafted in an open Position trial | Choose no paper profile, or another, on those Frames first |
| 404 `unknown_paper_profile` | No paper profile with that digest | Read the list for the digest |

**On the Pi.** The Player fetches `GET /v1/luts/<profile sha256>/<recipe>` with its own bearer and checks it against the served `Repr-Digest`, then keeps it in its media cache. Until it has it, the Frame shows the sliders without the LUT and the Picture tab's Done waits ("The sliders show at once; the LUT joins when the Pi has it, and Done waits for it"). A Done that never unlocks with a LUT chosen: read the Player's journal for the fetch's fault (`lut_type`, `lut_length`, `lut_digest` or `media_digest` name the refusal; it is retried on the media backoff).

**Bench check (agent-driven, never automated; NOT RUN until a release with the print look is on the test Pi).** On the test Pi 5 and its monitor ([Reaching a Node over SSH](#reaching-a-node-over-ssh)):

1. Black floor 2 % on the Picture tab and one light from above (depth 2 mm) on Position: the black lifts and a soft shadow shows along the opening's top edge; Done unlocks for each.
2. A paper profile added (above) and chosen at 100 %: the picture changes once the Pi has it, and Done waited for it.
3. A 4K video with every step on and 16 lights: compare its frame time with one light's ([0047](decisions/0047-a-simpler-look.md): the number of lights should not matter).
4. Test pattern › Grey ramp with the LUT chosen ([Tune a display with no controls](#tune-a-display-with-no-controls)): look for banding from its 8-bit entries.

## Room lights and Home Assistant

Room light ([0028](decisions/0028-room-light.md)): the real lights of the house (daylight, the overheads, the bookshelf spotlight) are **room lights**, one kind each: **reported** (a source reports it as a dimmer), **measured** (one **Sensor**, a light meter at one point, reads it) or **fixed** (always on at full). Hearth never drives a light. Who reports a light or a Sensor is a reference, `{"source", "address"}`: `home-assistant` with an entity id, or `pi` with a Player's id for the meter wired to that Pi. Central keeps the facts of every reference a light, Sensor or colour sensor names (`room_light_facts`, migration 120; the setup itself is the `singletons` document 'room_light_setup') and builds the room-lights document from them; a report for any other reference is judged and dropped, and an unchanged report writes nothing. A light set up, or given another reporter, after its source last spoke reads not reported until that source's next state (a Pi's Sensor takes the Pi's recorded reading at once). A reference's facts stand until it states another ([0028's amendment](decisions/0028-room-light.md#colour-follows-home-assistant-2026-10-25)): its last stated brightness, reading and colour stay through "unavailable", which only marks since when it can't tell. A light's colour comes from one source, by its kind: a light that reports itself, typed or its bulb's own; a measured or fixed light, typed or a **colour sensor** (a Home Assistant colour-temperature sensor; several lights may follow one). The document carries each colour as stated, in real kelvin; each Pi bounds it to what its screen draws. The worker's `RoomLightsWall` is the only writer of the document on the hub's WALL stream, the same for every Pi; a Pi keeps the last one while Central is away. Upgrade data: one fixed room light `room` exists, and every Frame's lighting is one wash of it at its Display's matched lux times its old software brightness, so today's picture is unchanged.

**House › Lights** (operator routes, `central/room_light_routes.py`):

```sh
curl -H 'Authorization: Bearer <admin-token>' http://<central>/v1/operator/house/lights        # lights, Sensors and colour sensors
curl -X PUT -H 'Authorization: Bearer <admin-token>' -H 'Content-Type: application/json' \
  -d '{"kind":"reported","name":"Bookshelf spot","reporter":{"source":"home-assistant","address":"light.bookshelf_spot"},"colour":{"kind":"its-bulb","typed_kelvin":4000}}' \
  http://<central>/v1/operator/house/lights/bookshelf-spot
curl -X PUT -H 'Authorization: Bearer <admin-token>' -H 'Content-Type: application/json' \
  -d '{"name":"Hall meter","at":{"source":"home-assistant","address":"sensor.hall_illuminance"}}' \
  http://<central>/v1/operator/house/sensors/hall-meter
curl -H 'Authorization: Bearer <admin-token>' http://<central>/v1/operator/house/refused-reports   # every source's refusals
curl -H 'Authorization: Bearer <admin-token>' http://<central>/v1/operator/house/lights/drawn      # what each Player drew with
```

| Refusal | Means | What to do |
|---|---|---|
| 409 `named_by_a_frame` | A Frame's lighting (saved, or in an open Position trial) names the light, or the change would switch it between measured and another kind | Remove the Frame lights that view it first |
| 409 `sensor_reports_a_light` | A room light is measured by that Sensor | Give that light another kind, or remove it, first |
| 409 `colour_sensor_followed` | A room light takes its colour from that colour sensor | Change that light's colour source first |
| 409 `reference_taken` | That reference already reports another light, Sensor or colour sensor (a second Sensor on one Pi is this) | One reference, one light, Sensor or colour sensor |
| 409 `too_many` | 32 lights, 32 Sensors or 32 colour sensors at most | |
| 422 `unknown_address` | No source Central runs, or not that source's address form (an entity id; a Node's device id); a colour sensor's source must report colour temperatures (Home Assistant, never a Pi's meter) | Check the reference |
| 404 `unknown_sensor` | A measured light names no Sensor | Make the Sensor first |
| 404 `unknown_colour_sensor` | A light's colour source names no colour sensor | Make the colour sensor first |
| 404 `unknown_room_light`, `unknown_sensor`, `unknown_colour_sensor` | The light, Sensor or colour sensor in the path is not there | |

**Each Node in Home Assistant.** One device per Node and one per Frame, each named as the console names it and renamed with it ([0064](decisions/0064-every-place-says-the-name.md)); the model tells them apart ("Raspberry Pi 5", "Frame"). A name you give the device in Home Assistant itself wins there. Each sensor is what that part of the Node says of itself, read from the Node and not from Central, so a screen that is off never makes the Node or its Player look broken:

| Entity | States | Attributes |
|---|---|---|
| The Node | Healthy, Too hot, Low power, Storage low, Clock not set, Could not start fully, Part of its software stopped, Can't tell (the first in the Node's own order) | every fault, version, how far its start got |
| Player | the five words of its [page](#restart-player) | its notes, why it stopped |
| HDMI 1, HDMI 2 | Connected, Disconnected, Can't tell | picture size, whether a picture is drawn, why not |
| Display on HDMI 1, on HDMI 2 | On, Off, On another input, Not responding, Can't tell | when it last answered, its name, its last power change |
| Light meter; version with **Install** | as before | |

A port's and a Display's sensors appear when the Node first states them. The device keeps its identifier and every entity its id, so an automation made before keeps working; only the device's name and model changed. While Central is away the states go on changing, until Home Assistant itself restarts: the Nodes' addresses come from Central.

**Home Assistant settings page.** Settings › Home Assistant (`#/home-assistant`, `GET /v1/operator/integrations/home-assistant`) is the one place for Home Assistant: Galleria's version beside Central's (below), when Central last heard any of its states ("states last heard", `heard_at`), every entity Home Assistant published (its name, its kind and when Central last heard it) or a room light or Sensor names, and the states Central refused. House › Lights (`#/lights`) speaks only of lights, Sensors, colour sensors and readings, so a Pi's meter and Home Assistant's entity look the same there.

**Connect Home Assistant: install the Galleria integration with HACS.** Home Assistant speaks NATS only ([0028](decisions/0028-room-light.md#home-assistant-on-centrals-hub-2026-10-16)); there is no broker to run and nothing to set on Central.

1. In Home Assistant, open HACS › Integrations › ⋮ › **Custom repositories**, add `https://github.com/mcurcio/photo-wall` with category **Integration**, then install **Galleria** and restart Home Assistant. HACS installs the release's `galleria.zip` (`hacs.json`'s `zip_release`), which every release carries automatically ([Release sourcing](#release-sourcing-from-github-0010)), so Home Assistant shows the release's version; HACS offers each new release as an update.
2. Settings › Devices & services › **Add integration** › Galleria, and enter Central's origin (the host and port the Pis boot from, for example `http://<central>:8000`). One entry per Central. It dials Home Assistant's door at that origin, `ws://<central>:<port>/photo-wall/bus/door`, which Central's app relays to the hub; the hub admits the door's one user, `home-assistant`, and holds what it may do (publish Home Assistant's states, read Central's state, call Central's methods). Every other hub user is refused at the door.
3. The integration publishes every light, illuminance and colour-temperature entity Home Assistant has, and every switch as a light that is only on or off, since 2026-11-29 (a lamp on a smart plug: on is the light at full, off adds no light), except its own (a colour-temperature sensor is one with the unit "K" and a device class other than temperature), and its birth (its version and the kinds it publishes), on each change and all again when it reconnects or Central names a new states epoch (a hub restart starts empty). Central listens only to the entities House › Lights names (`listening` on Central's hub).

A state Central cannot read (a key that is not an entity id: `unknown_address`; a value that is not a state, or a light's state for a sensor: `unreadable`) is kept in the one refusal log (`events`, kind 'refusal', kept a week; the newest 20 shown) and changes nothing. Home Assistant's own "unavailable" (or "unknown") marks the reference "can't tell" and leaves its last stated value (below). Brightness is read as a linear share of full output (level / 255). A light's colour is read by its colour mode, as Galleria states it: in `color_temp` mode its kelvin, in a colour mode (`hs`, `xy`, `rgb`, `rgbw`, `rgbww`) its rgb, in any other mode or off none (its last stated colour stays). A kelvin outside 1,000..40,000 K is refused `out_of_range` on its own: the light's on/off and brightness are still recorded. A database failure while recording hands the same states to Central again after a backoff.

**Releasing colour that follows Home Assistant ([0028's amendment](decisions/0028-room-light.md#colour-follows-home-assistant-2026-10-25), [#140](https://github.com/mcurcio/photo-wall/pull/140)).** The room-lights document changed shape (colours as stated, in real kelvin), so the order matters:

1. **Central**, through the deploy PR in iac (the owner merges it). Migration 109 runs at startup: every light that reports itself takes its bulb's colour with its old kelvin typed, every other light keeps its kelvin as typed. A Pi not yet installed cannot read the new document: it drops it and keeps drawing with the document it holds, and its Frames' Lighting tab and the Pi's Light section say **Behind** until it is installed. **Cost:** a Pi not yet installed that restarts in this window holds no document, so its Frames draw no room light (the panel's black) until step 3 installs it; install the Pis soon after.
2. **Galleria, straight after Central**, updated in HACS (a Home Assistant restart). Until it is, Central refuses every light state the old Galleria sends (its old shape, `unreadable` in the refusal log), so every Home Assistant light keeps its last stated on/off, brightness and colour and stops following; illuminance sensors still follow. The old Galleria also cannot read Central's new room-lights listing, so its own room-light sensors in Home Assistant go unavailable. Settings › Home Assistant says to update Galleria. The window lasts from the Central deploy to the Home Assistant restart, so do the two together. (Galleria first would be no better: the old Central refuses the new Galleria's states the same way.)
3. **The Pis.** Install the release on each Pi from Releases (a version per Pi, [0010](decisions/0010-github-release-sourcing.md#a-version-per-pi-2026-10-16)). Each Pi reads the new document as its Player starts, and its **Behind** clears at its next report (30 seconds).

**Releasing Central's error on the Frame ([0028](decisions/0028-room-light.md#centrals-doubt-travels-2026-10-27), [#145](https://github.com/mcurcio/photo-wall/pull/145)).** The room-lights document gains each doubted light's words, the Player line gains `impeded`, and Galleria's birth names its hub connection, so the order is **Central, then every Pi, then Galleria**:

1. **Central**, through the deploy PR in iac (the owner merges it). Migration 111 turns every "can't tell since" into a "can't tell" doubt and removes Galleria's stored birth (an older Galleria's birth no longer reads). Central's hub reads every Home Assistant state again when it connects, so the deploy alone sets "can't read" on every light the old Galleria sends: tonight's Family Room light, still "off", now carries its doubt. Home shows it at once, Pi or no Pi. Its image states its release (`PHOTO_WALL_RELEASE`, `central/version.py`, passed by pipeline.yml's images job and checked there); a Central run from source states 0.1.0. **Deploy it in daylight**, with the Pis' installs straight after (step 2).
2. **Every Pi, straight after Central.** Install the release on each Pi from Releases. Until a Pi is installed its Player refuses every new document (each light's entry now carries `doubt`, which the old contract does not know), keeps the one it holds, shows **Behind** on Lighting and draws no card: light changes and daylight stop reaching it, so a Frame black at the deploy stays black. One whose Player restarts in this window holds no document at all, and every Frame it drives draws no room light (black). Hence daylight and no gap. After the install its Frames black under a doubted light show Central's card, and the Frame page's **Central's error** says impeded.
3. **Galleria, last**, updated in HACS (a Home Assistant restart). Doing it last is what lets you see the card first (owner, 2026-10-26/27, asked whether to update Galleria now: "no"; "i want to see the frames reporting the error in the debug overlay first"). Its states then read, every doubt clears, the card goes and the Frame lights. From this Galleria on, a closed link is marked "link closed" and clears when it reconnects. A close Central's hub client did not see because the worker (and so the hub) restarted is judged when Central attaches to the new hub: Galleria's birth names the old hub server, so its lights read "link closed" until Galleria reconnects and restates.

**After the deploy: daylight's colour.** On House › Lights, under Colour sensors, add one at Home Assistant's `sensor.sun_sky_color_temperature` (the Sun device's sky colour, in K); the picker offers colour-temperature entities only. Then change **Daylight (windows)** and set its colour to follow that colour sensor; its typed kelvin stays as the colour until the sensor first states one. Its colour line then reads "following" with the sky's kelvin, on House › Lights and on each Frame's Lighting tab. A colour sensor a light follows cannot be removed (`colour_sensor_followed`): change the light first.

**What "can't tell since" means.** A reference's facts stand until it states another. When Home Assistant (or a Pi's meter) says a light or sensor is unavailable, Central keeps its last stated brightness, reading and colour, keeps drawing with them, and marks since when it can't tell: House › Lights and the Lighting tab say "can't tell since 18:42 (keeping 3,400 K)". It clears the moment the reference states a value again. Off is a stated value: an off light adds no light. A reference that never stated anything reads "Not reported yet" and adds no light; a light whose colour source never stated a colour uses its typed kelvin. A light whose source has died for good stays at its last value until its setup changes, so a "can't tell since" that never clears is the thing to look into (Home Assistant's own state for that entity first).

**Settings › Home Assistant's version line.** It shows the Galleria version Home Assistant last announced (its birth, `GALLERIA_BIRTH_KEY`), when Central heard it ("Galleria 0.40.0, heard Tue 14:20 · Central 0.40.0"), and Central's own version beside it. Below it, while Central judges an update: "Galleria has not been heard from" when no state has come at all (install and add it, above); "has not said its version" when states come but no birth Central reads (a Galleria older than 2026-10-27's, whose birth names no hub connection); otherwise an update line when Galleria was built for an older contract than Central's. The page's `update` is the one rule of which side to update (`central/infra/home_assistant/advice.py` `galleria_advice`), the rule Home's "can't read" rows use too: no birth, no contract number or an older one, update Galleria; a newer one, update Central; the same one, matched. The two versions are shown and never compared. Update Galleria in HACS and restart Home Assistant.

**The contract's number.** Everything Galleria and Hearth say to each other has one number, `GALLERIA_CONTRACT` ([`contracts/home_assistant.py`](../contracts/home_assistant.py)), which Galleria's birth states. It rises when a key, a cap, a shape, a default or a model's name changes, never for wording or the order fields are declared in: `tests/test_galleria_contract.py` then fails and prints the digest to append to `GALLERIA_CONTRACTS`. Append it, never replace a released one, then run `python -m scripts.galleria_contract`. Two pull requests that both change the contract conflict on that list: merge, then append the digest of the two together. Update Central before Galleria when the number rises. A Central from before the number (v0.66.1 and older) refuses the birth of a Galleria that states one, so there Central goes first too. The same holds whenever the birth's own shape changes: Central cannot read the new number, keeps the last birth it read, and its advice may then be wrong until Central is updated.

**The integration's tests and version.** The Galleria integration's own tests (`galleria_tests/`) run in their own Python 3.13 environment, apart from the repository's lock, on Home Assistant's test harness (`galleria_tests/requirements.txt`): `uv venv --python 3.13 .galleria-venv`, `uv pip install --python .galleria-venv/bin/python -r galleria_tests/requirements.txt`, then `PHOTO_WALL_NATS_SERVER=$(python3 scripts/nats_server.py fetch --dest <dir>) .galleria-venv/bin/python -m pytest -q galleria_tests` (without that variable the door tests skip and say so). The check that its generated copy of the contracts matches them (`tests/test_galleria_contract.py`) is an ordinary unit test. The checked-in `manifest.json` keeps the placeholder version `0.0.0`; the release's `galleria.zip` carries the release's version. CI runs the harness in its own job, `galleria` in [checks.yml](../.github/workflows/checks.yml), on the pinned nats-server, so the door tests run there (the bot's token can push `.github/workflows/` changes; an older note here said it could not). The release needs no workflow change: the seal already packages and attaches every declared file. A real HACS install on a real Home Assistant is NOT RUN in the delivery that built this.

**iac:** `PHOTO_WALL_MQTT_URL` is no longer read; it can go from the worker's environment in the deployment (an iac PR). The door needs no new setting: Central derives the hub's client WebSocket from `PHOTO_WALL_HUB_LEAF_URL` (less its `/leafnode`).

**Check it.** With the integration connected (the settings page's "states last heard" moves), switch the light in Home Assistant: `GET /v1/operator/house/lights` shows its entry and `heard_at`, and the WALL key `room-lights` on any Node changes (its `change` rises once per real change; a repeated state changes nothing). The Player's control State never moves for a light. Each Player reports which document it drew with every 30 seconds, on its own bus line (the Player line's `room-lights-drawn` key, which Central's show-pipe link records); `GET /v1/operator/house/lights/drawn` reads `drawn`, `behind`, `not-following` (its WALL reader cannot follow) or `not-reported` (no report for 90 seconds). The same word shows on the Frame page's Lighting tab. **A mismatch** (anything but `drawn`) means the Pi is drawing with an older room-lights document than the one on WALL, or its reader stopped following: `behind` clears when the Pi's next report (30 seconds) matches; `not-following` and `not-reported` mean the Node bus, the Player or the Pi's WALL mirror is down, so check the Pi's bus line and the Player's journal first. Central's worker is the only writer of the document, so a fix is never to edit the key by hand.

**Regenerating the console's types.** After changing a contract model, a limit or a refusal on Central's side, run `.venv/bin/python -m scripts.console_types` and commit `central/console/src/generated/contract.ts`; a test runs it with `--check`, so a stale file fails CI. Bench steps (a real Home Assistant and the bookshelf spot on the wall) are NOT RUN in the delivery that built this.

**A light meter wired to a Pi.** HostCore reads the first Linux IIO device on the Pi that answers `in_illuminance_input` (or `in_illuminance_raw` with `in_illuminance_scale`), every 5 seconds, and reports it on the host line as `light-sensor` (lux, or `"unavailable"` when reads fail) only when it moved by more than 5 % (1 lux below 20). A Pi with no meter reports nothing. Central keeps the Pi's last reading under `{"source":"pi","address":"<device id>"}` whether or not a Sensor is there, in a savepoint of its own so it never holds up the host line's record; an unreadable value is in the refusal log. In House › Lights, make a Sensor at that reference and a measured room light of it. Put the meter where its light dominates and facing away from the wall: it reads every light at its point. Check it on the Pi with `cat /sys/bus/iio/devices/iio:device*/in_illuminance_*`; Central shows the Sensor's last reading and when it was heard.

**Set up a Frame's light with a phone light meter.** The numbers are typed in, then matched by eye (owner, 2026-10-15: "A is probably the simplest option to start").

1. On the Frame page, open Lighting: the wall changes live, Done keeps it and Revert drops it.
2. Switch only one room light on (the others off). With a phone light-meter app held flat against the Frame's glass and facing the room, read its lux. Type it as that light's lux, as a wash for an overhead, a far light or a close light (a spotlight's cone: read at the Frame's centre). Its reference is "on at full" for a dimmer, or the Sensor's current lux when a Sensor reports that light. Repeat for each light, then for daylight.
3. Set the mat's depth in millimetres and the paper (whiteness, ink density; an optional paper profile, picked here and no longer on the Display).
4. Set the Display's light once, on its Picture tab: show the White pattern, hold a sheet of white paper at the Frame under the room light you used, and set Matched light to the lux at which the screen's white looks the same as the sheet. Panel black is the Black level pattern's reading as a share of white.
5. Compare the wall with a real print held beside it; adjust the lux, depth and ink density until they match, then Done. Calibration photos help only with the display's own raw settings.

Bench steps (the light meter on a real Pi, a phone reading against the Samsung QN43Q8F) are NOT RUN in the delivery that built this.

## Notifications: when something stays wrong

Settings › Notifications says where a person is told ([0050](decisions/0050-tell-a-person-when-something-stays-wrong.md)). Add Discord (a channel's webhook address), ntfy (a topic's address) or a webhook, press **Send a test**, and check that it arrives. The address is kept by Central and never shown again; to replace it, remove the place and add it again.

- **Links in messages:** set `PHOTO_WALL_CONSOLE_URL` on Central's web process to the address you open the console at. Without it a message carries no link.
- **What a webhook receives:** `{"kind": "began" | "over" | "test", "title", "text", "link"}`.
- **Is it watching?** `/healthz` has `problems`: `status` is `ok`, `starting` or `failing`, with `last_look`. It failing never makes Central unavailable; Central's log says why once.
- **A place reads Not sent:** its chip gives the far end's status. 401, 403 or 404 mean the address was withdrawn. A message is tried again for 24 hours.
- **Not covered:** Central or its database being down. Watch `/healthz` from outside.

## Night off and the week

Roadmap 2a and 2b ([#86](https://github.com/mcurcio/photo-wall/pull/86), [0021](decisions/0021-power-timetable-and-repeating-schedules.md)): each Pi holds Night off for its Frames, the house's timezone and place, and any hold, works out its own off and on times and switches on its own clock ([0059](decisions/0059-night-off-runs-on-the-pi.md)). Schedules repeat by the week, and a Default Scene plays where none does. The console's side is the [operator console design §7](operator-console-design.md#7-power); the Pi's is the [Player architecture](player-architecture.md#display-identity-and-power-1b).

**Set the house first.** Settings › House (`#/house`, `GET|PUT /v1/operator/house`) holds the timezone and the optional location. At Central's start the house is seeded once with Central's own server zone (`central/infra/house_store.py` `seed_house`; a container's is often UTC), marked not confirmed: **Night off turns no display off until Settings › House is saved once** (the page and the Night off editor say so). Check the zone and save. Every time of day (Schedule windows, Night off, the week page, On this day, a Photo source's "last 3 years") is worked out in that zone; sunrise and sunset need the location and cannot be chosen until it is set. Saving a new zone or location moves the Schedules' windows and Night off's set times.

**Read a Pi's power timetable.** In Central's database, the latest document per port is `outputs.document` (`document->'power'`: `now`, `changes` with each `at` and `power`, `until`, `darkness`, `test`), and the Pi's latest report is `outputs.display_report` (`in_force`: `test`, `timetable` with its `power` and `since`, or `timetable-ran-out`):

```sql
SELECT device_id, output_id, document_change, document->'power' AS power, display_report->'in_force' AS in_force
FROM outputs;
```

That is the 7-day copy a Pi on an older release follows. What a newer Pi goes by is its **power setup**, one value for the whole Pi: `nats kv get state_display power` through the Pi's door gives what it holds, `desired_display power` what Central asks; the two are equal once it has a change.

**"Not on every Frame yet"**, on the week page and on Home after a press of All off, All on or Resume schedule, names Frames whose Node does not hold the present Night off, holds or house (`GET /v1/operator/power/unreached`). *Can't reach*: the Node is off or cut off; it takes the change when it is back. *Has not taken it*: it is online and was sent it; read the controller's journal on it. A Node that is online and holds no setup is not named: it is on an older release, or could not read the setup (its journal says "power setup refused"), and follows the 7-day times above.

On the Pi, the controller's journal (above) logs each attempt; each is also a `display.record.power` event in `events` (kept a week). Why is this playing on the Frame page reads the same: what Central wants, why, until when, and what the Pi says.

**All off and All on hold every Frame, each until its own next change** (owner, 2026-10-12: "Each Frame's hold ends at its own next change; a Frame with no Night off holds until 07:00 tomorrow"): a Frame in Night off until Night off's next off or on; any other Frame until Night off next turns displays on (07:00 by default; it follows Night off's on time), the next one after the press, so a press at 01:00 holds until 07:00 that morning. **A hold lasts** beside All off and All on (`GET|PUT /v1/operator/power/hold-lasts`) switches to **Until I resume**; it applies to holds pressed from then on. The hold banner shows one row per group of Frames that end together, each with **Resume schedule**; `power_holds` keeps each Frame's `ends_at`. While Night off waits for the house's zone a hold lasts to the timetable's horizon.

**With Central away** the Pi goes on with Night off for as long as it runs. (A Pi on an older release switches for up to 7 days, then leaves its displays as they are and reports `timetable-ran-out`.) A Pi that boots without Central has no Night off: Central keeps its copy. **After taking Central back to an older release, restart the Pis:** a running one goes on with the setup it holds and would not hear of a later change. A Pi whose clock is wrong switches at the wrong time: check its clock first when a display switches at an odd hour.

**Deploying 2a and 2b.**

- Central and every Pi run the display line's schema 3 together. A Pi still on an older release refuses the new document and leaves its display as it is, reported, until it reboots onto the release (Central deploys through an iac pull request the owner merges; a Pi takes a new release at its next reboot).
- Today's Programs end at deploy (migration 089): they were timed in the browser's zone, which Central never recorded. Until a Default Scene is chosen and the routine remade, Frames keep their last photo. After deploy: choose a Default Scene on the week page, then remake each Schedule.
- Night off is seeded on: 23:00 to 07:00, every day, every Frame there was at deploy, displays off. It waits for the house's zone: save Settings › House after deploy, then check Night off on the week page's Power lane.

**Bench step (2a).** On the test Pi, with a release carrying #86 on it: set Night off's off time two minutes ahead and its on time two minutes after that; confirm the monitor goes off within a minute of the off time and on within a minute of the on time, and read the report's `in_force` at each. NOT RUN until such a release is on the Pi.

## A Node's log

The Node's page › **Log** shows what that Node logged ([0051](decisions/0051-a-nodes-log-on-its-page.md)): the newest first, by its starts, a week of it. Filter to warnings and errors, find words or a part's name, or **Save the whole log** as a text file.

- **What is there:** everything Hearth's own units say from information up, and warnings and errors from anything else, the kernel included. Debug lines stay on the Node.
- **"Lines are missing here":** the Node logged faster than it may send (512 KiB at once, then 1 MiB an hour). Its own journal has them: `journalctl` on the Node, until it restarts.
- **"The Node's bus started again here":** normal at each start of the Node. The bus keeps lines in memory, so what the Node said in its last seconds may not have reached Central.
- **"Part of the log did not reach Central":** the Node was away from Central for longer than its bus holds (1 MiB of log).
- **Nothing at all:** the Node runs a version from before this, or its reader is down: `systemctl status photo-wall-logs.service` on the Node. The reader restarts by itself, has 48 MiB of its own, and nothing else on the Node waits for it.
- **Who can read it:** a person or machine that may read the console. The Node's read-only door refuses it.

## Metrics

Central answers Prometheus when `PHOTO_WALL_METRICS_PORT` is set on its web process ([0052](decisions/0052-metrics-on-a-port-of-their-own.md)): `GET /metrics` on that port, over HTTP, with no sign-in. Keep the port on a monitoring network; it names Frames and Nodes. A value that is no port, or a port already taken, stops Central at its start.

| Metric | Says |
|---|---|
| `photo_wall_info{version}` | the release Central runs |
| `photo_wall_look_ok` | 0: the scrape could not read the database, and the numbers from it are left out |
| `photo_wall_scheduler_running`, `photo_wall_scheduler_step_ok{step}` | the scheduler ticks; each of its steps works |
| `photo_wall_problem_watch_ok` | 0: nobody is told of problems |
| `photo_wall_problems_open{layer}`, `photo_wall_messages_waiting` | problems not over; messages still to be sent |
| `photo_wall_node_online{node,serial}`, `photo_wall_node_info{node,serial,version}`, `photo_wall_player_running{node,serial}` | each Node, its release, its Player |
| `photo_wall_node_reading{node,serial,reading,source,unit}` | what a Node measures of itself (`soc_temperature`, `memory_available`, `cpu_seconds:app`, ...), while it is online |
| `photo_wall_frame_status{frame,word}` | 1 for each Frame's word now |

Alert from outside on what Hearth cannot tell you itself: no answer to the scrape, `photo_wall_look_ok == 0`, `photo_wall_scheduler_running == 0` and `photo_wall_problem_watch_ok == 0`.
