"""A simulated Adventurer 5M for tests and ``flashforge-monitor --demo``.

Speaks the same three protocols as the real printer (TCP 8899, HTTP 8898, MJPEG camera).
"""

from __future__ import annotations

import asyncio
import base64
import json
import struct
import time
from pathlib import Path
from typing import Any

from .config import Config

FRAME = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA0JCgsKCA0LCgsODg0PEyAVExISEyccHhcgLikxMC4pLSwzOko+MzZGNywtQFdBRkxO"
    "UlNSMj5aYVpQYEpRUk//2wBDAQ4ODhMREyYVFSZPNS01T09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09P"
    "T09PT09PT0//wAARCAC0AUADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF"
    "BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW"
    "V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi"
    "4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC"
    "AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVm"
    "Z2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq"
    "8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDgqKdiuhtNNtL1bWK2jiYu0KSSbn8yJmZVYuhIBXLcbf8AZya3MznKK2YdItm09Lqa+eMm"
    "3+0OiwbtqeaYuDuGTnB7cE+nIdCYX9vaNcDdLqElkSEyFKlBu68/f6e1K4GNRW/Z6HHfpp6xuYWnhG5tu4M7TSIM5IAGFHTnjgHm"
    "hNEtptPtLpblolaEGYuEHzmSRRjc4HSM9+wPfguOxgUVvW+j20UsiXdwJJDb3MkSxrlG8tZAG3Z/vISBg8D3qnDpsTwW5lujHNdA"
    "tCgiLAjcV5I5ySGwAD096LiM2ityXQ4YZHaW9dYFtftO8QgtjzRFjaGxnOT1qSTw4ElkVb0FIHljncqqbWjKKcbmAIJkXBJHei47"
    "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"
)

SERIAL = "SNSIM000001"
CHECK_CODE = "simcode"


