"""The Node bus as a local client and the kernel see it (E3c, E3e): run by the node-pid1 `success` and
`join` legs inside the PID1 container (`python3 -I -B node_pid1_bus_probe.py info|birth|player|ports|fill|wall 4222`)
and imported by the bus integration tests. Stdlib only at import.

`info` prints {"server_name", "jetstream", "listen"}: the server's own INFO line from
127.0.0.1:<port>, and every address listening on that TCP port in /proc/net/tcp and /proc/net/tcp6.

`birth` prints {"birth", "node", "epoch"}: the host component's `birth` and the Node's own statement
(`node`) from its state bucket and that bucket's epoch, read with python3-nats and the `nodeapi` HostCore's launcher runs
(its installed PATH first on sys.path, `host_core_path`), so it also proves the packages' copy
imports on the Node's python3.

`player` prints {"player"}: the Player's statement as the broker's line holds it (decision 0038,
`contracts.node_player.PlayerState`), None while there is none.

`ports` prints {"port-<id>" and "display-<id>": statement}: what the display line holds of each HDMI port and
its Display (`contracts.node_ports`), the ones it holds.

`wall` prints {"value"}: as every wall reader does at attach, it creates the Node's WALL mirror when it
is absent (`nodeapi.buffers.wall_mirror_config`, create only), then reads the mirror's latest value of
the wall key WALL_KEY (None while the mirror holds none), with python3-nats and HostCore's nodeapi.

`output <id>` prints {"change", "binding"}: the Output document Central wrote for Output <id> on the
Node's display line (its desired bucket, `contracts.node_output.output_document_key`), as the Display
Host reads it: its change and its Frame binding ({"frame_id", "generation", "configuration_revision"},
or None unbound); {"change": None, "binding": None} while there is none.

`fill` prints {"sent", "ended"}: with the same nats-py, it fills the bus's own memory streams (every
stream the Node's components declared, each to its cap, round robin) with FILL_MESSAGE-byte
messages, FILL_PASSES times FILL_BYTES in all, until the server ends the connection (`ended`, the
error's type): a bus under a lowered memory cap is OOM-killed (the `success` leg). It adds no stream:
the components' lines take every stream and byte the bus allows (contracts.node_link NODE_MAX_STREAMS,
NODE_STORE_BYTES), and the OOM restarts the bus empty anyway.
"""
from __future__ import annotations

import ast
import ipaddress
import json
import socket
import sys
from pathlib import Path

LISTEN = "0A"   # TCP_LISTEN in /proc/net/tcp's `st` column
HOST_CORE = Path("/usr/lib/photo-wall/node/host-core/__main__.py")   # its launcher
HOST_STATE = "KV_state_host"
# The induced OOM: the declared lines' streams filled in small messages, whose heap per stored byte
# is the largest (erratum E-E3C-S2-1); FILL_PASSES times FILL_BYTES sent in all.
FILL_TOKEN = "probe"
FILL_BYTES = 8 * 1024 * 1024
FILL_MESSAGE = 1024
FILL_PASSES = 4
WALL_KEY = "timing"   # the one key of Central's placeholder wall table (central.node_bus_wiring.WALL_TABLE)


def host_core_path() -> None:
    """HostCore's launcher PATH (its literal constant, read without running it) first on
    sys.path, when the launcher is installed (inside the PID1 container; the bus integration
    tests import this module on the host)."""
    if HOST_CORE.is_file():
        sys.path[:0] = next(ast.literal_eval(node.value) for node in ast.parse(HOST_CORE.read_text()).body
                            if isinstance(node, ast.AnnAssign) and node.target.id == "PATH")


def server_info(port: int, host: str = "127.0.0.1", timeout: float = 5.0) -> dict:
    """The JSON of the INFO line a NATS server sends a new client first."""
    with socket.create_connection((host, port), timeout=timeout) as connection:
        line = connection.makefile("rb").readline(1024 * 1024)
    verb, _, body = line.decode().partition(" ")
    if verb != "INFO":
        raise ValueError(f"not a NATS INFO line: {line[:64]!r}")
    return json.loads(body)


