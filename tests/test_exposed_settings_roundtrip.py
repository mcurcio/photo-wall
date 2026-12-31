"""Roadmap 1x (expose what already exists): each Scene setting the console now writes is
stored by Central and reaches the plan a Player is sent.

The Scene bodies are exactly what the console's `buildSave` writes for each setting
(central/console/src/authoring.js; tests/test_console_flow.py pins that shape), saved through
the operator route, started through the activation route, and read back from the stored Scene
and from the Player's offered plan:

- #41 fade between photos: the Scene's Transition (cross-fade or fade out and in, and its
  seconds), turned by Runtime into each layer's start, `fade_in` and `fade_out`;
- #62, #63 how it ends: after Finish, the outro's layer, opaque black or a fading photo, which
  keeps nothing after it (`after_end`);
- #64 keep the last photo up: each layer keeps its photo after it (`after_end`);
- #65 keep these Frames together: another Scene on the same Frame is refused;
- when Frames move on (decision 0048): the Scene's `pace` decides when each Frame's next layer
  starts, and what a video that ends early shows (`ends_early`).

The end of a Scene is proved on what the Frame shows: Central's real plans run through the real
Player executor (player/executor.py, which applies each layer's after-state), with readiness and
commits through Central, and the tests read the Frame's composition as the Scene ends, Central
included and lost. An ending (black or fading) is never undone by the kept photo; a kept photo
with nothing after it does not fade to black and snap back (docs/execution-contract.md, "What a
Frame keeps").

The browser half (the console sets each value, saves, reloads and shows it) is
tests/browser/test_scene_flow_browser.py.
"""

import hashlib

import pytest
from fastapi.testclient import TestClient
from support.frame_media import seed_variant
from support.house_time import EVERY_DAY, UTC_HOUSE, clock_time, set_house
from support.measured_photos import measure_all
from support.photo_pools import photo, seed_pool
from support.show_now import show_now_body
from test_coordination import publish_fixture_catalog, setup_players
from test_registry import ADMIN

from central.app import create_app
from central.infra.player_contact_store import opened_in
from contracts.frame_fit import Placement
from contracts.time import ManualClock
from player.cache import Cache
from player.executor import AuthorityError, Executor
from player.planes import FrameLayers, Screen, compose
from player.rendering import RecordingRenderer
from player.show_clock import ShowClock

AUTH = {"Authorization": "Bearer " + ADMIN}
FRAME = "frame-0"


def _scene(scene_id, **settings):
    """A live Scene as the console saves it, with delivery 1x's settings applied the way
    `buildSave` writes them; `fade` is the Transition's seconds and `style` its style (fade out
    and in unless named: most tests below pin that style's endings)."""
    fade = settings.get("fade", 0)
    keep_last = settings.get("keep_last", True)
    contribution = {"target": f"frame:{FRAME}", "role": FRAME, "kind": "media",
                    "source_refs": [settings.get("source", "library:1")]}
    body = {"scene_id": scene_id, "revision": 1, "cycle_seconds": 20, "loop": True,
            "transition": {"style": settings.get("style", "fade_out_and_in"), "seconds": fade},
            "contributions": [{**contribution,
                               **({"after_end": "keep_this_photo"} if keep_last else {})}]}
    ending, seconds = settings.get("ending", ("none", 0))
    if ending != "none":
        body["outro_seconds"] = seconds
        # "Fades out": one more photo, which enters by the Transition and fades out after it.
        body["outro_contributions"] = [
            {"target": f"frame:{FRAME}", "role": FRAME, "kind": "black", "after_end": "keep_nothing"}
            if ending == "black"
            else {**contribution, "after_end": "keep_nothing"}]
    if settings.get("keep_together"):
        body["protect_frames"] = True
    return body


# The fixture photos' bytes by digest (10 bytes each, the size their made copies record,
# tests/support/frame_media.py `seed_variant`): the Player checks every byte it shows against its digest.
# Three photos, so the photos a Frame shows one after another, and two Scenes on one Frame, are
# different pictures: the Player never fades between two layers of one picture (player/look.py, the
# seam rule), and the fades these tests read are between pictures.
PHOTOS = {hashlib.sha256(data).hexdigest(): data
          for data in (b"photo-wa-a", b"photo-wa-b", b"photo-wa-c", b"photo-wa-o")}
LIBRARY = tuple(PHOTOS)[:3]   # Source library:1's pool
OTHER = tuple(PHOTOS)[3]      # Source other:1's (`_other_source`)


def _rig(registry):
    set_house(registry.db, UTC_HOUSE)     # a Program's windows are on the UTC house clock
    player = setup_players(registry, count=1)[0]
    first, *more = LIBRARY
    publish_fixture_catalog(registry, digest=first,
                            also=tuple((f"original-{index}", digest) for index, digest in enumerate(more)))
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
    return player, app, app.state.coordinator


def _other_source(registry):
    """Source `other:1`, a pool of one photo of its own (OTHER): a Scene on it (`_scene(...,
    source="other:1")`) never shows a photo of library:1's, so two Scenes on one Frame, one on each,
    always show different pictures (the Planner may give two Scenes of one pool the same photo)."""
    other = photo("other", taken_at=registry.clock.utc(), width=2160, height=3840)
    seed_pool(registry, "other:1", (other,))
    measure_all(registry, (other,))
    seed_variant(registry, other.asset_id, OTHER)


