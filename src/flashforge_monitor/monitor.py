"""Polls the printer, keeps the current state, tracks jobs and fans updates out to viewers."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from .printer import Printer, PrinterError, PrinterRejected
from .store import Store

log = logging.getLogger("flashforge_monitor")

PHASES = {
    "READY": "idle",
    "IDLE": "idle",
    "BUILDING_FROM_SD": "printing",
    "BUILDING": "printing",
    "PRINTING": "printing",
    "HEATING": "heating",
    "PAUSED": "paused",
    "PAUSE": "paused",
    "COMPLETED": "done",
    "COMPLETE": "done",
    "CANCEL": "cancelling",
    "CANCELING": "cancelling",
    "ERROR": "error",
    "CALIBRATE_DOING": "calibrating",
    "CALIBRATING": "calibrating",
    "BUSY": "busy",
}
ACTIVE_PHASES = {"printing", "heating", "paused"}

EventHandler = Callable[[str, dict[str, Any], dict[str, Any] | None], Awaitable[None]]


def phase_of(status: str | None) -> str:
    return PHASES.get((status or "").upper(), "unknown")


class Monitor:
    def __init__(
        self,
        printer: Printer,
        store: Store,
        *,
        name: str = "Adventurer 5M",
        poll_active: float = 2.0,
        poll_idle: float = 5.0,
        can_control: bool = False,
        on_event: EventHandler | None = None,
    ) -> None:
        self.printer = printer
        self.store = store
        self.name = name
        self.poll_active = poll_active
        self.poll_idle = poll_idle
        self.can_control = can_control
        self.on_event = on_event
        self.state: dict[str, Any] = {
            "online": False,
            "phase": "unknown",
            "name": name,
            "control": can_control,
            "updated": None,
            "message": "Connecting…",
        }
        self.temps: deque[list[float | None]] = deque(maxlen=360)  # 30 min at one sample / 5 s
        self._last_temp_at = 0.0
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._job: dict[str, Any] | None = None
        self._cancel_seen = False
        self._prev_phase = "unknown"
        self._failures = 0
        job = store.running_job()
        store.abandon_stale(job["id"] if job else None)
        if job:
            self._job = {
                "id": job["id"],
                "file": job["file"],
                "started": job["started"],
                "max_progress": job["max_progress"],
            }

    # --- lifecycle ----------------------------------------------------------------------------
    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="printer-poller")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        await self.printer.aclose()

    def poke(self) -> None:
        """Poll again right away (after a command)."""
        self._wake.set()

    # --- subscribers --------------------------------------------------------------------------
    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1)
        queue.put_nowait(self.snapshot())
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    def snapshot(self) -> dict[str, Any]:
        return dict(self.state)

    def _publish(self) -> None:
        snap = self.snapshot()
        for queue in self._subscribers:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(snap)

    # --- polling ------------------------------------------------------------------------------
    async def _run(self) -> None:
        while True:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("unexpected error while polling")
            delay = self.poll_active if self.state.get("phase") in ACTIVE_PHASES else self.poll_idle
            if not self.state.get("online"):
                delay = max(delay, 5.0)
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(delay):
                    await self._wake.wait()

    async def poll_once(self) -> None:
        data: dict[str, Any] = {}
        errors: list[str] = []
        try:
            data.update(await self.printer.read_tcp())
        except PrinterError as error:
            errors.append(str(error))
        if not self.printer.serial and data.get("serial"):
            self.printer.serial = data["serial"]  # the HTTP API needs it; M115 reports it
        auth_problem = ""
        if self.printer.has_credentials:
            try:
                data.update(await self.printer.read_detail())
            except PrinterRejected as error:
                auth_problem = str(error)
            except PrinterError as error:
                errors.append(str(error))
        if not data:
            self._failures += 1
            if self._failures >= 2 or not self.state.get("online"):
                self.state.update(
                    online=False, phase="offline", message="; ".join(errors) or "Offline", updated=time.time()
                )
                self._publish()
            return
        self._failures = 0
        await self._apply(data, auth_problem)

    async def _apply(self, data: dict[str, Any], auth_problem: str) -> None:
        phase = phase_of(data.get("status"))
        now = time.time()
        state: dict[str, Any] = {
            "online": True,
            "phase": phase,
            "name": self.name,
            "control": self.can_control and self.printer.has_credentials and not auth_problem,
            "updated": now,
            "message": auth_problem,
            **{k: v for k, v in data.items() if v is not None and k not in {"camera_url", "name"}},
        }
        # Don't show a finished job's numbers once the printer is idle again.
        if phase not in ACTIVE_PHASES and phase != "done":
            for key in ("progress", "layer", "layer_total", "remaining", "elapsed"):
                state.pop(key, None)
        self.state = state
        if now - self._last_temp_at >= 4.5:
            self._last_temp_at = now
            self.temps.append(
                [
                    round(now),
                    state.get("nozzle"),
                    state.get("bed"),
                    state.get("nozzle_target"),
                    state.get("bed_target"),
                ]
            )
        await self._track_job(phase, state, float(data.get("progress") or 0))
        self._estimate(phase, state, now)
        self._prev_phase = phase
        self._publish()

    def _estimate(self, phase: str, state: dict[str, Any], now: float) -> None:
        """Fill in elapsed and remaining time when the printer doesn't report them (TCP-only setups).

        If we first saw the job part-way through, elapsed time is unknown and the remaining time is
        learned from the progress made since then.
        """
        job = self._job
        if phase not in ACTIVE_PHASES or not job:
            return
        since = now - job["started"]
        first = job.get("p0", 0.0)
        if first <= 2:
            state.setdefault("elapsed", round(since))
        progress = state.get("progress")
        if "remaining" not in state and progress is not None and progress - first >= 1:
            state["remaining"] = round(since * (100 - progress) / (progress - first))

    # --- job tracking -------------------------------------------------------------------------
    async def _emit(self, kind: str, state: dict[str, Any], job: dict[str, Any] | None) -> None:
        log.info("event %s: %s", kind, (job or {}).get("file", ""))
        if self.on_event:
            try:
                await self.on_event(kind, state, job)
            except Exception:
                log.exception("event handler failed")

    async def _track_job(self, phase: str, state: dict[str, Any], raw_progress: float = 0.0) -> None:
        progress = float(state.get("progress") or 0)
        file = state.get("file") or ""
        job = self._job
        if job is None:
            if phase in ACTIVE_PHASES:
                job = self._job = {
                    "id": self.store.start_job(file or "Unknown file"),
                    "file": file or "Unknown file",
                    "started": time.time(),
                    "max_progress": 0.0,
                    "p0": progress,
                }
                self._cancel_seen = False
                await self._emit("started", state, job)
            else:
                return
        if file and job["file"] != file:
            job["file"] = file
        job["max_progress"] = max(job["max_progress"], progress, raw_progress if phase in ACTIVE_PHASES else 0)
        if phase in ACTIVE_PHASES:
            job["last_remaining"] = state.get("remaining")
            self.store.update_job(
                job["id"], max_progress=job["max_progress"], layers=state.get("layer_total"), file=job["file"]
            )
            if phase == "paused" and self._prev_phase != "paused":
                await self._emit("paused", state, job)
            elif phase != "paused" and self._prev_phase == "paused":
                await self._emit("resumed", state, job)
            return
        if phase == "cancelling":
            self._cancel_seen = True
            return
        if phase in {"calibrating", "busy", "unknown"}:
            return
        # The job is over: done / error / idle.
        if phase == "error":
            result = "error"
        elif phase == "done":
            result = "complete"
        elif self._cancel_seen:
            result = "cancelled"
        elif max(job["max_progress"], raw_progress) < 95 and (job.get("last_remaining") or 1e9) > 90:
            # Idle again without having reached the end: stopped from the printer's screen.
            result = "cancelled"
        else:
            result = "complete"
        self.store.update_job(
            job["id"], max_progress=job["max_progress"], layers=state.get("layer_total"), file=job["file"]
        )
        self.store.finish_job(job["id"], result)
        self._job = None
        self._cancel_seen = False
        await self._emit(
            {"complete": "finished", "cancelled": "cancelled", "error": "error"}[result],
            state,
            {**job, "result": result, "ended": time.time()},
        )

    # --- commands -----------------------------------------------------------------------------
    async def command(self, name: str, *, on: bool | None = None) -> None:
        if not self.can_control:
            raise PrinterRejected("Control is turned off or the CheckCode is not set.")
        if name in {"pause", "resume", "cancel"}:
            phase = self.state.get("phase")
            if phase not in ACTIVE_PHASES:
                raise PrinterRejected("There is no print in progress.")
            if name == "resume" and phase != "paused":
                raise PrinterRejected("The print is not paused.")
            if name == "pause" and phase == "paused":
                raise PrinterRejected("The print is already paused.")
            await self.printer.job({"pause": "pause", "resume": "continue", "cancel": "cancel"}[name])
            if name == "cancel":
                self._cancel_seen = True
        elif name == "light":
            await self.printer.set_light(bool(on))
        else:
            raise ValueError(name)
        self.poke()