def _address(text: str) -> str:
    # The kernel prints each 32-bit word of the address in host byte order.
    raw = bytes.fromhex(text)
    words = b"".join(raw[index:index + 4][::-1] for index in range(0, len(raw), 4))
    return str(ipaddress.ip_address(words))


def listen_addresses(port: int, proc: Path = Path("/proc/net")) -> list[str]:
    """Every local address with a LISTEN socket on `port`, IPv4 and IPv6, sorted."""
    found = set()
    for name in ("tcp", "tcp6"):
        table = proc / name
        if not table.exists():
            continue
        for row in table.read_text().splitlines()[1:]:
            local, state = row.split()[1], row.split()[3]
            address, _, hexport = local.partition(":")
            if state == LISTEN and int(hexport, 16) == port:
                found.add(_address(address))
    return sorted(found)


async def host_state(client) -> dict:
    """{"birth", "node", "epoch"} of the host's state bucket through a connected nats-py `client`;
    raises nats.js.errors.NotFoundError while the bucket or a key is absent."""
    from nodeapi.epoch import stream_epoch

    jetstream = client.jetstream()
    bucket = await jetstream.key_value(HOST_STATE.removeprefix("KV_"))
    values = {key: json.loads((await bucket.get(key)).value) for key in ("birth", "node")}
    return {**values, "epoch": await stream_epoch(jetstream, HOST_STATE)}


def host_birth(port: int) -> dict:
    """host_state of the bus on 127.0.0.1:<port>, with python3-nats and HostCore's nodeapi."""
    host_core_path()
    import asyncio

    import nats

    async def read() -> dict:
        client = await nats.connect(servers=[f"nats://127.0.0.1:{port}"], allow_reconnect=False,
                                    connect_timeout=2)
        try:
            return await host_state(client)
        finally:
            await client.close()

    return asyncio.run(read())


def wall(port: int) -> dict:
    """{"value": the Node's WALL mirror's latest WALL_KEY as text, or None}, the mirror created first
    when it is absent, on the bus on 127.0.0.1:<port>, with python3-nats and HostCore's nodeapi."""
    host_core_path()
    import asyncio

    import nats
    from nats.js.errors import NotFoundError

    from contracts.node_link import WALL_STREAM
    from nodeapi.buffers import WALL_PREFIX, declare, wall_mirror_config

    async def read() -> dict:
        client = await nats.connect(servers=[f"nats://127.0.0.1:{port}"], allow_reconnect=False,
                                    connect_timeout=2)
        try:
            jetstream = client.jetstream()
            await declare(jetstream, wall_mirror_config())
            try:
                message = await jetstream.get_last_msg(WALL_STREAM, WALL_PREFIX + WALL_KEY)
            except NotFoundError:
                return {"value": None}
            return {"value": message.data.decode()}
        finally:
            await client.close()

    return asyncio.run(read())


def fill_subject(filter_subject: str) -> str:
    """A literal subject a stream's filter takes: every wildcard token as FILL_TOKEN."""
    return ".".join(FILL_TOKEN if token in ("*", ">") else token for token in filter_subject.split("."))


