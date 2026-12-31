"""One call of one component's method on this Node's bus, by the Pi's own page (decision 0061): what a person
pressed there. It connects as the bus's `page` (contracts/node_link.py NODE_PAGE_USER), who may call the
methods of NODE_PAGE_METHODS and nothing else, so the server, not this module, refuses it every other."""
from __future__ import annotations

import asyncio
import contextlib
import logging

import nats
import nats.errors

from contracts.node_link import METHOD_TOKEN, NODE_BUS_URL, NODE_PAGE_USER
from nodeapi.envelope import SERVICE_ERROR_HEADER, caller_headers
from nodeapi.stored import BusAway

log = logging.getLogger(__name__)


async def ask_method(component: str, method: str, payload: bytes, *, url: str = NODE_BUS_URL, timeout: float) -> bytes:
    """The method's answer, in at most `timeout` seconds. BusAway when the bus or the component does not
    answer, or answers that the call failed; the call may have been carried out all the same."""
    try:
        async with asyncio.timeout(timeout):
            client = await nats.connect(servers=[url], user=NODE_PAGE_USER, password=NODE_PAGE_USER,
                                        allow_reconnect=False, connect_timeout=timeout, error_cb=_quiet)
            try:
                reply = await client.request(f"{component}.{METHOD_TOKEN}.{method}", payload, timeout=timeout,
                                             headers=caller_headers(NODE_PAGE_USER))
            finally:
                with contextlib.suppress(Exception):
                    await client.close()
    except (OSError, nats.errors.Error, TimeoutError) as error:
        log.info("%s.%s was not answered: %r", component, method, error)
        raise BusAway from error
    if SERVICE_ERROR_HEADER in (reply.headers or {}):
        raise BusAway
    return reply.data


async def _quiet(error: Exception) -> None:
    log.debug("ask_method: %r", error)


__all__ = ["ask_method"]