class SimPrinter:
    def __init__(self, *, serial: str = SERIAL, check_code: str = CHECK_CODE, speed: float = 1.0) -> None:
        self.serial = serial
        self.check_code = check_code
        self.speed = speed  # simulated seconds per real second
        self.status = "READY"
        self.file = ""
        self.progress = 0.0
        self.layer_total = 240
        self.print_total = 3600.0  # simulated seconds for a whole print
        self.light = True
        self.nozzle = 26.0
        self.bed = 25.0
        self.controls: list[str] = []
        self.tcp_sessions = 0
        self._last = time.monotonic()
        self._servers: list[asyncio.Server] = []
        self.tcp_port = self.api_port = self.camera_port = self.discovery_port = 0
        self._discovery: asyncio.DatagramTransport | None = None

    # --- simulation ---------------------------------------------------------------------------
    def start_print(self, file: str = "benchy.gcode") -> None:
        self.file, self.status, self.progress = file, "BUILDING_FROM_SD", 0.0

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last = (now - self._last) * self.speed, now
        target_n, target_b = (220.0, 60.0) if self.status in {"BUILDING_FROM_SD", "PAUSED"} else (0.0, 0.0)
        self.nozzle += max(-3.0, min(3.0, (target_n or 26.0) - self.nozzle)) * min(1.0, dt / 3 + 0.2)
        self.bed += max(-1.0, min(1.0, (target_b or 25.0) - self.bed)) * min(1.0, dt / 3 + 0.2)
        if self.status == "BUILDING_FROM_SD":
            self.progress = min(100.0, self.progress + dt * 100 / self.print_total)
            if self.progress >= 100:
                self.status, self.progress = "READY", 100.0

    def _layer(self) -> int:
        return int(self.progress / 100 * self.layer_total)

    def _targets(self) -> tuple[float, float]:
        return (220.0, 60.0) if self.status in {"BUILDING_FROM_SD", "PAUSED"} else (0.0, 0.0)

    # --- TCP ----------------------------------------------------------------------------------
    def tcp_reply(self, command: str) -> str:
        self._tick()
        code = command.lstrip("~").split()[0]
        head = f"CMD {code} Received.\r\n"
        tn, tb = self._targets()
        body = {
            "M601": "Control Success V2.1.",
            "M602": "Control Release.",
            "M115": f"Machine Type: Flashforge Adventurer 5M\r\nMachine Name: {self.serial}\r\nFirmware: v5.2.0\r\n"
            f"SN: {self.serial}\r\nX: 220 Y: 220 Z: 220\r\nTool Count: 1\r\nMac Address:00:11:22:33:44:55 ",
            "M105": f"T0:{self.nozzle:.1f}/{tn:.1f} T1:0.0/0.0 B:{self.bed:.1f}/{tb:.1f}",
            "M119": f"Endstop: X-max: 110 Y-max: 110 Z-min: 0\r\nMachineStatus: {self.status}\r\n"
            f"MoveMode: {self.status}\r\nStatus: S:1 L:0 J:0 F:0\r\nLED: {int(self.light)}\r\nCurrentFile: {self.file}",
            "M27": f"SD printing byte {int(self.progress)}/100\r\nLayer: {self._layer()}/{self.layer_total if self.file else 0}",
        }.get(code, "")
        return f"{head}{body}\r\nok\r\n".replace("\r\n\r\nok", "\r\nok")

    async def _tcp(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.tcp_sessions += 1
        try:
            while line := await reader.readline():
                writer.write(self.tcp_reply(line.decode().strip()).encode())
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()

    # --- HTTP API -----------------------------------------------------------------------------
    def detail(self) -> dict[str, Any]:
        self._tick()
        tn, tb = self._targets()
        remaining = (100 - self.progress) / 100 * self.print_total if self.status != "READY" else 0
        return {
            "name": "Adventurer 5M",
            "firmwareVersion": "v5.2.0",
            "status": self.status,
            "rightTemp": round(self.nozzle, 1),
            "rightTargetTemp": tn,
            "platTemp": round(self.bed, 1),
            "platTargetTemp": tb,
            "printProgress": self.progress / 100,
            "printFileName": self.file,
            "printLayer": self._layer(),
            "targetPrintLayer": self.layer_total if self.file else 0,
            "estimatedTime": remaining,
            "printDuration": self.progress / 100 * self.print_total,
            "coolingFanSpeed": 100 if self.status == "BUILDING_FROM_SD" else 0,
            "chamberFanSpeed": 0,
            "printSpeedAdjust": 100,
            "lightStatus": "open" if self.light else "close",
            "errorCode": "",
            "cameraStreamUrl": f"http://127.0.0.1:{self.camera_port}/?action=stream",
        }

    def control(self, cmd: str, args: dict[str, Any]) -> dict[str, Any]:
        self._tick()
        self.controls.append(f"{cmd}:{json.dumps(args, sort_keys=True)}")
        if cmd == "jobCtl_cmd":
            action = args.get("action")
            if action == "pause" and self.status == "BUILDING_FROM_SD":
                self.status = "PAUSED"
            elif action == "continue" and self.status == "PAUSED":
                self.status = "BUILDING_FROM_SD"
            elif action == "cancel" and self.status in {"BUILDING_FROM_SD", "PAUSED"}:
                self.status, self.progress = "READY", 0.0
            else:
                return {"code": 2, "message": "bad state"}
        elif cmd == "lightControl_cmd":
            self.light = args.get("status") == "open"
        else:
            return {"code": 2, "message": "unknown command"}
        return {"code": 0, "message": "Success"}

    async def _http(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode().split("\r\n")
            path = lines[0].split()[1]
            length = next((int(h.split(":")[1]) for h in lines if h.lower().startswith("content-length")), 0)
            body = json.loads(await reader.readexactly(length) or b"{}")
            if body.get("serialNumber") != self.serial:
                out: dict[str, Any] = {"code": 1, "message": "SN is different"}
            elif body.get("checkCode") != self.check_code:
                out = {"code": 1, "message": "Access code is different"}
            elif path == "/detail":
                out = {"code": 0, "message": "Success", "detail": self.detail()}
            elif path == "/control":
                payload = body.get("payload", {})
                out = self.control(payload.get("cmd", ""), payload.get("args", {}))
            else:
                out = {"code": 2, "message": "unknown"}
            data = json.dumps(out).encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                + f"Content-Length: {len(data)}\r\n\r\n".encode()
                + data
            )
            await writer.drain()
        except (ConnectionError, OSError, asyncio.IncompleteReadError, ValueError):
            pass
        finally:
            writer.close()

    # --- camera -------------------------------------------------------------------------------
    async def _camera(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace;boundary=boundarydonotcross\r\n\r\n"
            )
            while True:
                writer.write(
                    b"--boundarydonotcross\r\nContent-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(FRAME)}\r\n\r\n".encode()
                    + FRAME
                    + b"\r\n"
                )
                await writer.drain()
                await asyncio.sleep(0.2)
        except (ConnectionError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    # --- UDP discovery ------------------------------------------------------------------------
    def discovery_reply(self) -> bytes:
        """The 320-byte answer to a discovery probe (layout in ``discovery.py``)."""
        reply = bytearray(320)
        reply[0:128] = self.serial.encode().ljust(128, b"\x00")
        reply[132:134] = struct.pack(">H", self.tcp_port)
        reply[142:144] = struct.pack(">H", self.api_port)
        reply[146:274] = self.serial.encode().ljust(128, b"\x00")
        reply[280:296] = b"5.2.0".ljust(16, b"\x00")
        return bytes(reply)

    # --- lifecycle ----------------------------------------------------------------------------
    async def start(self, host: str = "127.0.0.1", tcp: int = 0, api: int = 0, camera: int = 0) -> SimPrinter:
        servers = [
            await asyncio.start_server(self._tcp, host, tcp),
            await asyncio.start_server(self._http, host, api),
            await asyncio.start_server(self._camera, host, camera),
        ]
        self._servers = servers
        self.tcp_port, self.api_port, self.camera_port = (s.sockets[0].getsockname()[1] for s in servers)
        sim = self

        class Responder(asyncio.DatagramProtocol):
            def connection_made(self, transport: asyncio.BaseTransport) -> None:
                self.transport = transport

            def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
                self.transport.sendto(sim.discovery_reply(), addr)  # type: ignore[attr-defined]

        loop = asyncio.get_running_loop()
        self._discovery, _ = await loop.create_datagram_endpoint(Responder, local_addr=(host, 0))
        self.discovery_port = self._discovery.get_extra_info("sockname")[1]
        return self

    async def stop(self) -> None:
        if self._discovery:
            self._discovery.close()
        for server in self._servers:
            server.close()
            await server.wait_closed()


def start_demo() -> Config:
    """Start a simulator in a background thread and return a Config that points at it."""
    import tempfile
    import threading

    ready = threading.Event()
    sim = SimPrinter(speed=40.0)
    sim.start_print()

    async def run() -> None:
        await sim.start("127.0.0.1")
        ready.set()
        while True:
            await asyncio.sleep(15)
            if sim.status == "READY":
                sim.start_print()

    threading.Thread(target=lambda: asyncio.run(run()), daemon=True, name="simulator").start()
    ready.wait(10)
    return Config(
        printer_host="127.0.0.1",
        printer_name="Demo printer",
        printer_serial=SERIAL,
        printer_check_code=CHECK_CODE,
        tcp_port=sim.tcp_port,
        api_port=sim.api_port,
        camera_port=sim.camera_port,
        data_dir=Path(tempfile.mkdtemp(prefix="ffm-demo-")),
        auth="none",
    )