def fill(port: int) -> dict:
    """Fill a FILL_BYTES memory stream on the bus on 127.0.0.1:<port> until the server ends the
    connection or FILL_PASSES times its bytes are sent: {"sent": messages, "ended": error type or None}."""
    host_core_path()
    import asyncio

    import nats
    from nats.js.api import StorageType

    async def run() -> dict:
        client = await nats.connect(servers=[f"nats://127.0.0.1:{port}"], allow_reconnect=False,
                                    connect_timeout=2)
        sent = 0
        try:
            subjects = [fill_subject(stream.config.subjects[0])
                        for stream in await client.jetstream().streams_info()
                        if stream.config.storage == StorageType.MEMORY and stream.config.subjects]
            if not subjects:
                return {"sent": 0, "ended": "no_stream"}
            payload = bytes(FILL_MESSAGE)
            for index in range(FILL_PASSES * FILL_BYTES // FILL_MESSAGE):
                await client.publish(subjects[index % len(subjects)], payload)
                sent += 1
                if sent % 256 == 0:
                    await client.flush(timeout=5)
            await client.flush(timeout=5)
        except Exception as error:  # noqa: BLE001 - the OOM kill ends the connection: the point
            return {"sent": sent, "ended": type(error).__name__}
        finally:
            try:
                await client.close()
            except Exception:  # noqa: BLE001 - the server may already be gone
                pass
        return {"sent": sent, "ended": None}

    return asyncio.run(run())


def output(port: int, output_id: str) -> dict:
    """The Output document of `output_id` on the bus on 127.0.0.1:<port> (module docstring), with
    python3-nats and HostCore's nodeapi and contracts."""
    host_core_path()
    import asyncio

    import nats
    from nats.js.errors import NotFoundError

    from contracts.node_output import decode_output_document, output_document_key

    async def read() -> dict:
        client = await nats.connect(servers=[f"nats://127.0.0.1:{port}"], allow_reconnect=False,
                                    connect_timeout=2)
        try:
            try:
                bucket = await client.jetstream().key_value("desired_display")
                entry = await bucket.get(output_document_key(output_id))
            except NotFoundError:
                return {"change": None, "binding": None}
            document = decode_output_document(entry.value)
            binding = document.binding
            return {"change": document.change, "binding": None if binding is None else {
                "frame_id": binding.frame_id, "generation": binding.generation,
                "configuration_revision": binding.configuration_revision}}
        finally:
            await client.close()

    return asyncio.run(read())


def player(port: int) -> dict:
    """The Player's statement on the bus on 127.0.0.1:<port> (module docstring), with python3-nats and
    HostCore's nodeapi and contracts."""
    host_core_path()
    import asyncio

    import nats
    from nats.js.errors import NotFoundError

    from contracts.node_player import APPS_LINE, PLAYER_STATE_KEY, decode_player_state

    async def read() -> dict:
        client = await nats.connect(servers=[f"nats://127.0.0.1:{port}"], allow_reconnect=False,
                                    connect_timeout=2)
        try:
            bucket = await client.jetstream().key_value(f"state_{APPS_LINE}")
            return {"player": decode_player_state((await bucket.get(PLAYER_STATE_KEY)).value).model_dump(mode="json")}
        except NotFoundError:
            return {"player": None}
        finally:
            await client.close()

    return asyncio.run(read())


def ports(port: int) -> dict:
    """Every port's and Display's statement on the bus on 127.0.0.1:<port> (module docstring), with
    python3-nats and HostCore's nodeapi and contracts."""
    host_core_path()
    import asyncio

    import nats
    from nats.js.errors import NotFoundError

    from contracts.node_output import OUTPUT_IDS
    from contracts.node_ports import (
        decode_display_state,
        decode_port_state,
        display_state_key,
        port_state_key,
    )

    async def read() -> dict:
        client = await nats.connect(servers=[f"nats://127.0.0.1:{port}"], allow_reconnect=False,
                                    connect_timeout=2)
        found = {}
        try:
            bucket = await client.jetstream().key_value("state_display")
            for output_id in OUTPUT_IDS:
                for key, decode in ((port_state_key(output_id), decode_port_state),
                                    (display_state_key(output_id), decode_display_state)):
                    try:
                        found[key] = decode((await bucket.get(key)).value).model_dump(mode="json")
                    except NotFoundError:
                        continue
        except NotFoundError:
            pass
        finally:
            await client.close()
        return found

    return asyncio.run(read())


def main(arguments: list[str]) -> None:
    command, port = arguments[0], int(arguments[1])
    if command == "output":
        print(json.dumps(output(port, arguments[2]), sort_keys=True))
        return
    if command == "birth":
        print(json.dumps(host_birth(port), sort_keys=True))
        return
    if command == "player":
        print(json.dumps(player(port), sort_keys=True))
        return
    if command == "ports":
        print(json.dumps(ports(port), sort_keys=True))
        return
    if command == "fill":
        print(json.dumps(fill(port), sort_keys=True))
        return
    if command == "wall":
        print(json.dumps(wall(port), sort_keys=True))
        return
    if command != "info":
        raise SystemExit(f"unknown command: {command}")
    info = server_info(port)
    print(json.dumps({"server_name": info.get("server_name"), "jetstream": info.get("jetstream", False),
                      "listen": listen_addresses(port)}, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
