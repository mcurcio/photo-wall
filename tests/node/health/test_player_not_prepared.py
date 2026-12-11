"""During the download, and when the preparation failed, the broker now speaks for the Player (decision 0038).
The card, the verdict and so the Frame's cause stay what they were when it did not run yet: the Output's own
`screen_not_told` (N3 is open: no Frame word changes)."""
from __future__ import annotations

import pytest
from node.player_statement import statement

from appliance.health import runner
from appliance.health.judge import SCREEN_NOT_TOLD
from contracts.node_faults import FAULTS

WINDOW = FAULTS[SCREEN_NOT_TOLD].raise_window_ms
DARK = [{"output_id": "HDMI-A-1", "connected": True, "admitted": None, "offered": None, "holding": False,
         "not_handed_off": "no_run", "power": "on"}]


def seen(*stated: dict):
    """What the judge shows at each turn while the broker states each of `stated` (none: it does not run)."""
    judge, shown = runner.shipped_judge(), []
    for now in (0, WINDOW - 1, WINDOW, WINDOW + 60_000):
        judge.observe_outputs(DARK, now)
        for each in stated:
            judge.observe_player(each, now)
        verdict = judge.verdict(now)
        shown.append((verdict.conditions, verdict.outputs, judge.instructions(now, wall_ms=now)))
    return shown


@pytest.mark.parametrize("stated", [statement("starting_up"), statement("stopped", why="not_prepared")],
                         ids=["downloading", "not prepared"])
def test_the_screen_keeps_its_own_cause(stated):
    """Mutation probe: raise `app_absent` for a Player that was not prepared -> its card takes the screen."""
    assert seen(stated) == seen()
    assert seen()[-1][1][0].card == SCREEN_NOT_TOLD


def test_a_player_that_could_not_start_still_has_its_card():
    assert seen(statement("stopped", why="could_not_start"))[-1][1][0].card == "app_absent"
