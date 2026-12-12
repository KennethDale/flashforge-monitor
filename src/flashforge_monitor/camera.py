"""Shares the printer's single MJPEG stream between any number of viewers."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable

import httpx

log = logging.getLogger("flashforge_monitor.camera")

SOI, EOI = b"\xff\xd8", b"\xff\xd9"
BOUNDARY = "ffmframe"


def split_frames(buffer: bytearray) -> list[bytes]:
    """Remove and return every complete JPEG in ``buffer``; keep the partial rest."""
    frames: list[bytes] = []
    while True:
        start = buffer.find(SOI)
        if start < 0:
            buffer.clear()
            return frames
        end = buffer.find(EOI, start + 2)
        if end < 0:
            del buffer[:start]
            return frames
        frames.append(bytes(buffer[start : end + 2]))
        del buffer[: end + 2]


class CameraHub:
    """Opens the printer camera while somebody is watching and closes it a few seconds after."""

    def __init__(self, url: Callable[[], str], *, grace: float = 5.0) -> None:
        self._url = url
        self._grace = grace
        self._frame: bytes | None = None
        self._seq = 0
        self._cond = asyncio.Condition()
        self._viewers = 0
        self._task: asyncio.Task[None] | None = None
        self._stop_handle: asyncio.TimerHandle | None = None
        self.error = ""

    @property
    def latest(self) -> bytes | None:
        return self._frame

    async def _pump(self) -> None:
        backoff = 1.0
        while True:
            try:
                async with (
                    httpx.AsyncClient(timeout=httpx.Timeout(5.0, read=10.0)) as client,
                    client.stream("GET", self._url()) as response,
                ):
                    response.raise_for_status()
                    self.error = ""
                    backoff = 1.0
                    buffer = bytearray()
                    async for chunk in response.aiter_bytes():
                        buffer += chunk
                        if len(buffer) > 4_000_000:
                            buffer.clear()
                        for frame in split_frames(buffer):
                            async with self._cond:
                                self._frame = frame
                                self._seq += 1
                                self._cond.notify_all()
            except asyncio.CancelledError:
                raise
            except (httpx.HTTPError, OSError) as error:
                self.error = "The printer camera is not available."
                log.info("camera: %s", error)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 15.0)

    def _acquire(self) -> None:
        self._viewers += 1
        if self._stop_handle:
            self._stop_handle.cancel()
            self._stop_handle = None
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._pump(), name="camera-pump")

    def _release(self) -> None:
        self._viewers -= 1
        if self._viewers <= 0:
            self._stop_handle = asyncio.get_running_loop().call_later(self._grace, self._stop)

    def _stop(self) -> None:
        if self._viewers <= 0 and self._task:
            self._task.cancel()
            self._task = None
            self._frame = None

    async def shutdown(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def snapshot(self, timeout: float = 8.0) -> bytes | None:
        self._acquire()
        try:
            async with self._cond:
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(timeout):
                        await self._cond.wait_for(lambda: self._frame is not None)
            return self._frame
        finally:
            self._release()

    async def frames(self) -> AsyncIterator[bytes]:
        """Yield multipart/x-mixed-replace chunks until the client goes away."""
        self._acquire()
        try:
            seen = -1
            while True:
                async with self._cond:
                    try:
                        async with asyncio.timeout(15.0):
                            await self._cond.wait_for(lambda last=seen: self._seq != last)
                    except TimeoutError:
                        if not self.error:
                            continue
                        return
                    seen = self._seq
                    frame = self._frame
                if frame:
                    yield (
                        (f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n").encode()
                        + frame
                        + b"\r\n"
                    )
        finally:
            self._release()
