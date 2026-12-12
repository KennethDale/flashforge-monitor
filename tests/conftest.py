from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from flashforge_monitor.config import Config
from flashforge_monitor.simulator import CHECK_CODE, SERIAL, SimPrinter


@pytest.fixture
async def sim() -> AsyncIterator[SimPrinter]:
    printer = await SimPrinter().start()
    yield printer
    await printer.stop()


@pytest.fixture
def config(sim: SimPrinter, tmp_path: Path) -> Config:
    return Config(
        printer_host="127.0.0.1",
        printer_serial=SERIAL,
        printer_check_code=CHECK_CODE,
        tcp_port=sim.tcp_port,
        api_port=sim.api_port,
        camera_port=sim.camera_port,
        data_dir=tmp_path,
        auth="none",
        poll_active=0.05,
        poll_idle=0.05,
    )