def _save_and_start(client, body):
    saved = client.put(f"/v1/operator/scenes/{body['scene_id']}", json=body, headers=AUTH)
    assert saved.status_code == 200, saved.text
    started = client.post("/v1/operator/activations", headers=AUTH,
                          json=show_now_body(body, "act-" + body["scene_id"]))
    assert started.status_code == 200, started.text
    return started.json()


def _stored(coordinator, scene_id):
    return coordinator.runtime.read().export_state()["scenes"][scene_id]


def _layers(coordinator, player):
    coordinator.advance()
    plan = coordinator.delivery(player["player_id"], player["authority_epoch"])["plan"]
    assert plan is not None
    return plan.layers


def test_fade_and_keep_last_photo_reach_the_players_plan(registry):
    player, app, coordinator = _rig(registry)
    with TestClient(app) as client:
        _save_and_start(client, _scene("faded", fade=3, keep_last=True))
        stored = _stored(coordinator, "faded")
        assert stored["transition"] == {"style": "fade_out_and_in", "seconds": 3}
        assert stored["contributions"][0]["after_end"] == "keep_this_photo"
        layers = _layers(coordinator, player)
        assert layers and all(
            (layer.fade_in, layer.fade_out, layer.after_end) == (1.5, 1.5, "keep_this_photo")
            for layer in layers)


def test_keep_last_photo_off_reaches_the_players_plan(registry):
    player, app, coordinator = _rig(registry)
    with TestClient(app) as client:
        _save_and_start(client, _scene("plain", keep_last=False))
        assert _stored(coordinator, "plain")["contributions"][0]["after_end"] == "leave_as_is"
        layers = _layers(coordinator, player)
        assert layers and all(layer.after_end == "leave_as_is" for layer in layers)
        assert all((layer.fade_in, layer.fade_out) == (0, 0) for layer in layers)


def _finish_and_reach_outro(client, coordinator, registry, admission):
    finished = client.post(f"/v1/operator/runs/{admission['run_id']}/finish", headers=AUTH)
    assert finished.status_code == 200, finished.text
    registry.clock.advance(20)  # the current cycle ends; the outro starts
    coordinator.advance()


def test_black_ending_reaches_the_players_plan(registry):
    player, app, coordinator = _rig(registry)
    with TestClient(app) as client:
        admission = _save_and_start(client, _scene("black-end", ending=("black", 4)))
        stored = _stored(coordinator, "black-end")
        assert stored["outro_seconds"] == 4
        assert stored["outro_contributions"][0]["kind"] == "black"
        _finish_and_reach_outro(client, coordinator, registry, admission)
        outro = [layer for layer in _layers(coordinator, player) if layer.presentation == "black"]
        assert len(outro) == 1
        assert (outro[0].end - outro[0].start, outro[0].opacity, outro[0].after_end) == (
            4, 1, "keep_nothing")


def test_fade_out_ending_reaches_the_players_plan(registry):
    player, app, coordinator = _rig(registry)
    with TestClient(app) as client:
        admission = _save_and_start(client, _scene("fade-end", ending=("fade", 5)))
        stored = _stored(coordinator, "fade-end")
        assert (stored["outro_seconds"], stored["outro_contributions"][0]["kind"]) == (5, "media")
        _finish_and_reach_outro(client, coordinator, registry, admission)
        outro = [layer for layer in _layers(coordinator, player)
                 if layer.end - layer.start == 5 and layer.fade_out == 5]
        assert len(outro) == 1 and outro[0].presentation == "media"
        assert outro[0].after_end == "keep_nothing"


def test_keep_frames_together_turns_another_scene_away(registry):
    _player, app, coordinator = _rig(registry)
    with TestClient(app) as client:
        _save_and_start(client, _scene("together", keep_together=True))
        assert _stored(coordinator, "together")["protect_frames"] is True
        other = _scene("intruder")
        assert client.put("/v1/operator/scenes/intruder", json=other, headers=AUTH).status_code == 200
        refused = client.post("/v1/operator/activations", headers=AUTH,
                              json=show_now_body(other, "act-intruder", priority=10))
        assert refused.json()["reason"] == "protected_frames", refused.text


@pytest.mark.parametrize(("pace", "changes", "ends_early"), [
    ({"kind": "each_on_its_own"}, {"short": 10, "long": 25}, "hold_last"),
    ({"kind": "one_video_leads", "leader": "longest", "ends_early": "loop"},
     {"short": 25, "long": 25}, "loop"),
    ({"kind": "one_video_leads", "leader": "shortest"}, {"short": 10, "long": 10}, "hold_last"),
])
def test_a_scenes_pace_reaches_the_players_plans(registry, pace, changes, ends_early):
    """Two Frames, a 10 s and a 25 s video: when each Frame leaves its first video, and what the
    one that ends early shows."""
    firsts = _first_clips(registry, pace)
    assert {label: layer.end - layer.start for label, layer in firsts.items()} == changes
    assert firsts["short"].ends_early == ends_early


@pytest.mark.parametrize("heard", [0, 1])
def test_a_pi_central_does_not_hear_from_sets_no_steps_length(registry, heard):
    """Decision 0048, One video leads by the longest: both Frames move on when the clip on the Pi
    Central hears from ends. Mutation probe: `quiet=frozenset()` in central/coordination.py."""
    firsts = _first_clips(registry, {"kind": "one_video_leads", "leader": "longest", "ends_early": "hold_last"},
                          heard=heard)
    label = next(label for label, layer in firsts.items() if layer.frame_id == f"frame-{heard}")
    assert {layer.end - layer.start for layer in firsts.values()} == {{"short": 10, "long": 25}[label]}


