"""Find FlashForge printers on the LAN.

The printer answers any UDP datagram sent to multicast ``225.0.0.9:19000`` or broadcast port
``48899`` with a 320-byte reply (checked on an Adventurer 5M, firmware 5.2.0):

| Offset | Size | Content |
|---|---|---|
| 0 | 128 | machine name, NUL padded (defaults to the serial number) |
| 132 | 2 | TCP control port, big endian (8899) |
| 142 | 2 | HTTP API port, big endian (8898) |
| 146 | 128 | serial number, NUL padded |
| 280 | 16 | firmware version, NUL padded |

The printer's address is the reply's source address.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
from typing import Any

PROBES = (("225.0.0.9", 19000), ("255.255.255.255", 48899))
REPLY_SIZE = 320


def _text(data: bytes) -> str:
    return data.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()


def parse_reply(data: bytes, host: str) -> dict[str, Any] | None:
    """Decode one discovery reply; ``None`` if it isn't one."""
    if len(data) < 296:
        return None
    name = _text(data[0:128])
    serial = _text(data[146:274])
    if not name and not serial:
        return None
    tcp_port, api_port = struct.unpack(">H", data[132:134])[0], struct.unpack(">H", data[142:144])[0]
    return {
        "host": host,
        "name": name or serial,
        "serial": serial,
        "firmware": _text(data[280:296]),
        "tcp_port": tcp_port or 8899,
        "api_port": api_port or 8898,
    }


class _Collector(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.found: dict[str, dict[str, Any]] = {}

    def datagram_received(self, data: bytes, addr: tuple[str | Any, int]) -> None:
        printer = parse_reply(data, str(addr[0]))
        if printer:
            self.found.setdefault(printer["host"], printer)

    def error_received(self, exc: Exception) -> None:  # e.g. no route for one probe: keep listening
        pass


async def discover(timeout: float = 2.0, probes: tuple[tuple[str, int], ...] = PROBES) -> list[dict[str, Any]]:
    """Broadcast a probe and return the printers that answered within ``timeout`` seconds."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    sock.bind(("0.0.0.0", 0))
    sock.setblocking(False)
    loop = asyncio.get_running_loop()
    transport, collector = await loop.create_datagram_endpoint(_Collector, sock=sock)
    try:
        for _ in range(2):  # UDP can drop a probe; ask twice
            for target in probes:
                with contextlib.suppress(OSError):
                    transport.sendto(b"\x00", target)
            await asyncio.sleep(timeout / 2)
    finally:
        transport.close()
    return sorted(collector.found.values(), key=lambda p: (p["name"], p["host"]))
