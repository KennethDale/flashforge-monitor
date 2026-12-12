import asyncio

from flashforge_monitor.camera import BOUNDARY, CameraHub, split_frames
from flashforge_monitor.simulator import FRAME, SimPrinter


def test_split_frames_keeps_partial():
    buf = bytearray(b"junk" + FRAME + b"--x\r\n" + FRAME + FRAME[:50])
    frames = split_frames(buf)
    assert frames == [FRAME, FRAME]
    assert bytes(buf) == FRAME[:50]
    buf += FRAME[50:]
    assert split_frames(buf) == [FRAME]


async def test_hub_shares_one_upstream(sim: SimPrinter):
    hub = CameraHub(lambda: f"http://127.0.0.1:{sim.camera_port}/?action=stream", grace=0.05)
    try:
        assert await hub.snapshot() == FRAME

        async def first_chunk() -> bytes:
            async for chunk in hub.frames():
                return chunk
            return b""

        a, b = await asyncio.gather(first_chunk(), first_chunk())
        assert a.startswith(f"--{BOUNDARY}".encode()) and FRAME in a and FRAME in b
        await asyncio.sleep(0.2)
        assert hub._task is None  # closed after the last viewer left
    finally:
        await hub.shutdown()


async def test_hub_reports_unavailable_camera():
    hub = CameraHub(lambda: "http://127.0.0.1:1/?action=stream", grace=0.05)
    try:
        assert await hub.snapshot(timeout=1.5) is None
        assert hub.error
    finally:
        await hub.shutdown()
