from typing import Any

from flashforge_monitor.monitor import Monitor, phase_of
from flashforge_monitor.printer import Printer
from flashforge_monitor.simulator import CHECK_CODE, SERIAL, SimPrinter
from flashforge_monitor.store import Store


def make(sim: SimPrinter, events: list[tuple[str, str]], *, creds: bool = True, store: Store | None = None) -> Monitor:
    async def on_event(kind: str, state: dict[str, Any], job: dict[str, Any] | None) -> None:
        events.append((kind, (job or {}).get("file", "")))

    printer = Printer(
        "127.0.0.1",
        SERIAL if creds else "",
        CHECK_CODE if creds else "",
        tcp_port=sim.tcp_port,
        api_port=sim.api_port,
        camera_port=sim.camera_port,
    )
    return Monitor(printer, store or Store(":memory:"), can_control=creds, on_event=on_event)


def test_phase_mapping():
    assert phase_of("BUILDING_FROM_SD") == "printing" and phase_of("ready") == "idle"
    assert phase_of("SOMETHING_NEW") == "unknown" and phase_of(None) == "unknown"


async def test_idle_then_print_then_finish(sim: SimPrinter):
    events: list[tuple[str, str]] = []
    mon = make(sim, events)
    await mon.poll_once()
    assert mon.state["online"] and mon.state["phase"] == "idle" and "progress" not in mon.state
    sim.start_print("cube.gcode")
    await mon.poll_once()
    assert mon.state["phase"] == "printing" and mon.state["file"] == "cube.gcode"
    assert mon.state["remaining"] > 0 and mon.state["layer_total"] == 240
    sim.progress = 100.0
    sim.status = "READY"
    await mon.poll_once()
    assert events == [("started", "cube.gcode"), ("finished", "cube.gcode")]
    [job] = mon.store.history()
    assert job["result"] == "complete" and job["file"] == "cube.gcode"
    await mon.printer.aclose()


async def test_pause_resume_cancel(sim: SimPrinter):
    events: list[tuple[str, str]] = []
    mon = make(sim, events)
    sim.start_print("a.gcode")
    await mon.poll_once()
    await mon.command("pause")
    await mon.poll_once()
    assert mon.state["phase"] == "paused"
    await mon.command("resume")
    await mon.poll_once()
    await mon.command("cancel")
    await mon.poll_once()
    assert [e[0] for e in events] == ["started", "paused", "resumed", "cancelled"]
    assert mon.store.history()[0]["result"] == "cancelled"
    await mon.printer.aclose()


async def test_commands_refused_without_credentials_or_job(sim: SimPrinter):
    import pytest

    from flashforge_monitor.printer import PrinterRejected

    mon = make(sim, [], creds=False)
    await mon.poll_once()
    assert mon.state["control"] is False
    with pytest.raises(PrinterRejected):
        await mon.command("pause")
    mon2 = make(sim, [])
    await mon2.poll_once()
    with pytest.raises(PrinterRejected, match="no print"):
        await mon2.command("cancel")
    await mon.printer.aclose()
    await mon2.printer.aclose()


async def test_tcp_only_estimates(sim: SimPrinter):
    mon = make(sim, [], creds=False)
    sim.start_print()
    await mon.poll_once()  # seen at the start: elapsed is known
    assert "elapsed" in mon.state
    sim.progress = 50.0
    mon._job["started"] -= 600  # type: ignore[index]
    await mon.poll_once()
    assert 500 < mon.state["remaining"] < 700
    await mon.printer.aclose()


async def test_job_first_seen_mid_print_has_no_bogus_times(sim: SimPrinter):
    mon = make(sim, [], creds=False)
    sim.start_print()
    sim.progress = 14.0
    await mon.poll_once()
    assert "elapsed" not in mon.state and "remaining" not in mon.state
    sim.progress = 24.0
    mon._job["started"] -= 100  # type: ignore[index]
    await mon.poll_once()
    assert 700 < mon.state["remaining"] < 800  # 10 points in 100 s -> 76 points left
    await mon.printer.aclose()


async def test_offline_then_back(sim: SimPrinter):
    mon = make(sim, [])
    await mon.poll_once()
    await sim.stop()
    await mon.poll_once()
    await mon.poll_once()
    assert mon.state["online"] is False and mon.state["phase"] == "offline"
    await mon.printer.aclose()


async def test_running_job_survives_restart(sim: SimPrinter):
    store = Store(":memory:")
    first = make(sim, [], store=store)
    sim.start_print("long.gcode")
    await first.poll_once()
    events: list[tuple[str, str]] = []
    second = make(sim, events, store=store)  # "restart": loads the running job from the store
    await second.poll_once()
    assert events == []  # no second "started"
    assert len(store.history()) == 1
    await first.printer.aclose()
    await second.printer.aclose()


async def test_subscribers_get_updates(sim: SimPrinter):
    mon = make(sim, [])
    queue = mon.subscribe()
    first = await queue.get()
    assert first["online"] is False
    await mon.poll_once()
    assert (await queue.get())["online"] is True
    mon.unsubscribe(queue)
    await mon.printer.aclose()


async def test_serial_is_read_from_the_printer(sim: SimPrinter):
    printer = Printer("127.0.0.1", "", CHECK_CODE, tcp_port=sim.tcp_port, api_port=sim.api_port)
    mon = Monitor(printer, Store(":memory:"), can_control=True)
    sim.start_print()
    await mon.poll_once()
    assert printer.serial == SERIAL
    await mon.poll_once()  # now the HTTP API is used too
    assert mon.state["control"] is True and mon.state["fan"] == 100
    await mon.command("pause")
    assert sim.status == "PAUSED"
    await printer.aclose()
