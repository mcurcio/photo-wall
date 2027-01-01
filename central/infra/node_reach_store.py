"""Which Pis do not hold what Central asks them to keep (decisions 0059 and 0060).

Central keeps no copy per Pi: what a Pi is to keep is worked out from what is stored, here as in the documents
Central sends (central/infra/display_store.py `output_documents`), and Central's link puts it again on a Pi
whose bus started anew, so a Pi Central boots has it back with its first link.

`PgPowerReach` (the power setup) and `PgPictureReach` (the displays' pictures) each compare that with what a Pi
states it holds, read from the Pi's own statement (central/infra/node_link_latest.py, decision 0042). One
rule, `_unreached`, says of every Pi with a Frame that lacks something:

- offline (`node_reach`): listed, whatever it last stated is older or not known (Central started since);
- online and stating something else: listed as not taken yet;
- online and stating none: an older release, or one that could not read it, which follows the documents Central
  sends it: not listed;
- Central cannot tell whether it reaches the Pi: listed, unless no hub is set up.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final

from central.db import Database, TransactionClock
from central.fleet.node_bus_presence import bus_links_in, node_reach
from central.fleet.node_names import node_names_in
from central.infra.house_store import house_time_in
from central.infra.kept_picture_rows import frame_pictures_in
from central.infra.node_link_latest import latest_values_in, stated_values
from central.infra.power_store import power_policy_in
from central.node_reach import UnreachedNode, UnreachedWhy
from contracts.node_kept_pictures import KEPT_PICTURES_KEY, KeptPictures, decode_stated_pictures
from contracts.node_power import POWER_SETUP_KEY, PowerSetup, decode_held_setup
from rules.kept_pictures import same_pictures
from rules.power_setup import same_setup, setup_of

_DISPLAY_LINE: Final = "display"


class PgPowerReach:
    """central.node_reach NodeReach for Night off, the house's time and the holds: a setup concerns every
    Frame of its Pi."""

    def __init__(self, db: Database, *, times: TransactionClock) -> None:
        self._db, self._times = db, times

    def unreached(self) -> tuple[UnreachedNode, ...]:
        with self._db.transaction() as conn:
            now = self._times.now_in(conn)
            frames: dict[str, list[str]] = {}
            for row in conn.execute("SELECT f.id, f.device_id FROM frames f JOIN devices d ON d.device_id=f.device_id "
                                    "WHERE d.retired_at IS NULL ORDER BY f.device_id, f.id").fetchall():
                frames.setdefault(row["device_id"], []).append(row["id"])
            policy, house = power_policy_in(conn, now), house_time_in(conn)

            def lacking(device_id: str, setup: PowerSetup | None) -> Sequence[str]:
                frame_ids = frames[device_id]
                taken = setup is not None and same_setup(setup, setup_of(policy, house, frame_ids, now), now)
                return () if taken else frame_ids

            return _unreached(conn, frames, POWER_SETUP_KEY, decode_held_setup, lacking)


class PgPictureReach:
    """central.node_reach NodeReach for the displays' pictures: each concerns the Frame its display shows."""

    def __init__(self, db: Database, *, times: TransactionClock) -> None:
        self._db, self._times = db, times

    def unreached(self) -> tuple[UnreachedNode, ...]:
        with self._db.transaction() as conn:
            now = self._times.now_in(conn)
            asked = frame_pictures_in(conn, now)

            def lacking(device_id: str, pictures: KeptPictures | None) -> Sequence[str]:
                kept = {} if pictures is None else {each.output_id: each for each in pictures.displays}
                return [frame_id for frame_id, picture in asked[device_id].items()
                        if (there := kept.get(picture.output_id)) is None
                        or not same_pictures(KeptPictures((there,)), KeptPictures((picture,)), now)]

            return _unreached(conn, asked, KEPT_PICTURES_KEY, decode_stated_pictures, lacking)


def _unreached[T](conn: Any, asked: Mapping[str, object], key: str, decode: Callable[[bytes], T | None],
                  lacking: Callable[[str, T | None], Sequence[str]]) -> tuple[UnreachedNode, ...]:
    """The module's rule over the Pis of `asked`, by device id: `lacking` names a Pi's Frames without what is
    stored now, from the value it states under `key` (None: none)."""
    if not asked:
        return ()
    links, names = bus_links_in(conn, asked), node_names_in(conn)
    stated = stated_values(latest_values_in(conn, _DISPLAY_LINE, key, of_players=False), decode, key)
    found = []
    for device_id in sorted(asked):
        _, held = stated.get(device_id, (None, None))
        frame_ids = lacking(device_id, held)
        if not frame_ids:
            continue
        link = links[device_id]
        reach = node_reach(link)
        why: UnreachedWhy = "offline" if reach == "offline" else "waiting" if reach == "online" else "cant-tell"
        if (why == "waiting" and held is None) or link["hub"] == "no_hub":
            continue
        found.append(UnreachedNode(device_id=device_id, name=names[device_id].called, frame_ids=tuple(frame_ids), why=why))
    return tuple(found)


__all__ = ["PgPictureReach", "PgPowerReach"]
