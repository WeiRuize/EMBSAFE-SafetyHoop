"""Board-side acceptance with a virtual PiPER, real position IK and vendor FK."""
import asyncio
import math
import struct
import tempfile
import time
from contextlib import AsyncExitStack
from pathlib import Path

from aiohttp import web
from piper_sdk.kinematics.piper_fk import C_PiperForwardKinematics

from examples.piper_eef_forward import execute
from safetyhoop.piper_can import DRIVES, JOINTS, STATUS, PiperCan
from safetyhoop.piper_gate import JointGate, create_apps


class VirtualArm(PiperCan):
    def __init__(self):
        super().__init__(None)
        self.joints = [-1691, 17994, -4324, 1833, 4766, -3053]
        self.fk = C_PiperForwardKinematics(1)
        self.mode = 1
        self.limit = 100
        self.trace = []

    def feedback(self, addr, age=None):
        data = bytes(8)
        if addr == STATUS:
            data = bytes((1, 0, self.mode, 0, 0, 0, 0, 0))
        elif addr in DRIVES:
            data = bytes(5) + b"\x40\0\0"
        return time.monotonic(), data

    def positions(self, ids, after=0):
        assert ids == JOINTS
        return tuple(self.joints)

    def end_pose(self):
        pose = self.fk.CalFK([math.radians(q / 1000) for q in self.joints])[-1]
        return [round(v * 1000) for v in pose]

    def send(self, addr, data):
        if addr == 0x151:
            self.mode = data[1]
            assert self.mode == 1
            return
        assert 0x155 <= addr <= 0x157
        k = (addr - 0x155) * 2
        self.joints[k:k+2] = struct.unpack(">ii", data)
        if addr == 0x157:
            self.trace.append(self.end_pose()[:3])

    async def confirm_hold(self, target, after):
        return tuple(target) == tuple(self.joints)

    async def end_limits(self):
        return (self.limit, 10, 100, 100)

    async def set_linear_limit(self, value, current):
        self.limit = value


async def main():
    with tempfile.TemporaryDirectory(dir="/tmp") as d:
        runtime = Path(d)
        arm = VirtualArm()
        gate = JointGate(runtime / "latch.db", arm)
        try:
            async with AsyncExitStack() as stack:
                for app, name in zip(create_apps(gate, "piper-lab"), ("control.sock", "motion.sock")):
                    runner = web.AppRunner(app)
                    await runner.setup()
                    stack.push_async_callback(runner.cleanup)
                    await web.UnixSite(runner, str(runtime / name)).start()
                ticket = (1, "qualified")
                assert await gate.lock(ticket)
                await gate.prepare_linear_test(ticket)
                assert await gate.release(ticket, limited=True)
                start = arm.end_pose()
                await execute(runtime)
                assert arm.limit == 100 and gate.permit() is None
                assert max(max(abs(y-start[1]), abs(z-start[2])) for _, y,z in arm.trace) < 1500

                # A second run from the same simulated pose is interrupted and reviewed.
                arm.joints[:] = [-1691, 17994, -4324, 1833, 4766, -3053]
                ticket = (2, "interrupt")
                assert await gate.lock(ticket) and await gate.release(ticket, limited=False)
                count = gate.forwarded
                task = asyncio.create_task(execute(runtime))
                while gate.forwarded < count + 3 and not task.done():
                    await asyncio.sleep(.015)
                assert gate.forwarded >= count + 3
                ticket = (3, "new-lock")
                assert await gate.lock(ticket)
                stopped = gate.forwarded
                assert await gate.release(ticket, limited=False)
                try:
                    await task
                except RuntimeError:
                    pass
                else:
                    raise AssertionError("Old trajectory survived release")
                assert gate.forwarded == stopped
                print("PASS: 300 mm from independent SDK FK; original limit restored; lock+review cancels old run")
        finally:
            gate.db.close()


if __name__ == "__main__":
    asyncio.run(main())
