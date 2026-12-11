"""Why over PostgreSQL (Power and the week: slice T `frame_why`, slice S3 `week`).

One transaction per answer, one clock: Runtime is projected (never advanced or saved) at
max(the clock's now, the stored Runtime's now), and the same instant is the timetable's `now`, so
content and power are explained at one moment.
"""
from __future__ import annotations

from collections.abc import Collection
from datetime import date
from typing import Any

from central.db import Database, TransactionClock
from central.house_time.model import HouseTime
from central.infra.display_store import FramePowerFacts, power_facts_in, power_facts_of_frames_in
from central.infra.house_store import house_time_in
from central.infra.power_store import power_policy_in
from central.power.model import PowerPolicy
from central.power.timetable import Timetable, frame_timetable, hold_in_force
from central.runtime import Program, Scene
from central.runtime_store import RuntimeStore
from central.why.explain import content_why, kept_out, power_why
from central.why.model import FrameWhy, PowerWhy, Week
from central.why.ports import WhyRefused
from central.why.week import week
from contracts.node_output import Power


def frame_power(frame_id: str, facts: FramePowerFacts, policy: PowerPolicy, house: HouseTime,
                now: float) -> tuple[PowerWhy | None, Timetable | None]:
    """`power_why` (central/why/explain.py) of one Frame's facts at `now`, with the timetable it was
    worked out from; (None, None) for a Frame bound to no port. The one composition: Why, a Frame's
    status (central/infra/frame_status_store.py) and Hardware (`wanted_powers_in`) all read it."""
    if not facts.bound:
        return None, None
    timetable = frame_timetable(frame_id, policy, house, now)
    return power_why(timetable=timetable, hold=hold_in_force(frame_id, policy, now), test=facts.test,
                     document=facts.document, report=facts.report, house=house, now=now), timetable


def wanted_powers_in(conn: Any, frames: Collection[str], *, now: float) -> dict[str, Power]:
    """Whether Central wants the Display of each of `frames` on or off now, in the caller's
    transaction, at `now` of the clock the holds are stamped by (the database's); a Frame bound to no
    port, or unknown, is absent."""
    if not frames:
        return {}
    facts, policy, house = power_facts_of_frames_in(conn), power_policy_in(conn, now), house_time_in(conn)
    found = {}
    for frame_id in frames:
        why = frame_power(frame_id, facts[frame_id], policy, house, now)[0] if frame_id in facts else None
        if why is not None:
            found[frame_id] = why.wanted
    return found


class PgWhy:
    """central.why.ports WhyQueries over PostgreSQL."""

    def __init__(self, db: Database, *, times: TransactionClock) -> None:
        self._db, self._times = db, times

    def frame_why(self, frame_id: str) -> FrameWhy:
        with self._db.transaction() as conn:
            facts = power_facts_in(conn, frame_id)
            if facts is None:
                raise WhyRefused("unknown_frame", 404)
            runtime = RuntimeStore.read_in(conn)
            state = runtime.export_state()
            now = max(self._times.now_in(conn), state["now"] if state["now"] is not None else float("-inf"))
            policy = power_policy_in(conn, now)
        house = runtime.house
        programs = {program_id: Program.model_validate(program) for program_id, program in state["programs"].items()}
        scenes = {scene_id: Scene.model_validate(scene) for scene_id, scene in state["scenes"].items()}
        projection = runtime.operator_projection(now)
        content = content_why(projection.current, frame_id, programs=programs,
                              refused=kept_out(projection, programs, scenes, frame_id))
        power, _ = frame_power(frame_id, facts, policy, house, now)
        return FrameWhy(frame_id=frame_id, content=content, power=power)

    def week(self, first_day: date) -> Week:
        with self._db.transaction() as conn:
            runtime = RuntimeStore.read_in(conn)
            policy = power_policy_in(conn, self._times.now_in(conn))
            frame_ids = tuple(row["id"] for row in conn.execute("SELECT id FROM frames").fetchall())
        state = runtime.export_state()
        chosen = state["default_scene"]
        return week(programs={program_id: Program.model_validate(program)
                              for program_id, program in state["programs"].items()},
                    plays=runtime.program_windows_between,
                    default_scene_id=None if chosen is None else chosen["scene_id"], policy=policy,
                    frame_ids=frame_ids, house=runtime.house, first_day=first_day)


__all__ = ["PgWhy", "frame_power", "wanted_powers_in"]
