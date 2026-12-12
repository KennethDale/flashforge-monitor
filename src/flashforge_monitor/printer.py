"""Client for the FlashForge Adventurer 5M's local network protocols.

The printer speaks three things on the LAN (see ``docs/protocol.md``):

* TCP 8899: a line-based G-code style protocol (``~M105`` and friends). No login.
* HTTP 8898: a JSON API (``/detail``, ``/control``) that needs the serial number and CheckCode.
* HTTP 8080: the camera, an MJPEG stream.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

TERMINATOR = b"\r\nok\r\n"
JOB_ACTIVE = {"BUILDING_FROM_SD", "BUILDING", "PRINTING", "HEATING", "CALIBRATING", "PAUSED", "PAUSE"}


class PrinterError(Exception):
    """The printer is unreachable or answered something unusable."""


class PrinterRejected(PrinterError):
    """The printer answered, but refused the request (wrong CheckCode, wrong state...)."""


async def _read_reply(reader: asyncio.StreamReader, timeout: float) -> str:
    try:
        async with asyncio.timeout(timeout):
            raw = await reader.readuntil(TERMINATOR)
    except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, OSError) as error:
        raise PrinterError("The printer did not answer.") from error
    return raw.decode("utf-8", "replace")


async def tcp_session(host: str, port: int, commands: list[str], timeout: float = 4.0) -> dict[str, str]:
    """Open a control session, send ``commands`` and return ``{command: reply}``.

    The printer allows one control session at a time, so this always releases it (``~M602``).
    """
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(host, port)
    except (TimeoutError, OSError) as error:
        raise PrinterError(f"Could not connect to {host}:{port}.") from error
    replies: dict[str, str] = {}
    try:
        for command in ["M601 S1", *commands]:
            writer.write(f"~{command}\r\n".encode("ascii"))
            await writer.drain()
            reply = await _read_reply(reader, timeout)
            # M601 reports "Control failed" when another session holds control; reads still work.
            replies[command] = reply
        return replies
    finally:
        try:
            writer.write(b"~M602\r\n")
            await writer.drain()
        except OSError:
            pass
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


_NUM = r"(-?\d+(?:\.\d+)?)"


def parse_info(reply: str) -> dict[str, Any]:
    """Parse ``~M115`` (machine information)."""
    out: dict[str, Any] = {}
    for line in reply.splitlines():
        key, _, value = line.partition(":")
        value = value.strip()
        if key == "Machine Type":
            out["model"] = value
        elif key == "Machine Name":
            out["name"] = value
        elif key == "Firmware":
            out["firmware"] = value
        elif key == "SN":
            out["serial"] = value
        elif key == "Mac Address":
            out["mac"] = value
    return out


def parse_temps(reply: str) -> dict[str, float | None]:
    """Parse ``~M105``: ``T0:32.0/0.0 T1:0.0/0.0 B:34.0/0.0``."""
    nozzle = re.search(rf"T0:{_NUM}/{_NUM}", reply)
    bed = re.search(rf"B:{_NUM}/{_NUM}", reply)
    return {
        "nozzle": float(nozzle.group(1)) if nozzle else None,
        "nozzle_target": float(nozzle.group(2)) if nozzle else None,
        "bed": float(bed.group(1)) if bed else None,
        "bed_target": float(bed.group(2)) if bed else None,
    }


def parse_status(reply: str) -> dict[str, Any]:
    """Parse ``~M119``: machine status, current file, light."""
    out: dict[str, Any] = {}
    for line in reply.splitlines():
        key, _, value = line.partition(":")
        value = value.strip()
        if key == "MachineStatus":
            out["status"] = value
        elif key == "CurrentFile":
            out["file"] = value
        elif key == "LED":
            out["light"] = value == "1"
    return out


def parse_progress(reply: str) -> dict[str, Any]:
    """Parse ``~M27``: ``SD printing byte 42/100`` and ``Layer: 10/200``."""
    out: dict[str, Any] = {}
    match = re.search(r"byte (\d+)/(\d+)", reply)
    if match and int(match.group(2)):
        out["progress"] = round(int(match.group(1)) * 100 / int(match.group(2)), 1)
    match = re.search(r"Layer:\s*(\d+)/(\d+)", reply)
    if match:
        out["layer"], out["layer_total"] = int(match.group(1)), int(match.group(2))
    return out


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def parse_detail(detail: dict[str, Any]) -> dict[str, Any]:
    """Map the HTTP ``/detail`` document onto our state fields. Unknown or bad values are dropped."""
    out: dict[str, Any] = {}
    status = detail.get("status")
    if isinstance(status, str) and status:
        out["status"] = status.upper()
    for src, dst in (
        ("rightTemp", "nozzle"),
        ("rightTargetTemp", "nozzle_target"),
        ("platTemp", "bed"),
        ("platTargetTemp", "bed_target"),
        ("chamberTemp", "chamber"),
        ("estimatedTime", "remaining"),
        ("printDuration", "elapsed"),
        ("coolingFanSpeed", "fan"),
        ("chamberFanSpeed", "chamber_fan"),
        ("printSpeedAdjust", "speed"),
        ("printLayer", "layer"),
        ("targetPrintLayer", "layer_total"),
    ):
        value = _num(detail.get(src))
        if value is not None:
            out[dst] = int(value) if dst in {"layer", "layer_total", "fan", "chamber_fan", "speed"} else value
    progress = _num(detail.get("printProgress"))
    if progress is not None and 0 <= progress <= 1:
        out["progress"] = round(progress * 100, 1)
    name = detail.get("printFileName")
    if isinstance(name, str):
        out["file"] = name.rsplit("/", 1)[-1]
    for src, dst in (
        ("name", "name"),
        ("firmwareVersion", "firmware"),
        ("cameraStreamUrl", "camera_url"),
        ("macAddr", "mac"),
    ):
        if isinstance(detail.get(src), str) and detail[src]:
            out[dst] = detail[src]
    light = detail.get("lightStatus")
    if light in ("open", "close"):
        out["light"] = light == "open"
    error = detail.get("errorCode")
    if isinstance(error, str) and error:
        out["error"] = error
    return out


@dataclass(slots=True)
class Printer:
    """Talks to one printer. Holds no state beyond connection settings."""

    host: str
    serial: str = ""
    check_code: str = ""
    tcp_port: int = 8899
    api_port: int = 8898
    camera_port: int = 8080
    _client: httpx.AsyncClient | None = field(default=None, repr=False)

    @property
    def has_credentials(self) -> bool:
        return bool(self.serial and self.check_code)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(4.0))
        return self._client

    async def aclose(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    async def read_tcp(self) -> dict[str, Any]:
        replies = await tcp_session(self.host, self.tcp_port, ["M115", "M105", "M119", "M27"])
        out: dict[str, Any] = {}
        out.update(parse_info(replies["M115"]))
        out.update(parse_temps(replies["M105"]))
        out.update(parse_status(replies["M119"]))
        out.update(parse_progress(replies["M27"]))
        return out

    async def _api(self, path: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        body = {"serialNumber": self.serial, "checkCode": self.check_code, **(extra or {})}
        try:
            response = await self._http().post(f"http://{self.host}:{self.api_port}{path}", json=body)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise PrinterError("The printer's HTTP API did not answer.") from error
        if not isinstance(data, dict):
            raise PrinterError("The printer's HTTP API returned something unexpected.")
        code = data.get("code")
        if code == 1:
            raise PrinterRejected("The printer refused the serial number or CheckCode.")
        if code == -2:
            raise PrinterRejected("Turn on LAN-only mode on the printer.")
        if code not in (0, None):
            raise PrinterRejected(f"The printer rejected the request (code {code}).")
        return data

    async def read_detail(self) -> dict[str, Any]:
        data = await self._api("/detail")
        detail = data.get("detail")
        if not isinstance(detail, dict):
            raise PrinterError("The printer returned no status detail.")
        return parse_detail(detail)

    async def control(self, cmd: str, args: dict[str, Any]) -> None:
        if not self.has_credentials:
            raise PrinterRejected("Control needs the printer's serial number and CheckCode.")
        await self._api("/control", {"payload": {"cmd": cmd, "args": args}})

    async def job(self, action: str) -> None:
        """``pause``, ``continue`` or ``cancel`` the current job."""
        if action not in {"pause", "continue", "cancel"}:
            raise ValueError(action)
        await self.control("jobCtl_cmd", {"jobID": "", "action": action})

    async def set_light(self, on: bool) -> None:
        await self.control("lightControl_cmd", {"status": "open" if on else "close"})

    @property
    def default_camera_url(self) -> str:
        return f"http://{self.host}:{self.camera_port}/?action=stream"