def _first_clips(registry, pace, *, heard=None):
    """The first layer of a Scene at `pace` on each of two Frames, by its clip: "short" (10 s) or
    "long" (25 s). `heard`: the one Player whose session is open (None: neither)."""
    set_house(registry.db, UTC_HOUSE)
    players = setup_players(registry, count=2)
    clips = {label: photo(label, taken_at=registry.clock.utc(), width=2160, height=3840, kind="video")
             .model_copy(update={"duration": float(seconds)}) for label, seconds in (("short", 10), ("long", 25))}
    seed_pool(registry, "library:1", tuple(clips.values()))
    measure_all(registry, tuple(clips.values()))
    made = {label: seed_variant(registry, clip.asset_id, digest, media_type="video/mp4", duration=clip.duration)
            for (label, clip), digest in zip(clips.items(), PHOTOS, strict=False)}
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
    if heard is not None:
        with registry.db.transaction() as conn:
            opened_in(conn, players[heard]["player_id"], players[heard]["authority_epoch"], registry.clock.utc())
    body = {"scene_id": "paced", "revision": 1, "cycle_seconds": 20, "loop": True, "pace": pace,
            "contributions": [{"target": f"frame:frame-{n}", "role": f"frame-{n}", "kind": "media",
                               "source_refs": ["library:1"]} for n in range(2)]}
    with TestClient(app) as client:
        _save_and_start(client, body)
        assert _stored(app.state.coordinator, "paced")["pace"] == pace
        firsts = {}
        for player in players:
            layer, *_ = sorted(_layers(app.state.coordinator, player), key=lambda layer: layer.start)
            label = next(label for label, variant in made.items() if variant.sha256 == layer.variant.sha256)
            firsts[label] = layer
    return firsts


# --- What the Frame shows when the Scene ends: Central's plans run on the Player executor.


class _Frame:
    """The Pi feeding FRAME, played from Central's deliveries as the Player service applies
    them: each sync takes the current configuration, plan and revocations, fetches and
    prepares what is imminent, reports readiness to Central, applies the commits Central
    grants, and draws. `lose_central` draws on with no delivery and no time from Central."""

    def __init__(self, registry, coordinator, player, directory, *, capacity=4):
        self.registry, self.coordinator, self.player = registry, coordinator, player
        self.clock = ManualClock(registry.clock.utc())
        self.show_clock = ShowClock(self.clock.monotonic)
        self._sync_clock()
        self.renderer = RecordingRenderer(capacity)  # the real Pi's default decoder limit
        self.executor = Executor(player["player_id"], Cache(directory / "cache", 1 << 20),
                                 self.renderer, self.clock, self.show_clock)
        self.output = None

    def _sync_clock(self):
        """One instant round trip to Central's clock."""
        monotonic = self.clock.monotonic()
        self.show_clock.sample(server_time=self.registry.clock.utc(), sent_monotonic=monotonic,
                               received_monotonic=monotonic)

    def _apply(self):
        delivery = self.coordinator.delivery(self.player["player_id"], self.player["authority_epoch"])
        self.executor.accept_configuration(delivery["configuration"])
        self.output = delivery["configuration"].bindings[0].output_id
        plan = delivery["plan"]
        if plan is not None:
            self.executor.accept_plan(plan)
            for revocation in delivery["revocations"]:
                self.executor.accept_revocation(revocation)
            self.executor.prepare_imminent()
            for commit in delivery["commits"]:
                try:
                    self.executor.accept_commit(commit)
                except AuthorityError:
                    pass  # a replayed grant for readiness the Player has since revoked
        return plan

    def sync(self):
        self.coordinator.advance()
        plan = self._apply()
        if plan is not None:
            for layer in plan.layers:
                if layer.variant is not None:
                    self.executor.acquire(layer.assignment_id, [PHOTOS[layer.variant.sha256]],
                                          sha256=layer.variant.sha256, size=layer.variant.size)
            self.executor.prepare_imminent()
            self.coordinator.readiness(self.player["player_id"], self.executor.readiness())
            self._apply()
        self.executor.tick()
        return self.renderer.outputs[self.output]

    @staticmethod
    def _steps(seconds, most):
        while seconds > 0:
            step = min(seconds, most)
            seconds -= step
            yield step

    def advance(self, seconds):
        """Both clocks move on together while the Frame syncs and draws at least every 2 s
        (a readiness report is fresh for 2 s); returns the last drawing."""
        for step in self._steps(seconds, 2):
            self.registry.clock.advance(step)
            self.clock.advance(step)
            self._sync_clock()
            composition = self.sync()
        return composition

    def lose_central(self, seconds):
        """Central is unreachable: time passes and the Frame draws every second, but nothing
        arrives (the Player's ShowClock carries Central's time on, freewheeling)."""
        for step in self._steps(seconds, 1):
            self.registry.clock.advance(step)
            self.clock.advance(step)
            self.executor.tick()
        return self.renderer.outputs[self.output]


def _shown(composition):
    """What the Frame shows: each layer seen, bottom to top, as (black or photo, strength),
    from the topmost one at full strength up (one covered by it is not seen), and whether it
    is the fallback (nothing planned)."""
    layers = [("black" if local.layer.presentation == "black" else "photo", round(local.alpha, 2))
              for local in composition.layers]
    covering = max((index for index, (_, alpha) in enumerate(layers) if alpha >= 1), default=0)
    return composition.fallback, layers[covering:]


