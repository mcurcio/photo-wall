"""An Output report that answers the Output document in force, for a Node the tests speak for: its display
did what the document says, or did not. One home for the store tests and the browser's house."""
from __future__ import annotations

from typing import Any

from central.coordination import OutputLossLedger
from central.db import DatabaseTransactionClock
from central.infra.display_store import (
    DOCUMENT_STREAM,
    REPORT_STREAM,
    DisplayDocuments,
    DisplayWakes,
    OutputReportJudge,
)
from central.infra.node_link_store import PgLinkStores
from contracts.node_link import Pipe
from contracts.node_output import (
    DisplayIdentity,
    InForce,
    InForceKind,
    OutputReport,
    Power,
    PowerMethod,
    PowerResult,
    decode_output_document,
    encode_output_report,
    output_document_key,
)
from support.trial_bus import worker_trials


def report_judges() -> dict[str, OutputReportJudge]:
    """The display line's judge, as the worker wires it."""
    return {REPORT_STREAM: OutputReportJudge(DisplayWakes(), losses=OutputLossLedger())}


async def carried_out(db: Any, serial: str, output_id: str, display: DisplayIdentity, result: PowerResult,
                      power: Power) -> bytes:
    """The Output report of `serial` for the Output document that stands now: what it carries out (`power`,
    by the timetable the document holds) and how `display` answered (`result`)."""
    source = DisplayDocuments(PgLinkStores(db), DisplayWakes(), times=DatabaseTransactionClock(),
                              trials=worker_trials(db)).source(serial, Pipe.FLEET)
    document = decode_output_document((await source.documents(DOCUMENT_STREAM))[output_document_key(output_id)])
    return encode_output_report(OutputReport(
        output_id, True, display, (), (PowerMethod.DDC_CI,), PowerMethod.DDC_CI, document.change, result,
        InForce(InForceKind.TIMETABLE, power, None, None, None), None, current_mode=(1920, 1080)))
