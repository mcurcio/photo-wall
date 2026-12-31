"""Whether Central answers this Pi, asked by the page itself (decision 0055; 0038: whether Central is
reached is each reader's own fact). It asks the address this start of the Node was given for Central's
identity (uplink.locate), so a proxy's error page or another machine is never taken for Central.

A visitor never waits for it and never sets its pace: at most one ask runs, on its own thread, and an
answer stands for ASK_EVERY. An ask that takes longer than PATIENCE reads as no answer until it ends."""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final

from appliance.page.view import CentralAnswer
from uplink.causes import UplinkError
from uplink.locate import locate
from uplink.origin import Origin
from uplink.transport import HttpTransport
from uplink.trust import Trust

log = logging.getLogger(__name__)

# Written by the handoff stage once the Node knows where Central is (appliance/boot/node_bootstrap.py
# `materialize_handoff`); world-readable, and it holds no secret.
PUBLIC_CONFIG: Final = Path("/etc/photo-wall/public.json")
ASK_EVERY: Final = 15.0
PATIENCE: Final = 5.0


class CentralCheck:
    """`origin`: where Central is now (None: not known). `ask`: True when Central answers there."""

    def __init__(self, origin: Callable[[], Origin | None], ask: Callable[[Origin], bool], *,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self._origin, self._ask, self._monotonic = origin, ask, monotonic
        self._lock = threading.Lock()
        self._asked: float | None = None       # when the ask under way began; None: none is
        self._answer: tuple[float, bool] | None = None

    def answer(self) -> CentralAnswer:
        """The newest answer; starts an ask when it is old. Never blocks."""
        with self._lock:
            now = self._monotonic()
            if self._asked is None and (self._answer is None or now - self._answer[0] >= ASK_EVERY):
                origin = self._origin()
                if origin is None:
                    return CentralAnswer.NO_ADDRESS
                self._asked = now
                threading.Thread(target=self._run, args=(origin,), name="page-central", daemon=True).start()
            if self._asked is not None and now - self._asked >= PATIENCE:
                return CentralAnswer.NO_ANSWER
            if self._answer is None:
                return CentralAnswer.ASKING
            return CentralAnswer.ANSWERS if self._answer[1] else CentralAnswer.NO_ANSWER

    def _run(self, origin: Origin) -> None:
        answered = False
        try:
            answered = self._ask(origin)
        except Exception:                      # a page that shows no answer, never a thread that ends unheard
            log.exception("asking Central")
        finally:
            with self._lock:
                self._answer, self._asked = (self._monotonic(), answered), None


def central_origin(path: Path = PUBLIC_CONFIG) -> Origin | None:
    """Where this start of the Node was told Central is; None when it was not, or that cannot be read."""
    try:
        return Origin.parse_root(json.loads(path.read_text(encoding="utf-8"))["central_origin"])
    except (OSError, ValueError, KeyError, TypeError, UplinkError):
        return None


def central_answers(origin: Origin) -> bool:
    try:
        locate(origin, transport=HttpTransport(trust=Trust.public()))
    except UplinkError as error:
        log.info("Central does not answer: %s", error.cause.name)      # its name, never its address
        return False
    return True


__all__ = ["ASK_EVERY", "PATIENCE", "PUBLIC_CONFIG", "CentralCheck", "central_answers", "central_origin"]
