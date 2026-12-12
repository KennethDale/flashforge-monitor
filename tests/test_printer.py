import pytest

from flashforge_monitor import printer as p
from flashforge_monitor.simulator import CHECK_CODE, SERIAL, SimPrinter

REAL_M105 = "CMD M105 Received.\r\nT0:32.0/0.0 T1:0.0/0.0 B:34.0/0.0\r\nok\r\n"
REAL_M119 = (
    "CMD M119 Received.\r\nEndstop: X-max: 110 Y-max: 110 Z-min: 0\r\nMachineStatus: READY\r\n"
    "MoveMode: READY\r\nStatus: S:1 L:0 J:0 F:0\r\nLED: 1\r\nCurrentFile: \r\nok\r\n"
)


def test_parse_real_replies():
    assert p.parse_temps(REAL_M105) == {"nozzle": 32.0, "nozzle_target": 0.0, "bed": 34.0, "bed_target": 0.0}
    assert p.parse_status(REAL_M119) == {"status": "READY", "file": "", "light": True}
    assert p.parse_progress("CMD M27 Received.\r\nSD printing byte 42/100\r\nLayer: 10/200\r\nok\r\n") == {
        "progress": 42.0,
        "layer": 10,
        "layer_total": 200,
    }
    info = p.parse_info("Machine Type: Flashforge Adventurer 5M\r\nFirmware: v5.2.0\r\nSN: SN1\r\nMac Address:aa ")
    assert info["model"].endswith("5M") and info["firmware"] == "v5.2.0" and info["serial"] == "SN1"


def test_parse_detail_drops_bad_values():
    out = p.parse_detail(
        {
            "status": "building_from_sd",
            "rightTemp": 200.5,
            "platTemp": True,
            "printProgress": 5,
            "printFileName": "/data/a/b.gcode",
            "lightStatus": "open",
            "estimatedTime": "x",
        }
    )
    assert out == {"status": "BUILDING_FROM_SD", "nozzle": 200.5, "file": "b.gcode", "light": True}


async def test_tcp_read(sim: SimPrinter):
    sim.start_print("cube.gcode")
    client = p.Printer("127.0.0.1", tcp_port=sim.tcp_port)
    data = await client.read_tcp()
    assert data["status"] == "BUILDING_FROM_SD" and data["file"] == "cube.gcode"
    assert data["model"] == "Flashforge Adventurer 5M"
    assert data["bed_target"] == 60.0


async def test_http_detail_and_control(sim: SimPrinter):
    sim.start_print()
    client = p.Printer("127.0.0.1", SERIAL, CHECK_CODE, api_port=sim.api_port)
    try:
        assert (await client.read_detail())["file"] == "benchy.gcode"
        await client.job("pause")
        assert sim.status == "PAUSED"
        await client.job("continue")
        await client.set_light(False)
        assert sim.status == "BUILDING_FROM_SD" and sim.light is False
    finally:
        await client.aclose()


async def test_wrong_check_code_is_rejected(sim: SimPrinter):
    client = p.Printer("127.0.0.1", SERIAL, "nope", api_port=sim.api_port)
    try:
        with pytest.raises(p.PrinterRejected):
            await client.read_detail()
    finally:
        await client.aclose()


async def test_unreachable_printer():
    client = p.Printer("127.0.0.1", tcp_port=1)
    with pytest.raises(p.PrinterError):
        await client.read_tcp()


async def test_control_needs_credentials():
    with pytest.raises(p.PrinterRejected):
        await p.Printer("127.0.0.1").job("pause")
