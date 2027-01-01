"""The page process (photo-wall-page.service, decision 0055): wires one reading of the Node's bus, one press
(decision 0061), the question to Central and the server. Started by systemd at a visit to NODE_PAGE_PORT, as a user of its own;
it ends when nobody looks."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Final

from appliance.kernel.clock import boottime_ms, wall_clock_state
from appliance.kernel.given_socket import systemd_listener
from appliance.page.central import CentralCheck, central_answers, central_origin
from appliance.page.html import page_html
from appliance.page.server import PageServer
from appliance.page.statements import DISPLAY_LINE, HISTORY, LATEST, statements
from appliance.page.view import NodeClock, page_view
from contracts.node_link import NODE_BUS_URL
from contracts.node_output import Power
from contracts.node_press import (
    HOLD_METHOD,
    PressAsk,
    PressOutcome,
    decode_press_answer,
    encode_press_ask,
)
from nodeapi.ask import ask_method
from nodeapi.stored import BusAway, read_stored

READ_SECONDS: Final = 3.0      # the longest one reading of the bus may take
PRESS_SECONDS: Final = 3.0     # the longest a press waits for the display program


def node_clock() -> NodeClock:
    now = time.time()
    return NodeClock(now=now, started=now - boottime_ms() / 1000, is_set=wall_clock_state() == "synchronised")


async def draw(central: CentralCheck, *, url: str = NODE_BUS_URL) -> bytes:
    """The page now. A bus that is away is a page that says so."""
    answer = central.answer()
    try:
        stated = statements(await read_stored(LATEST, HISTORY, url=url, timeout=READ_SECONDS))
    except BusAway:
        stated = None
    return page_html(page_view(stated, answer, node_clock()))


async def press(power: Power | None, *, url: str = NODE_BUS_URL) -> bool:
    """Ask the display program to hold this Pi's Frames on or off, or to resume the schedule: whether it did."""
    try:
        answer = decode_press_answer(await ask_method(DISPLAY_LINE, HOLD_METHOD, encode_press_ask(PressAsk(power=power)),
                                                      url=url, timeout=PRESS_SECONDS))
    except (BusAway, ValueError):
        return False
    return answer.outcome is PressOutcome.TAKEN


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    central = CentralCheck(central_origin, central_answers)
    asyncio.run(PageServer(lambda: draw(central), press).serve(systemd_listener(dict(os.environ), os.getpid())))


if __name__ == "__main__":
    main()


__all__ = ["PRESS_SECONDS", "READ_SECONDS", "draw", "main", "node_clock", "press"]
