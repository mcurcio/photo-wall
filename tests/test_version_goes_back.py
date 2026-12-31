"""A version that does not come up goes back (decision 0053): the watch and the boot offer, through
Central's real routes, with what the Node states heard as Central hears it.

Mutation probes, each fails a row here: STARTING judged as down -> the slow start; go_back without the lock's
recheck -> the Install meanwhile; `_ready` dropped from `_never_ran_well_in` -> the undownloaded release;
CANNOT_DRAW counted as well -> the release that cannot draw; `step` answering None -> the idle wall;
`running` dropped from it -> the requests in a running Node's name; `kept` without proven -> the keep set."""
from __future__ import annotations

import pytest
from support.node_statements import (
    forget_central_mirror,
    node_says,
    node_state,
    on_the_hub,
    player_says,
    player_state,
    read_by_central,
)
from test_node_release_catalog import store_files
from test_player_versions import (  # noqa: F401 (wall is a fixture)
    DEVICE,
    HEADERS,
    A,
    B,
    _install,
    _offer,
    _pis,
    _reboots,
    wall,
)

from central.coordination import Advance
from central.fleet.fleet_look import fleet_look_in
from central.fleet.problems_seen import problems_seen
from central.fleet.version_proof import (
    DOWN_SECONDS,
    STARTING_SECONDS,
    WELL_SECONDS,
)
from central.infra.node_releases import wanted_deployments
from central.infra.version_watch import GAP_SECONDS, LOOK_SECONDS, VersionWatch
from central.scheduler import (
    SCHEDULER_IDLE_SECONDS,
    JobName,
    Scheduler,
    SchedulerFacts,
    SchedulerStatus,
)
from contracts.layers import PlayerNote, PlayerStopped, PlayerWord

pytestmark = pytest.mark.db

GOOD, BAD = "v2.0.0", "v2.1.0"


