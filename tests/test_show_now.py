"""Show now's end, pure (central/show_now.py; decision 0036, As built: slice 3)."""

import pytest
from pydantic import ValidationError

from central.show_now import (
    ShowNowEnd,
    ShowNowRefusal,
    ShowNowRefused,
    ShowNowRequest,
    frame_targets,
    resolve_end,
)

NOW = 1_000_000.0


def test_resolve_end_after_a_length_counts_from_centrals_now():
    assert resolve_end(ShowNowEnd(kind="after", seconds=3600), NOW, {}) == NOW + 3600


def test_resolve_end_night_off_is_the_earliest():
    """"Until Night off" stops at the chosen Frames' earliest next off; a Frame that turns off at no
    time ahead does not hold it back.
    Mutation probe: use `max` in `next_night_off` -> 900 is answered."""
    offs = {"hall": NOW + 900, "kitchen": NOW + 300, "den": None}
    assert resolve_end(ShowNowEnd(kind="night-off"), NOW, offs) == NOW + 300


def test_no_night_off_refused():
    """No chosen Frame turns off ahead: refused, never "until stopped" in its place.
    Mutation probe: return None -> nothing is raised."""
    with pytest.raises(ShowNowRefused) as refused:
        resolve_end(ShowNowEnd(kind="night-off"), NOW, {"hall": None, "den": None})
    assert refused.value.code is ShowNowRefusal.NO_NIGHT_OFF


def test_until_stopped_has_no_end():
    assert resolve_end(ShowNowEnd(kind="until-stopped"), NOW, {"hall": NOW + 5}) is None


@pytest.mark.parametrize("end", [{"kind": "after"}, {"kind": "night-off", "seconds": 60},
                                 {"kind": "after", "seconds": 59}, {"kind": "after", "seconds": 86_401}])
def test_an_end_reads_only_with_its_length(end):
    with pytest.raises(ValidationError):
        ShowNowEnd.model_validate(end)


def test_a_request_names_at_least_one_frame_and_its_targets_are_frames():
    with pytest.raises(ValidationError):
        ShowNowRequest.model_validate({"scene_id": "garden", "activation_id": "a", "frame_ids": [],
                                       "end": {"kind": "until-stopped"}})
    assert frame_targets(("hall", "den")) == {"frame:hall", "frame:den"}
