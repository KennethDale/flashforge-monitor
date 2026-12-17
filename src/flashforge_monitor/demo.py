"""``flashforge-monitor --demo``: run against a simulated printer."""

from __future__ import annotations

import asyncio
from pathlib import Path

from flashforge_core.simulator import CHECK_CODE, SERIAL, SimPrinter

from .config import Config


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