KEPT = (True, [("photo", 1.0)])  # nothing plays, and the Frame shows the kept photo
BLACK = (True, [])  # nothing plays, and the Frame keeps nothing


def _play(client, frame, body, *, cycles=1, program=True):
    """`body` started now and run for `cycles` 20 s cycles: with its end planned ahead (`_program`)
    or, with `program=False`, an activation that stops on its own or by Finish. Then 10 s on:
    mid-cycle, the photo shows at full strength."""
    if program:
        saved = client.put(f"/v1/operator/scenes/{body['scene_id']}", json=body, headers=AUTH)
        assert saved.status_code == 200, saved.text
        now = frame.registry.clock.utc()
        _program(client, frame, body["scene_id"], now, now + 20 * cycles)
    else:
        _save_and_start(client, body)
    frame.sync()
    assert _shown(frame.advance(10)) == (False, [("photo", 1.0)])
    return frame


def _play_one_cycle(client, frame, body):
    return _play(client, frame, body)


def _run_id(coordinator, scene_id):
    runs = coordinator.runtime.read().export_state()["runs"].values()
    return next(run["run_id"] for run in runs if run["scene"]["scene_id"] == scene_id
                and run["phase"] in ("body", "outro"))


def _operate(client, coordinator, scene_id, operation):
    response = client.post(f"/v1/operator/runs/{_run_id(coordinator, scene_id)}/{operation}",
                           headers=AUTH)
    assert response.status_code == 200, response.text


def test_after_a_black_ending_the_kept_photo_does_not_come_back(registry, tmp_path):
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("black-end", ending=("black", 4), keep_last=True))
        assert _shown(frame.advance(11)) == (False, [("black", 1.0)])  # the ending
        # After the ending nothing plays: the Frame stays black, not the kept photo again.
        assert _shown(frame.advance(5)) == BLACK


def test_after_a_black_ending_an_outage_stays_black(registry, tmp_path):
    """Owner, 2026-10-10: a Black ending during an outage should "Stay black". Central is lost
    while the (long) ending shows; the Player's time freewheels through the ending, which plays
    out, and the Frame keeps nothing. Mutation probe: skip the ending's after-state (the kept
    photo comes back at 66 s)."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("black-end", ending=("black", 40), keep_last=True))
        assert _shown(frame.advance(11)) == (False, [("black", 1.0)])  # 21 s: the ending shows
        assert _shown(frame.lose_central(35)) == (False, [("black", 1.0)])  # 56 s: freewheeling
        assert _shown(frame.lose_central(10)) == BLACK  # 66 s: after the ending
        assert _shown(frame.lose_central(60)) == BLACK


def test_an_outage_before_the_ending_shows_keeps_the_kept_photo(registry, tmp_path):
    """Central is lost in the last cycle, before the ending is committed: the ending never
    shows, so the kept photo stays up through the outage."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("black-end", ending=("black", 4), keep_last=True))
        assert _shown(frame.lose_central(15)) == KEPT  # 25 s: past the cycle and the ending
        assert _shown(frame.lose_central(60)) == KEPT


def test_an_ending_withdrawn_before_it_shows_leaves_the_kept_photo(registry, tmp_path):
    """The ending is committed (it is imminent at 17 s) and then withdrawn by Cancel before it
    starts: it never shows, so the kept photo stays, and nothing drops it later."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("black-end", ending=("black", 4), keep_last=True))
        assert _shown(frame.advance(7)) == (False, [("photo", 1.0)])  # 17 s, ending committed
        _operate(client, coordinator, "black-end", "cancel")
        assert _shown(frame.advance(1)) == KEPT
        assert _shown(frame.advance(10)) == KEPT  # 28 s: past where the ending would have ended
        assert _shown(frame.lose_central(60)) == KEPT


def test_an_ending_shown_then_dropped_from_the_plan_stays_black(registry, tmp_path):
    """The black ending shows, then Cancel drops it from Central's next plan: the ending had
    already taken effect, so the Frame keeps nothing. Mutation probe: apply the after-state
    only at the ending's end (the kept photo shows at 21.5 s)."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("black-end", ending=("black", 4), keep_last=True))
        assert _shown(frame.advance(11)) == (False, [("black", 1.0)])
        _operate(client, coordinator, "black-end", "cancel")
        assert _shown(frame.advance(.5)) == BLACK
        assert _shown(frame.lose_central(60)) == BLACK