class House:
    """A's Node, and Central's watch of it."""

    def __init__(self, registry, client) -> None:
        self.registry, self.client = registry, client
        self.watch = VersionWatch(registry.db, registry.clock, client.app.state.player_versions, self.scheduler)

    def scheduler(self) -> SchedulerFacts:
        return SchedulerFacts(SchedulerStatus.OK, {}, self.registry.clock.utc())

    def says(self, version: str | None, word: PlayerWord = PlayerWord.RUNNING, **player) -> None:
        on_the_hub(self.registry, A)
        read_by_central(self.registry, A)
        if version is not None:
            node_says(self.registry, node_state(A, version=version))
            player_says(self.registry, A, player_state(word, **player))

    def watched(self, seconds: float) -> int:
        """Look every LOOK_SECONDS for `seconds`; how much it did."""
        done = self.watch.look()
        for _ in range(int(seconds // LOOK_SECONDS)):
            self.registry.clock.advance(LOOK_SECONDS)
            done += self.watch.look()
        return done

    def row(self) -> dict:
        with self.registry.db.transaction() as conn:
            return conn.execute(
                "SELECT v.tag AS version, p.tag AS proven, w.tag AS went_back, d.went_back_because AS because, "
                "d.previous_deployment_id AS previous, d.install FROM devices d "
                "JOIN node_releases v ON v.deployment_id=d.deployment_id "
                "LEFT JOIN node_releases p ON p.deployment_id=d.proven_deployment_id "
                "LEFT JOIN node_releases w ON w.deployment_id=d.went_back_from WHERE device_id=%s", (DEVICE,)).fetchone()


@pytest.fixture
def house(registry, wall):  # noqa: F811
    """A ran well on GOOD, then BAD was put on the wall and A has started on it."""
    client, *_ = wall
    house = House(registry, client)
    assert _install(client, A, GOOD).status_code == 200
    _offer(client, A)
    with registry.db.transaction() as conn:
        conn.execute("UPDATE devices SET install=NULL, install_request_id=NULL")
        conn.execute("DELETE FROM procrastinate_jobs")
        conn.execute("DELETE FROM events")
    house.says(GOOD)
    assert house.watched(WELL_SECONDS) == 1 and house.row()["proven"] == GOOD
    registry.clock.advance(LOOK_SECONDS)
    assert client.put("/v1/operator/releases/wall", json={"version": BAD}, headers=HEADERS).status_code == 200
    on_the_hub(registry, A, linked=False)
    assert _offer(client, A).base.tag == BAD
    return house


def test_a_version_that_runs_well_becomes_the_one_to_go_back_to(house):
    house.says(BAD)
    assert house.watched(WELL_SECONDS) == 1
    row = house.row()
    assert (row["version"], row["proven"], row["went_back"]) == (BAD, BAD, None)
    house.says(BAD, PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED)       # a fault later on is no upgrade's
    assert house.watched(DOWN_SECONDS * 2) == 0 and house.row()["version"] == BAD


@pytest.mark.parametrize("word, player, because", [
    (PlayerWord.STOPPED, {"why_stopped": PlayerStopped.COULD_NOT_START}, "player_down"),
    (PlayerWord.NOT_RESPONDING, {}, "player_down"),
    (PlayerWord.CANT_TELL, {}, "player_down"),
    (PlayerWord.RUNNING, {"notes": (PlayerNote.CANNOT_DRAW,)}, "cannot_draw")])
def test_a_player_that_is_down_on_the_new_version_goes_back_and_restarts(house, word, player, because):
    house.says(BAD, word, **player)
    assert house.watched(DOWN_SECONDS - LOOK_SECONDS) == 0
    assert house.watched(LOOK_SECONDS) == 1
    row = house.row()
    assert row == {"version": GOOD, "proven": GOOD, "went_back": BAD, "because": because, "previous": None, "install": "restarting"}
    assert [(each["reason"], each["by"]) for each in _reboots(house.registry)] == [(f"install:{GOOD}", "central")]
    assert house.watched(DOWN_SECONDS * 2) == 0                                  # once: it is on what it ran well on
    page = _pis(house.client)[A]["went_back"]
    assert (page["version"], page["because"]) == (BAD, because)
    assert _install(house.client, A, BAD).status_code == 200                     # a person may choose it again
    assert _pis(house.client)[A]["went_back"] is None


def test_a_slow_start_is_left_alone_until_no_start_takes_that_long(house):
    house.says(BAD, PlayerWord.STARTING_UP)
    assert house.watched(STARTING_SECONDS - LOOK_SECONDS) == 0
    assert house.watched(LOOK_SECONDS) == 1 and house.row()["because"] == "start_unfinished"


def test_nothing_is_judged_of_a_node_not_heard_or_not_on_it_yet_or_not_watched(house):
    house.says(GOOD, PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED)       # still on the old version
    assert house.watched(DOWN_SECONDS * 2) == 0
    house.says(BAD, PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED)
    on_the_hub(house.registry, A, linked=False)
    assert house.watched(DOWN_SECONDS * 2) == 0
    on_the_hub(house.registry, A)
    assert house.watched(DOWN_SECONDS - LOOK_SECONDS) == 0
    house.registry.clock.advance(GAP_SECONDS + 1)                                # nobody looked: counted again
    assert house.watched(DOWN_SECONDS - LOOK_SECONDS) == 0
    assert house.row()["version"] == BAD


def test_a_node_that_says_nothing_of_itself_is_never_known_to_run_well(house):
    forget_central_mirror()
    house.says(None)
    assert house.watched(3600) == 0 and house.row()["proven"] == GOOD


class Idle:
    """A coordinator with nothing due."""

    def advance(self) -> Advance:
        return Advance(projection=None, failures=(), wake_at=None)


@pytest.mark.parametrize("word, version, proven", [(PlayerWord.STOPPED, GOOD, GOOD), (PlayerWord.RUNNING, BAD, BAD)])
def test_it_is_judged_on_a_wall_with_nothing_else_due(house, word, version, proven):
    clock = house.registry.clock
    scheduler = Scheduler(Idle(), lambda _requests: 0, clock, status=lambda: 0, retentions={}, versions=house.watch.step)
    clock.advance(LOOK_SECONDS)
    house.says(BAD, word, **({"why_stopped": PlayerStopped.ENDED} if word is PlayerWord.STOPPED else {}))
    for _ in range(40):
        clock.advance(max(0.0, scheduler.tick() - clock.utc()) + 0.05)      # the loop's own work comes on top
    assert scheduler.health().steps[JobName.VERSIONS].status == "ok"
    row = house.row()
    assert (row["version"], row["proven"]) == (version, proven)
    house.says(version)
    clock.advance(LOOK_SECONDS)
    assert scheduler.tick() - clock.utc() == SCHEDULER_IDLE_SECONDS              # nothing is judged any more


def test_a_verdict_that_cannot_be_kept_is_tried_again_at_once(house, monkeypatch):
    house.says(BAD, PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED)
    assert house.watched(DOWN_SECONDS - LOOK_SECONDS) == 0
    house.registry.clock.advance(LOOK_SECONDS)
    with monkeypatch.context() as broken:
        broken.setattr(house.watch._versions, "go_back", lambda *_: 1 / 0)
        for _ in range(3):
            with pytest.raises(ZeroDivisionError):
                house.watch.look()
            house.registry.clock.advance(1)
    assert house.watch.look() == 1


def test_a_look_that_failed_is_no_watching(house, monkeypatch):
    house.says(BAD, PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED)
    house.watch.look()
    with monkeypatch.context() as broken:
        broken.setattr("central.infra.version_watch.unproven_in", lambda _conn: 1 / 0)
        for _ in range(int(DOWN_SECONDS // LOOK_SECONDS) + 1):
            house.registry.clock.advance(LOOK_SECONDS)
            with pytest.raises(ZeroDivisionError):
                house.watch.look()
    assert house.watched(DOWN_SECONDS - LOOK_SECONDS) == 0 and house.watched(LOOK_SECONDS) == 1


def test_a_node_that_starts_twice_and_never_runs_well_is_offered_the_last_good_version(house, wall):  # noqa: F811
    client = house.client
    on_the_hub(house.registry, A, linked=False)
    house.registry.clock.advance(30)
    assert _offer(client, A).base.tag == BAD                                     # the second start
    house.registry.clock.advance(30)
    assert _offer(client, A).base.tag == GOOD
    row = house.row()
    assert (row["version"], row["went_back"], row["because"], row["install"]) == (GOOD, BAD, "never_started", None)
    assert _offer(client, A).base.tag == GOOD


def test_starts_while_central_still_downloads_the_release_do_not_count(house, wall):  # noqa: F811
    client, world, uploads, _ = wall
    house.registry.clock.advance(1)
    client.put("/v1/operator/releases/wall", json={"version": "v2.2.0"}, headers=HEADERS)
    on_the_hub(house.registry, A, linked=False)
    assert [_offer(client, A).base.tag for _ in range(4)] == ["v2.2.0"] * 4
    store_files(world, uploads["v2.2.0"])
    offered = []
    for _ in range(3):
        house.registry.clock.advance(30)
        offered.append(_offer(client, A).base.tag)
    assert offered == ["v2.2.0", "v2.2.0", GOOD]


def test_boot_requests_in_the_name_of_a_node_that_runs_change_nothing(house):
    house.says(GOOD)                                                             # it waits for its turn of the update
    for _ in range(5):
        house.registry.clock.advance(1)
        assert _offer(house.client, A).base.tag == BAD
    on_the_hub(house.registry, A, linked=False)
    house.registry.clock.advance(30)
    assert _offer(house.client, A).base.tag == BAD                               # its own start is the first that counts
    assert house.row()["version"] == BAD


def test_a_new_node_has_nothing_to_go_back_to(house):
    assert [_offer(house.client, B).base.tag for _ in range(4)] == [BAD] * 4


def test_a_version_chosen_meanwhile_is_never_overwritten(house):
    with house.registry.db.transaction() as conn:
        judged = conn.execute("SELECT deployment_id FROM devices WHERE device_id=%s", (DEVICE,)).fetchone()["deployment_id"]
    assert _install(house.client, A, "v2.2.0").status_code == 200
    versions = house.client.app.state.player_versions
    assert not versions.go_back(DEVICE, judged, "player_down") and not versions.proved(DEVICE, judged)
    row = house.row()
    assert (row["version"], row["proven"]) == ("v2.2.0", GOOD)


def test_the_version_to_go_back_to_stays_downloaded(house):
    house.client.put("/v1/operator/releases/wall", json={"version": "v2.2.0"}, headers=HEADERS)
    with house.registry.db.transaction() as conn:
        proven = conn.execute("SELECT proven_deployment_id AS id FROM devices WHERE device_id=%s", (DEVICE,)).fetchone()["id"]
        wanted = wanted_deployments(conn)
        assert proven in wanted.deployments and wanted.proven == {proven} and proven not in wanted.previous


def test_a_person_is_told_for_a_day(house):
    house.says(BAD, PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED)
    house.watched(DOWN_SECONDS)

    def found() -> list[tuple[str, str]]:
        with house.registry.db.read_snapshot() as conn:
            look = problems_seen(fleet_look_in(conn, house.scheduler(), now=house.registry.clock.utc()), (), house.scheduler())
        return [(each.title, each.text) for key, each in look.wrong.items() if key.code == "went_back"]
    (title, text), = found()
    assert title.endswith("went back to its earlier version") and text.startswith(f"{BAD} did not come up")
    house.registry.clock.advance(86401)
    assert found() == []
