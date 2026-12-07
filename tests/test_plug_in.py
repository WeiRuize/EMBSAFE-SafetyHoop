import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock

from aiohttp.test_utils import TestClient, TestServer

from safetyhoop.piper_gate import JointGate, create_apps
from safetyhoop.state import State


class PlugInTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.gateway = State(self.root / "gateway.db", {})
        self.addCleanup(self.gateway.db.close)
        self.arm = Mock()
        self.arm.health_issue.return_value = None
        self.arm.feedback.side_effect = lambda _: (time.monotonic(), bytes(8))
        self.arm.hold_position.return_value = [0] * 6
        self.arm.confirm_hold = AsyncMock(return_value=True)
        self.restart()

    def restart(self):
        self.gate = JointGate(self.root / "latch.db", self.arm,
                              gateway_database=self.root / "gateway.db", robot_id="piper")
        self.addCleanup(self.gate.db.close)
        gate = self.gate
        self.addCleanup(lambda: gate.audit and gate.audit.close())
        self.gate.can_state = "receiving"

    async def test_insert_lock_restart_review_reinsert(self):
        first = self.gate.permit()
        self.assertTrue(first)
        self.arm.hold_position.assert_not_called()
        self.arm.move_joints.assert_not_called()
        self.restart()
        self.assertNotEqual(first, self.gate.permit())
        ticket = (12, "stop")
        self.assertTrue(await self.gate.lock(ticket))
        self.restart()
        self.assertIsNone(self.gate.permit())
        self.assertFalse(await self.gate.release(ticket))
        self.assertTrue(await self.gate.recheck(ticket))
        self.assertTrue(await self.gate.release(ticket))
        second = self.gate.permit()
        self.restart()
        third = self.gate.permit()
        self.assertTrue(third)
        self.assertNotIn(third, (first, second))
        self.assertFalse(await self.gate.lock(ticket))

    async def test_gateway_stop_while_usb_absent_and_old_receipts(self):
        db = self.gateway.db
        self.assertTrue(self.gate.permit())
        db.execute("INSERT INTO interlocks VALUES ('piper','unseen',9,'unconfirmed')")
        db.commit()
        self.restart()
        self.assertIsNone(self.gate.permit())
        self.assertIsNone(self.gate.epoch)
        db.execute("DELETE FROM interlocks")
        db.commit()
        with self.gate.db:
            self.gate.db.execute("INSERT INTO latch VALUES (1,9,'unseen')")
        self.restart()
        self.assertIsNone(self.gate.permit())
        db.execute("INSERT INTO stops VALUES ('unseen','piper','dashboard','test','interlock_ack','',1,1,0,NULL)")
        db.execute("UPDATE stops SET rowid=9")
        self.gateway.event("info","interlock.released","review","piper","unseen")
        self.assertTrue(self.gate.permit())

    async def test_missing_gateway_and_missing_feedback_do_not_arm(self):
        self.gate.gateway_database = self.root / "absent"
        self.assertIsNone(self.gate.permit())
        self.assertFalse(self.gate.gateway_database.exists())
        self.gate.gateway_database = self.root / "gateway.db"
        self.arm.health_issue.return_value = "missing feedback"
        self.assertIsNone(self.gate.permit())
        self.arm.health_issue.return_value = None
        self.assertTrue(self.gate.permit())

    async def test_pico_joint_and_gripper_old_commands_rejected_after_review(self):
        _, app = create_apps(self.gate, "piper")
        async with TestClient(TestServer(app)) as client:
            async def post(path, **fields):
                return await client.post("/motion/" + path, json={"robot_id":"piper", **fields})
            first = (await (await post("epoch")).json())["epoch"]
            def commands():
                return (("joint", dict(joints_mdeg=[0]*6, speed_pct=5, installation=1)),
                        ("gripper", dict(opening_um=10000, effort_mnm=500)))
            async def check(epoch, status):
                for path, data in commands():
                    reply = await post(path, epoch=epoch, issued_ns=time.monotonic_ns(), **data)
                    self.assertEqual(reply.status, status, await reply.text())
            await check(first, 200)
            self.assertTrue(await self.gate.lock((1,"stop")))
            await check(first, 409)
            self.assertTrue(await self.gate.release((1,"stop")))
            await check(first, 409)
            self.assertEqual(self.arm.move_joints.call_count,1)
            self.assertEqual(self.arm.move_gripper.call_count,2)  # user command and lock-time hold
            second = (await (await post("epoch")).json())["epoch"]
            await check(second, 200)
