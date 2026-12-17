from __future__ import annotations

import struct

from flashforge_monitor.discovery import discover, parse_reply
from flashforge_monitor.simulator import SERIAL, SimPrinter


def real_reply() -> bytes:
    """Shaped like an Adventurer 5M's answer (firmware 5.2.0)."""
    data = bytearray(320)
    data[0:13] = b"SNMSRE9C11512"
    data[132:142] = bytes.fromhex("22c32b71002300005a02")
    data[142:144] = struct.pack(">H", 8898)
    data[146:159] = b"SNMSRE9C11512"
    data[276:280] = bytes.fromhex("5a020100")
    data[280:285] = b"5.2.0"
    data[319] = 1
    return bytes(data)


def test_parse_reply() -> None:
    assert parse_reply(real_reply(), "10.0.0.7") == {
        "host": "10.0.0.7",
        "name": "SNMSRE9C11512",
        "serial": "SNMSRE9C11512",
        "firmware": "5.2.0",
        "tcp_port": 8899,
        "api_port": 8898,
    }
    assert parse_reply(b"short", "10.0.0.7") is None
    assert parse_reply(bytes(320), "10.0.0.7") is None


async def test_discover_finds_the_simulator(sim: SimPrinter) -> None:
    found = await discover(0.4, (("127.0.0.1", sim.discovery_port),))
    assert len(found) == 1
    assert found[0]["host"] == "127.0.0.1" and found[0]["serial"] == SERIAL
    assert found[0]["tcp_port"] == sim.tcp_port and found[0]["api_port"] == sim.api_port


async def test_discover_with_nobody_answering() -> None:
    assert await discover(0.2, (("127.0.0.1", 9),)) == []
