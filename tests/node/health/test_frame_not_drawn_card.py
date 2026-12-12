"""Why a Frame is not drawn reaches the card on its screen, the whole way with no hardware: the real
Planner, Plan, Executor, the Player's own window (`PlayerService.frames_not_drawn`), ProbeResponder,
ProbeThread, the broker's judge and page, the chooser's reader and `CardChooser`."""
import hashlib
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest
from node.apps.test_player_state import RUNNING
from node.health.test_cards import snapshot
from node.test_node_probe_broker import statement
from support.frame_outputs import frame_output_of
from support.house_time import UTC_HOUSE
from support.packet_pair import packet_pair
from test_planner import FailingLines, binding, candidate, pool, propose, runtime
from test_player_probe_responder import FakeGLib

from appliance.apps.broker_runner import answer_broker_feed
from appliance.apps.probe import AppRunKey, ProbeTiming
from appliance.apps.probe_channel import ProbeThread
from appliance.display_host.layer_states import PortFacts, PortTimes, port_says, port_times
from appliance.feed import Feed
from appliance.health.cards import CardChooser
from appliance.health.runner import BrokerFeedReader
from central.runtime import Runtime
from contracts.models import Commit, Plan, PlayerConfiguration
from contracts.node_app_link import parse_node_probe_open
from contracts.node_faults import FAULTS, FIRST_PHOTO_WINDOW_MS
from contracts.time import ManualClock
from player.cache import Cache
from player.executor import Executor
from player.frame_black import OverdueReasons
from player.mainloop import MainLoopDispatcher
from player.probe_responder import ProbeResponder
from player.rendering import RecordingRenderer, UnavailableRenderer
from player.service import PlayerService
from player.show_clock import ShowClock

OUTPUT = "hdmi-1"
HELD = 600          # the plan is held this many seconds longer than projected: no renewal in these tests
RUN_KEY = AppRunKey(uuid4(), 101, 7, 1)
WINDOW = FIRST_PHOTO_WINDOW_MS
FAST = ProbeTiming(period_ms=50, miss_limit=2, startup_ms=150)
NO_CONTENT = "Photos paused — no photo for this Frame"
NOT_STARTED = "Photos paused — waiting for Central to start it"


class Statements(PlayerService):
    """The service's own statement of what is not drawn, over the wall's executor and renderer alone."""

    def __init__(self, wall) -> None:
        self.executor, self.renderer, self.clock = wall.executor, wall.renderer, wall.clock
        self._overdue_reasons = OverdueReasons()


class Wall:
    """A Player executing a Planner's projection, answering a broker's probes, judged by health."""

    def __init__(self, tmp_path, projection, *, player_id="player-one", renderer=None, output=OUTPUT):
        """`projection` None: no plan reached the Player; `renderer` None: a RecordingRenderer."""
        self.clock, self.now_ms = ManualClock(100), 0
        self.show_clock = ShowClock(self.clock.monotonic)
        if projection is not None:
            monotonic = self.clock.monotonic()
            self.show_clock.sample(server_time=projection.now, sent_monotonic=monotonic,
                                   received_monotonic=monotonic)
        self.renderer = RecordingRenderer() if renderer is None else renderer
        self.executor = Executor(player_id, Cache(tmp_path / "cache", 1 << 20), self.renderer, self.clock,
                                 self.show_clock)
        bound = (binding(output=output),)
        self.executor.accept_configuration(PlayerConfiguration(
            player_id=player_id, authority_epoch=1, configuration_revision=1, bindings=bound,
            enabled_outputs=(output,)))
        if projection is not None:
            proposal, until = projection.for_player(player_id), projection.valid_until + HELD

            def kept(parts):     # the first turn goes on to the plan's end
                return tuple(one.model_copy(update={"end": until}) for one in parts[:1])

            self.plan = Plan(plan_id="plan-1", revision=1, player_id=player_id, authority_epoch=1,
                             issued_at=projection.now, valid_from=projection.now,
                             valid_until=until, bindings=bound, layers=kept(proposal.layers),
                             unfilled=kept(proposal.unfilled))
            self.executor.accept_plan(self.plan)

        self.feed = Feed(512)
        self.player = statement(clock=lambda: self.now_ms)
        self.player.judge.turn(launched=RUN_KEY, current=RUN_KEY, record=RUNNING, now_ms=0)
        self.probes = ProbeThread(self.feed, heard=lambda fact: self.player.judge.heard(fact, self.now_ms),
                                  clock=lambda: self.now_ms, timing=FAST)
        self.glib = FakeGLib()
        self.player_end, self.broker_end = packet_pair()
        self.responder = ProbeResponder(MainLoopDispatcher(self.glib),
                                        frames_not_drawn=Statements(self).frames_not_drawn,
                                        connector=lambda _path: self.player_end)
        self.thread = threading.Thread(target=self.responder._channel, daemon=True)
        self.thread.start()
        parse_node_probe_open(self.broker_end.recv(9000))
        self.probes.adopt(self.broker_end, RUN_KEY)
        self.probes.publish_run(RUN_KEY)
        self.reader = BrokerFeedReader("broker", Path("/nonexistent/feed.sock"))
        self.reader._read = self._read
        self.output, self.chooser, self.times = output, CardChooser(FAULTS), PortTimes()
        self.shown(drawn=False)
        self.probes.step(self.now_ms)

    def exchange(self):
        """One probe turn: the broker sends, the Player answers on its queue, the broker reads."""
        self.pass_time(FAST.period_ms)
        self.probes.step(self.now_ms)
        deadline = time.monotonic() + 5
        while not self.glib.callbacks and time.monotonic() < deadline:
            time.sleep(.002)
        self.glib.run_idle()
        for _ in range(4):                      # one packet a pass: the answer, then the report
            self.probes.step(self.now_ms)
        self.player.state()
        self.reader.drain(self.chooser)
        assert self.reader.failures == 0, self.reader.last_failure

    def pass_time(self, ms):
        self.now_ms += ms
        self.clock.advance(ms / 1000)

    def _read(self, request):
        return {"accepted": True, **answer_broker_feed(self.feed, self.player, request)}

    def shown(self, *, drawn):
        """The display controller's pass: the Output handed to the run, and a picture on it or none."""
        facts = PortFacts(self.output, True, (1920, 1080), drawn=drawn, off=False, not_handed_off=None)
        self.times = port_times(facts, self.times, self.now_ms)
        self.chooser.ports(snapshot((self.output, port_says(facts, self.times, self.now_ms))))

    def secure_and_prepare(self):
        for layer in self.plan.layers:
            data = b"photo-" + layer.assignment_id.encode()
            assert self.executor.acquire(layer.assignment_id, [data], sha256=hashlib.sha256(data).hexdigest(),
                                         size=len(data))
        self.executor.prepare_imminent()

    def card(self, after_ms, *, drawn=False):
        """The card's lines `after_ms` later: time passes, the Player answers once more, every reader reads."""
        self.pass_time(after_ms - FAST.period_ms)
        self.exchange()
        self.shown(drawn=drawn)
        (instruction,) = self.chooser.instructions(self.now_ms, wall_ms=3_600_000 + self.now_ms)
        assert instruction.tint is (instruction.lines != ("", ""))
        return instruction.lines

    def close(self):
        self.probes.close()


