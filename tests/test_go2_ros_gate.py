import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from safetyhoop.adapters import GO2_CONTROL, StopOutcome
from safetyhoop.go2_ros_gate import COMMAND_AGE_NS, VelocityGate, create_app, wait_for_rest
from safetyhoop.interlock import MotionInterlock
from safetyhoop.state import State, StopConflict

ZERO = (0.,) * 6
MOVE = (.1, 0., 0., 0., 0., 0.)


class Go2GateTests(unittest.IsolatedAsyncioTestCase):
    async def test_wait_for_rest_tolerates_deceleration_and_requires_consecutive_samples(self):
        feedback = iter([False, False, True, True, False, True, True, True, True])
        samples = []

        async def sample():
            samples.append(next(feedback))
            return samples[-1]

        self.assertTrue(await wait_for_rest(sample, interval=0))
        self.assertEqual(len(samples), 9)

    async def test_recheck_confirms_current_lock_without_stopping_again_or_releasing(self):
        gate = VelocityGate(":memory:")
        self.addCleanup(gate.db.close)
        stationary = False
        stops = 0

        async def stop():
            nonlocal stops
            stops += 1
            return True

        async def settled():
            return stationary

        class Fallback:
            async def stop(self):
                return StopOutcome("adapter_ack", "fallback receipt")

        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            sock = str(Path(folder) / "gate.sock")
            app = create_app(gate, "go2", lambda: True, stop, settled)
            runner = web.AppRunner(app)
            await runner.setup()
            await web.UnixSite(runner, sock).start()
            state = State(":memory:", {"go2": {"driver": Fallback(), "interlock": MotionInterlock(sock),
                                             "interlock_scope": "ros_cmd_vel", "control_profile": GO2_CONTROL}})
            try:
                row = state.request_stop("current", "go2", "dashboard", "moving")
                self.assertEqual((await state.wait_stop(row))["state"], "adapter_ack")
                with self.assertRaises(StopConflict):
                    await state.recheck_lock("go2", "current")
                stationary = True
                with self.assertRaises(StopConflict):
                    await state.recheck_lock("go2", "older")
                await state.recheck_lock("go2", "current")
                self.assertEqual(state.get_stop("current")["state"], "interlock_ack")
                self.assertEqual(state.reviewable_lock("go2", "current")["phase"], "locked")
                self.assertEqual(stops, 1)
                self.assertFalse(gate.forward(MOVE, 10, 10))
                self.assertEqual(gate.ticket, (1, "current", 1))
            finally:
                await state.shutdown()
                await runner.cleanup()

    async def test_continuous_velocity_requires_approval_neutral_and_a_fresh_command(self):
        gate = VelocityGate(":memory:")
        self.addCleanup(gate.db.close)

        async def confirmed():
            return True

        app = create_app(gate, "go2", lambda: True, confirmed, confirmed)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        request = {"robot_id": "go2", "request_id": "stop-1", "generation": 1}
        response = await client.post("/interlock/lock", json=request)
        self.assertEqual((await response.json())["state"], "locked")
        now = time.time_ns()
        for ns in range(now, now + 5):
            self.assertFalse(gate.forward(MOVE, ns, ns))
        old = time.time_ns()
        response = await client.post("/interlock/release", json=request)
        self.assertEqual((await response.json())["state"], "released")
        now = time.time_ns()
        self.assertFalse(gate.forward(ZERO, old, now))
        self.assertFalse(gate.forward(MOVE, now, now))
        self.assertFalse(gate.forward(ZERO, now + 1, now + 1 + COMMAND_AGE_NS + 1))
        self.assertFalse(gate.forward(ZERO, now + 2, now + 2))
        self.assertFalse(gate.forward(MOVE, now + 1, now + 3))
        self.assertTrue(gate.forward(MOVE, now + 3, now + 3))
        self.assertEqual(gate.forwarded, 1)

    async def test_new_stop_wins_a_racing_release_and_persists_on_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "gate.sqlite3"
            gate = VelocityGate(database)
            lock_entered = asyncio.Event()
            resume_release = asyncio.Event()
            checks = 0

            async def stopped():
                return True

            async def settled():
                nonlocal checks
                checks += 1
                if checks == 2:
                    lock_entered.set()
                    await resume_release.wait()
                return True

            app = create_app(gate, "go2", lambda: True, stopped, settled)
            async with TestClient(TestServer(app)) as client:
                first = {"robot_id": "go2", "request_id": "first", "generation": 1}
                second = {"robot_id": "go2", "request_id": "second", "generation": 2}
                self.assertEqual((await client.post("/interlock/lock", json=first)).status, 200)
                release = asyncio.create_task(client.post("/interlock/release", json=first))
                try:
                    await asyncio.wait_for(lock_entered.wait(), 1)
                    self.assertEqual((await client.post("/interlock/lock", json=second)).status, 200)
                finally:
                    resume_release.set()
                self.assertEqual((await release).status, 409)
            gate.db.close()
            restarted = VelocityGate(database)
            try:
                self.assertEqual(restarted.ticket, (2, "second", 1))
                self.assertFalse(restarted.release((2, "second"), 10))
                self.assertFalse(restarted.forward(MOVE, 11, 11))
            finally:
                restarted.db.close()