def test_a_fading_ending_returns_fades_and_ends_black(registry, tmp_path):
    """"Fades out": the last photo returns over half the fade (1 s), fades out over the rest,
    and then the Frame keeps nothing, an outage included."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("fade-end", ending=("fade", 4), fade=2, keep_last=True))
        assert _shown(frame.advance(10.5)) == (False, [("photo", 0.5)])  # returning
        assert _shown(frame.advance(2)) == (False, [("photo", 0.5)])  # fading out
        assert _shown(frame.lose_central(2.5)) == BLACK
        assert _shown(frame.lose_central(60)) == BLACK


def test_a_fading_ending_of_the_photo_on_screen_holds_it_then_fades_to_black(registry, tmp_path):
    """The ending's photo is the one on screen (a Source of one photo): the Player keeps it at full
    across the seam, with no dip and return (player/look.py, the seam rule; owner, 2026-11-15: "The
    player shouldn't be running any translations if the displayed content isn't going to change"),
    and the ending still fades out to black and keeps nothing, an outage included: the kept photo
    never swallows it. Mutation probe: fade at every seam (0.5 at 20.5 s)."""
    player, app, coordinator = _rig(registry)
    _other_source(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("fade-end", ending=("fade", 4), fade=2, keep_last=True,
                                              source="other:1"))
        assert _shown(frame.advance(10.5)) == (False, [("photo", 1.0)])  # across the seam
        assert _shown(frame.advance(2)) == (False, [("photo", 0.5)])  # fading out
        assert _shown(frame.lose_central(2.5)) == BLACK
        assert _shown(frame.lose_central(60)) == BLACK


def test_a_fading_ending_fades_to_the_scene_beneath(registry, tmp_path):
    """A Scene playing beneath shows through the fading ending and stays after it."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _save_and_start(client, _scene("beneath", keep_last=False))
        _play_one_cycle(client, frame, _scene("fade-end", ending=("fade", 4), fade=2, keep_last=True))
        assert _shown(frame.advance(12.5)) == (False, [("photo", 1.0), ("photo", 0.5)])
        assert _shown(frame.advance(2.5)) == (False, [("photo", 1.0)])


def test_a_kept_photo_at_program_end_holds_full_strength(registry, tmp_path):
    """Stops + fade + keep, ended by its Program: Central plans the last cycle with no fade-out
    from the first plan on, so the photo stays at full strength to the end and after it, with
    no dip to black between. Mutation probe: keep the authored fade-out in the final cycle."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("stops", fade=3, keep_last=True))
        first = [layer for layer in _layers(coordinator, player) if layer.start <= registry.clock.utc()]
        assert [(layer.fade_in, layer.fade_out) for layer in first] == [(1.5, 0)]
        # 0.5 s before the end, where the authored fade-out would be at a third.
        assert _shown(frame.advance(9.5)) == (False, [("photo", 1.0)])
        assert _shown(frame.advance(1)) == KEPT


def test_a_kept_photo_at_finish_holds_full_strength(registry, tmp_path):
    """Stops + fade + keep, ended by Finish mid-cycle: Central revises the current cycle's
    fade-out to none, and the Player adopts it at the next commit."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play(client, frame, _scene("stops", fade=3, keep_last=True), program=False)
        _operate(client, coordinator, "stops", "finish")
        assert _shown(frame.advance(9.5)) == (False, [("photo", 1.0)])
        assert _shown(frame.advance(1)) == KEPT
        assert _shown(frame.lose_central(60)) == KEPT


def test_a_finish_inside_the_last_fade_brings_the_kept_photo_back_to_full(registry, tmp_path):
    """Finish while the photo is already fading out: the revised plan holds it at full
    strength from the next commit on, and it is kept."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play(client, frame, _scene("stops", fade=3, keep_last=True), program=False)
        assert _shown(frame.advance(9)) == (False, [("photo", 0.67)])  # 19 s, fading out
        _operate(client, coordinator, "stops", "finish")
        assert _shown(frame.advance(.5)) == (False, [("photo", 1.0)])
        assert _shown(frame.advance(1)) == KEPT


def test_a_looped_kept_scene_holds_only_its_final_cycle(registry, tmp_path):
    """Two cycles under a Program: the first fades out into the second as authored; only the
    final one holds."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play(client, frame, _scene("looped", fade=3, keep_last=True), cycles=2)
        assert _shown(frame.advance(9.5)) == (False, [("photo", 0.33)])  # 19.5 s
        assert _shown(frame.advance(20)) == (False, [("photo", 1.0)])  # 39.5 s
        assert _shown(frame.advance(1)) == KEPT


def test_a_kept_scene_with_a_duration_holds_only_its_final_cycle(registry, tmp_path):
    """The same with the Scene's own duration (40 s): its last cycle is known at the start."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        body = {**_scene("timed", fade=3, keep_last=True), "duration_seconds": 40}
        _play(client, frame, body, program=False)
        assert _shown(frame.advance(9.5)) == (False, [("photo", 0.33)])
        assert _shown(frame.advance(20)) == (False, [("photo", 1.0)])
        assert _shown(frame.advance(1)) == KEPT


def test_without_keep_the_last_photo_fades_out_to_black(registry, tmp_path):
    """The hold is only for a kept photo: a Scene that keeps nothing fades its last photo out."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("plain", fade=3, keep_last=False))
        assert _shown(frame.advance(9.5)) == (False, [("photo", 0.33)])
        assert _shown(frame.advance(1)) == BLACK


def test_the_shortest_fading_ending_keeps_nothing(registry, tmp_path):
    """Ending length at its minimum, half the fade: the ending's photo fades in for its whole
    length and never reaches full strength, yet it still keeps nothing (from its first draw).
    Mutation probe: apply keep_nothing only after the fade-in (the kept photo comes back)."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _play_one_cycle(client, frame, _scene("fade-end", ending=("fade", 1), fade=2, keep_last=True))
        outro = [layer for layer in _layers(coordinator, player) if layer.after_end == "keep_nothing"]
        assert [(layer.fade_in, layer.fade_out) for layer in outro] == [(1, 0)]
        assert _shown(frame.advance(10.5)) == (False, [("photo", 0.5)])
        assert _shown(frame.advance(1)) == BLACK
        assert _shown(frame.lose_central(60)) == BLACK


_PRIORITIES = {0: "normal", 10: "special-event", 20: "always-wins"}


def _program(client, frame, scene_id, starts, ends, *, priority=0):
    """The saved Scene `scene_id` played over [starts, ends), its end planned ahead: the Scene's
    duration is `ends - starts` (a revision of it), started now by Show now, or later by a
    Program whose window starts at `starts` (on a minute: the test clock starts at 1000, so
    1020 is). `priority` 0, 10, 20 is the Program's normal, special event, always wins."""
    current = client.get("/v1/operator/runtime", headers=AUTH).json()["definitions"][scene_id]
    timed = {**current, "revision": current["revision"] + 1, "duration_seconds": ends - starts}
    saved = client.put(f"/v1/operator/scenes/{scene_id}", json=timed, headers=AUTH)
    assert saved.status_code == 200, saved.text
    if starts <= frame.registry.clock.utc():
        started = client.post("/v1/operator/activations", headers=AUTH,
                              json=show_now_body(timed, "act-" + scene_id, priority=priority))
        assert started.status_code == 200, started.text
        return
    program = {"name": scene_id, "scene_id": scene_id, "priority": _PRIORITIES[priority],
               "when": {"days": list(EVERY_DAY), "start": {"at": "clock", "time": clock_time(starts)},
                        "end": {"at": "clock", "time": clock_time(starts + 60)}}}
    scheduled = client.post("/v1/operator/programs", json=program, headers=AUTH)
    assert scheduled.status_code == 201, scheduled.text


def test_back_to_back_programs_keep_their_fade(registry, tmp_path):
    """A kept photo whose Program is followed at once by another on the same Frame fades into
    it as authored: the hold is only for a photo nothing follows. Mutation probe: ignore what
    follows (full strength at 19.5 s)."""
    player, app, coordinator = _rig(registry)
    _other_source(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        for body in (_scene("first", fade=3, keep_last=True),
                     _scene("second", fade=3, keep_last=True, source="other:1")):
            saved = client.put(f"/v1/operator/scenes/{body['scene_id']}", json=body, headers=AUTH)
            assert saved.status_code == 200, saved.text
        now = registry.clock.utc()
        _program(client, frame, "first", now, now + 20)
        _program(client, frame, "second", now + 20, now + 40)
        frame.sync()
        assert _shown(frame.advance(19.5)) == (False, [("photo", 0.33)])
        assert _shown(frame.advance(1)) == (False, [("photo", 0.33)])  # the next one fading in


def test_a_kept_photo_over_a_scene_beneath_fades_to_reveal_it(registry, tmp_path):
    """A kept photo on top of a Scene that plays on beneath fades out to reveal it, as
    authored, and the Scene beneath stays."""
    player, app, coordinator = _rig(registry)
    _other_source(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _save_and_start(client, _scene("beneath", keep_last=False))
        _play_one_cycle(client, frame, _scene("top", fade=3, keep_last=True, source="other:1"))
        assert _shown(frame.advance(9.5)) == (False, [("photo", 1.0), ("photo", 0.33)])
        assert _shown(frame.advance(1)) == (False, [("photo", 1.0)])


def test_a_kept_photo_followed_by_a_see_through_program_keeps_its_fade(registry, tmp_path):
    """A see-through Program right after a kept photo still follows it: the Player draws the
    kept photo only as its fallback, never beneath a playing layer, so the photo fades out as
    authored and the half-strength Program then shows over black. Holding the photo instead
    would cut from full strength to that. Mutation probe: count only opaque followers (1.0 at
    19.5 s)."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        veil = _scene("veil", keep_last=False)
        veil["contributions"][0]["opacity"] = .5
        for body in (_scene("first", fade=3, keep_last=True), veil):
            saved = client.put(f"/v1/operator/scenes/{body['scene_id']}", json=body, headers=AUTH)
            assert saved.status_code == 200, saved.text
        now = registry.clock.utc()
        _program(client, frame, "first", now, now + 20)
        _program(client, frame, "veil", now + 20, now + 40)
        frame.sync()
        assert _shown(frame.advance(19.5)) == (False, [("photo", 0.33)])
        assert _shown(frame.advance(1)) == (False, [("photo", 0.5)])  # no kept photo beneath


def _kept_scene_beneath(client, frame):
    """A kept Scene playing on the Frame, drawn (and its photo kept) before a Scene starts on
    top of it."""
    _save_and_start(client, _scene("beneath", keep_last=True))
    frame.sync()
    assert _shown(frame.advance(2)) == (False, [("photo", 1.0)])


def test_after_a_black_ending_the_scene_beneath_takes_over(registry, tmp_path):
    """Owner, 2026-10-10: "When the top show ends, it gets out of the way and the show
    underneath takes over." The top Scene's ending plans no after-state of its own when a Scene
    plays beneath at its end."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _kept_scene_beneath(client, frame)
        _play_one_cycle(client, frame, _scene("top", ending=("black", 4), keep_last=False))
        assert [layer.after_end for layer in _layers(coordinator, player)
                if layer.presentation == "black"] == ["leave_as_is"]
        assert _shown(frame.advance(11)) == (False, [("black", 1.0)])  # the ending
        assert _shown(frame.advance(5)) == (False, [("photo", 1.0)])  # the Scene beneath


def test_an_outage_during_an_ending_over_a_scene_beneath_shows_its_kept_photo(registry, tmp_path):
    """Central is lost while the top Scene's (long) ending shows; when the ending is over, the
    Scene beneath's own layers have run out too, and the Frame shows its kept photo, not
    black. Mutation probe: let the ending keep nothing whatever plays beneath (black at the
    end)."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _kept_scene_beneath(client, frame)
        _play_one_cycle(client, frame, _scene("top", ending=("black", 40), keep_last=False))
        assert _shown(frame.advance(11)) == (False, [("black", 1.0)])  # 23 s: the ending
        assert _shown(frame.lose_central(45)) == KEPT  # 68 s: past the ending and its cover


@pytest.mark.parametrize("cycles", [1, 2], ids=["one-cycle", "looped"])
def test_a_kept_top_scene_leaves_the_kept_photo_to_the_scene_beneath(registry, tmp_path, cycles):
    """Owner, 2026-10-10: "When the top show ends, it gets out of the way and the show
    underneath takes over." A top Scene that keeps its photo, over a kept Scene beneath: the
    top's photos keep nothing of their own while a Run plays beneath them, so when Central is
    lost before the top ends and the Scene beneath's next layer was never committed, the Frame
    shows the beneath Scene's kept photo, not the top's. Mutation probe: let a top photo be kept
    whatever plays beneath (the top's photo is the fallback)."""
    player, app, coordinator = _rig(registry)
    # Two looping Scenes on one Frame need their current and next layers resident at a
    # boundary: more than a real Pi's default decoder limit of 4 admits (a known Player
    # capacity limit, tracked separately), so the looped case gets room for them.
    frame = _Frame(registry, coordinator, player, tmp_path, capacity=8 if cycles > 1 else 4)
    with TestClient(app) as client:
        _save_and_start(client, _scene("beneath", keep_last=True))
        start = registry.clock.utc()
        frame.sync()
        top = _scene("top", keep_last=True)
        saved = client.put("/v1/operator/scenes/top", json=top, headers=AUTH)
        assert saved.status_code == 200, saved.text
        _program(client, frame, "top", start + 20, start + 20 + 20 * cycles)
        beneath = _run_id(coordinator, "beneath")
        assert _shown(frame.advance(10)) == (False, [("photo", 1.0)])  # the Scene beneath
        shown = frame.advance(20 * cycles)  # the top Scene's last cycle, 10 s before its end
        assert _shown(shown) == (False, [("photo", 1.0)])
        assert shown.layers[-1].layer.run_id != beneath
        after = frame.lose_central(15)  # 5 s past the top's end; nothing new was committed
        assert _shown(after) == KEPT
        assert after.layers[0].layer.run_id == beneath


def test_a_scene_that_starts_beneath_a_showing_scene_keeps_its_photo_while_covered(
        registry, tmp_path):
    """A kept Scene starts under a top Scene that is already showing, fully covered by it. Its
    covered photo still sets what the Frame keeps (the Player applies the after-state of every
    drawn layer, covered ones included, bottom to top), so when Central is lost and the top
    ends, the Frame shows the beneath Scene's photo, not the top's from before. Mutation probe:
    apply after-states to visible layers only (the top's photo is the fallback)."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        top = _scene("top", keep_last=True)
        saved = client.put("/v1/operator/scenes/top", json=top, headers=AUTH)
        assert saved.status_code == 200, saved.text
        start = registry.clock.utc()
        _program(client, frame, "top", start, start + 20, priority=10)
        frame.sync()
        assert _shown(frame.advance(10)) == (False, [("photo", 1.0)])  # the top, kept
        _save_and_start(client, {**_scene("beneath", keep_last=True), "cycle_seconds": 10})
        beneath = _run_id(coordinator, "beneath")
        shown = frame.advance(2)  # 12 s: the Scene beneath plays, covered by the top
        assert _shown(shown) == (False, [("photo", 1.0)])
        assert shown.layers[-1].layer.run_id != beneath
        after = frame.lose_central(13)  # 25 s: both have ended; nothing new was committed
        assert _shown(after) == KEPT
        assert after.layers[0].layer.run_id == beneath


def test_a_run_starting_on_top_at_the_top_scenes_end_still_leaves_keeping_to_the_scene_beneath(
        registry, tmp_path):
    """A Program that begins exactly when the kept top Scene ends, above it, does not change
    whose photo is kept: the Scene beneath still plays at the top's end, so the top keeps
    nothing of its own."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _save_and_start(client, _scene("beneath", keep_last=True))
        start = registry.clock.utc()
        for scene_id in ("top", "next"):
            body = _scene(scene_id, keep_last=True)
            saved = client.put(f"/v1/operator/scenes/{scene_id}", json=body, headers=AUTH)
            assert saved.status_code == 200, saved.text
        _program(client, frame, "top", start + 20, start + 80, priority=10)     # windows start on a minute
        _program(client, frame, "next", start + 80, start + 100, priority=20)
        frame.sync()
        frame.advance(25)
        tops = [layer for layer in _layers(coordinator, player)
                if layer.run_id == _run_id(coordinator, "top")]
        assert tops and all(layer.after_end == "leave_as_is" for layer in tops)


# --- Cross-fade (owner, 2026-10-15: "i want my photos to fade between themselves. i configured it
# to 3 seconds, but its not happening."; "Let's make cross fade an option").


def _dissolving(scene_id="dissolve", style="cross_fade", **settings):
    """A 10 s Scene with a 3 s Transition of `style` on FRAME."""
    return {**_scene(scene_id, fade=3, style=style, **settings), "cycle_seconds": 10}


def _cue(registry, assignment_id):
    with registry.db.transaction() as conn:
        return conn.execute("SELECT starts_at,deadline FROM coordination_groups "
                            "WHERE members ? %s ORDER BY cohort_sequence DESC LIMIT 1",
                            (assignment_id,)).fetchone()


MID_GREY = .5            # every photo drawn is this one stored (encoded) value


def _grey(composition):
    """What the Frame shows when every photo drawn is MID_GREY: the planes the Player composes of
    the executor's layers (player/planes.py `compose`), mixed as the display controller mixes them,
    in stored values at each plane's strength over the screen's black (bench T3)."""
    output_id = composition.binding.output_id
    planes = compose(Screen(output_id, (1920, 1080), 0),
                     [FrameLayers("frame", Placement(0, 0, 1920, 1080), composition.layers)]).planes
    value = 0.0
    for plane in planes:
        value = plane.strength * MID_GREY + (1 - plane.strength) * value
    return value


def test_a_cross_fade_dissolves_the_next_photo_over_the_current_one(registry, tmp_path):
    """The tracer: saved through the operator route and started by Show now, a 10 s Scene with a
    3 s cross-fade. The second photo's layer starts 3 s before the first ends (both fade in over
    3 s; the first stays at full to its cut), it awaits no grant (decision 0032: a later turn of
    its Run is no change, so no cue), and at mid-dissolve the Player's executor draws it on top at
    half strength over the first at full, which over two equal greys is that grey. Mutation
    probes: start the next layer at its turn (no overlap); sort the executor's layers by plan
    order with the old photo last (the old photo on top)."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _save_and_start(client, _dissolving())
        start = registry.clock.utc()
        first, second = sorted(_layers(coordinator, player), key=lambda layer: layer.start)[:2]
        assert (first.start, first.end, first.fade_in, first.fade_out) == (start, start + 10, 3, 0)
        assert (second.start, second.end, second.fade_in, second.fade_out) == (
            start + 7, start + 20, 3, 0)
        assert second.media_origin == second.start
        assert first.awaits_grant and not second.awaits_grant
        assert _cue(registry, second.assignment_id) is None
        frame.sync()
        shown = frame.advance(8.5)
        assert _shown(shown) == (False, [("photo", 1.0), ("photo", 0.5)])
        assert [local.layer.assignment_id for local in shown.layers] == [
            first.assignment_id, second.assignment_id]
        assert _grey(shown) == pytest.approx(MID_GREY)
        assert _shown(frame.advance(2)) == (False, [("photo", 1.0)])  # 10.5 s: the second alone


def test_fade_out_and_in_dips_through_black_where_a_cross_fade_does_not(registry, tmp_path):
    """The same Scene with fade out and in (today's fade): half way down the first photo's fade
    out the Frame is darker than the photo, where the cross-fade above never is."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _save_and_start(client, _dissolving(style="fade_out_and_in"))
        first, second = sorted(_layers(coordinator, player), key=lambda layer: layer.start)[:2]
        assert (first.end, first.fade_in, first.fade_out) == (second.start, 1.5, 1.5)
        frame.sync()
        shown = frame.advance(9.25)
        assert _shown(shown) == (False, [("photo", 0.5)])
        assert _grey(shown) < MID_GREY - .1


def test_a_finish_inside_a_dissolve_lets_that_photo_play_its_turn(registry, tmp_path):
    """Design rule 1, "a turn begins when its photo starts to show": Finish at 8.5 s, half way
    through the second photo's dissolve, ends the Scene after the second photo's turn (20 s), so
    nothing snaps back; it is the last, kept with nothing after it, so it holds to the end and
    stays. Mutation probe: end the body at the cut the stop falls before (the second photo is
    withdrawn at 10 s and the first is kept)."""
    player, app, coordinator = _rig(registry)
    frame = _Frame(registry, coordinator, player, tmp_path)
    with TestClient(app) as client:
        _save_and_start(client, _dissolving(keep_last=True))
        start = registry.clock.utc()
        frame.sync()
        assert _shown(frame.advance(8.5)) == (False, [("photo", 1.0), ("photo", 0.5)])
        _operate(client, coordinator, "dissolve", "finish")
        second = [layer for layer in _layers(coordinator, player) if layer.start == start + 7]
        assert [(layer.end, layer.fade_out) for layer in second] == [(start + 20, 0)]
        assert _shown(frame.advance(1)) == (False, [("photo", 1.0), ("photo", 0.83)])
        shown = frame.advance(9)  # 18.5 s: the second photo's turn, at full
        assert _shown(shown) == (False, [("photo", 1.0)])
        assert shown.layers[-1].layer.assignment_id == second[0].assignment_id
        assert _shown(frame.advance(2)) == KEPT  # 20.5 s: the Scene has ended


def test_a_transition_too_long_for_its_photos_is_refused(registry):
    """A 10 s photo leaves at most 5 s for its Transition: a 6 s cross-fade is refused with the
    most it may be, and nothing is stored, by Save and apply now too."""
    _player, app, coordinator = _rig(registry)
    with TestClient(app) as client:
        body = {**_scene("long", fade=6, style="cross_fade"), "cycle_seconds": 10}
        refused = client.put("/v1/operator/scenes/long", json=body, headers=AUTH)
        assert (refused.status_code, refused.json()) == (
            422, {"error": "transition_too_long", "max_seconds": 5})
        assert "long" not in coordinator.runtime.read().export_state()["scenes"]
        later = client.post("/v1/operator/scenes/long/apply-now", json=body, headers=AUTH)
        assert (later.status_code, later.json()) == (
            422, {"error": "transition_too_long", "max_seconds": 5})
        assert "long" not in coordinator.runtime.read().export_state()["scenes"]