@pytest.fixture
def walls(tmp_path):
    made = []

    def build(projection, **kwargs):
        directory = tmp_path / str(len(made))
        directory.mkdir()
        wall = Wall(directory, projection, **kwargs)
        made.append(wall)
        return wall

    yield build
    for wall in made:
        wall.close()


def unfilled_frames():
    return {"no photo fits": dict(assets=[candidate("wide", width=1920, height=1080)]),
            "the Source is empty": dict(pools={"holiday:1": pool()}),
            "the Scene line raises": dict(lines=FailingLines({"holiday:1": pool("holiday:1", candidate())})),
            "the screen is unknown": dict(frame_outputs={"left": frame_output_of("left", None)})}


@pytest.mark.parametrize("case", list(unfilled_frames()))
def test_a_frame_with_no_photo_it_can_show_says_so(walls, case):
    """Nothing at 119 s; at 121 s the code and when it began (01:00). Mutation probes: `ProbeThread`
    drops the packet; spans recorded only where the wall assignment left a slot unfilled."""
    wall = walls(propose(runtime(), **unfilled_frames()[case]))
    assert wall.plan.unfilled and not wall.plan.layers
    wall.exchange()
    assert wall.card(119_000) == ("", "")
    assert wall.card(2_000) == (f"{NO_CONTENT} · since 01:00", f"frame_no_content · Output {OUTPUT}")


def test_a_frame_with_no_active_run_names_no_photo(walls):
    """An empty plan for nothing wanted: the Player gives no reason, so the port alone speaks."""
    wall = walls(propose(Runtime(house=UTC_HOUSE)))
    assert not wall.plan.unfilled
    wall.exchange()
    assert wall.card(2 * WINDOW)[1] == f"nothing_to_show · Output {OUTPUT}"


def test_a_due_photo_with_no_start_grant_says_so_and_clears_when_drawn(walls):
    wall = walls(propose(runtime()))
    wall.secure_and_prepare()
    wall.exchange()
    assert wall.card(WINDOW + 1000) == (f"{NOT_STARTED} · since 01:00", f"frame_not_started · Output {OUTPUT}")
    readiness = wall.executor.readiness()
    wall.executor.accept_commit(Commit(plan_id=wall.plan.plan_id, revision=1, authority_epoch=1,
                                       readiness_sequence=readiness.sequence,
                                       assignment_ids=readiness.prepared, committed_at=wall.show_clock.now()))
    wall.executor.tick()
    assert wall.card(FAST.period_ms, drawn=True) == ("", "")


def test_a_player_whose_renderer_was_never_made_says_it_could_not_start_drawing(tmp_path, walls):
    """No plan yet either, and the Frame's port was handed to it and never drawn on. Mutation probe: drop
    the renderer fact from `frame_black` -> the card names the plan."""
    wall = walls(None, renderer=UnavailableRenderer())
    wall.exchange()
    assert wall.card(WINDOW + 1000)[1] == f"frame_no_renderer · Output {OUTPUT}"
    assert wall.player.document["notes"] == ["cannot_draw"]
