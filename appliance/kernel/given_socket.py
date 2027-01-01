"""The listening socket systemd gives a program it starts at the first connection (sd_listen_fds)."""
from __future__ import annotations

import contextlib
import socket
from collections.abc import Mapping


def systemd_listener(environment: Mapping[str, str], pid: int) -> socket.socket:
    """The one socket systemd passed (sd_listen_fds): file descriptor 3. RuntimeError("no_given_socket") when
    this program was not started with exactly one."""
    if environment.get("LISTEN_PID") != str(pid) or environment.get("LISTEN_FDS") != "1":
        raise RuntimeError("no_given_socket")
    listener = socket.socket(fileno=3)
    with contextlib.suppress(OSError):
        listener.set_inheritable(False)
    return listener


__all__ = ["systemd_listener"]
