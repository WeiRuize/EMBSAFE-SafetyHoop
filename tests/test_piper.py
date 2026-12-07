import asyncio
import time
import unittest
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web

from examples.piper_readonly_probe import inspect
from safetyhoop.piper_can import DRIVES, MOTORS, STATUS, PiperCan, kernel_can_channel, usb_bus_address
from safetyhoop.piper_control import stop_piper
from safetyhoop.piper_gate import JointGate, watch_can


def arm_feedback(arm):
    now = time.monotonic()
    arm.frames[STATUS] = (now, b"\x01" + bytes(7))
    for frame_id in MOTORS:
        arm.frames[frame_id] = (now, bytes(8))
    enabled = b"\0\0\0\0\0\x40\0\0"
    for frame_id in DRIVES:
        arm.frames[frame_id] = (now, enabled)


def feedback(stamp, state):
    return SimpleNamespace(
        time_stamp=stamp,
        arm_status=SimpleNamespace(ctrl_mode=1, arm_status=state, motion_status=0),
    )


class PiperUsbTests(unittest.TestCase):
    def test_kernel_channel_follows_selected_usb_device(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            device = root / "3-1.1"
            interface = device / "3-1.1:1.0"
            (interface / "net/can4").mkdir(parents=True)
            (root / "unrelated/net/can0").mkdir(parents=True)
            self.assertIsNone(kernel_can_channel(device))
            (interface / "driver").symlink_to(root / "gs_usb")
            self.assertEqual(kernel_can_channel(device), "can4")
            (interface / "net/can5").mkdir()
            with self.assertRaises(OSError):
                kernel_can_channel(device)

    def test_alias_follows_reenumeration(self):
        with TemporaryDirectory() as directory:
            dev = Path(directory)
            ports = dev / "bus/usb/004"
            ports.mkdir(parents=True)
            alias = dev / "piper-can"
            for address in (7, 8):
                node = ports / f"{address:03}"
                node.touch()
                alias.symlink_to(node)
                self.assertEqual(usb_bus_address("piper-can", dev), (4, address))
                node.unlink()
                with self.assertRaises(FileNotFoundError):
                    usb_bus_address("piper-can", dev)
                alias.unlink()

    def test_numeric_selection_and_invalid_alias(self):
        self.assertEqual(usb_bus_address("4:7"), (4, 7))
        with self.assertRaises(ValueError):
            usb_bus_address("../other")


class PiperPermissionTests(unittest.TestCase):
    def test_permission_stays_revoked_after_driver_feedback_recovers(self):
        arm = PiperCan(None)
        arm_feedback(arm)
        gate = JointGate(":memory:", arm)
        self.addCleanup(gate.db.close)
        gate.epoch = "test-epoch"
        self.assertEqual(gate.permit(), "test-epoch")

        now, enabled = arm.frames[0x263]
        arm.frames[0x263] = (now - .3, enabled)
        with self.assertLogs("safetyhoop.piper_gate", level="WARNING") as logs:
            self.assertIsNone(gate.permit())
        self.assertIn("J3 驱动反馈 0x263", logs.output[0])
        arm.frames[0x263] = (now, enabled)
        self.assertTrue(arm.healthy())
        self.assertIsNone(gate.permit())
        self.assertIn("J3 驱动反馈 0x263", gate.permit_revoked_reason)


class PiperLimitStartTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.arm = Mock()
        self.arm.health_issue.return_value = None
        self.arm.end_limits = AsyncMock(return_value=(10, 5, 20, 5))
        self.gate = JointGate(":memory:", self.arm)
        self.addCleanup(self.gate.db.close)
        self.gate.epoch = "approved"
        self.gate.previous_linear_limit = 20
        self.gate.prepared_until = time.monotonic() + 65

    async def test_noisy_first_speed_sample_recovers_without_writes(self):
        self.arm.motion_finished.side_effect = lambda: self.arm.motion_finished.call_count > 1
        test_id, cap = await self.gate.start_linear_test("approved")
        self.assertEqual(cap, 10)
        self.assertEqual(self.gate.linear_test[:2], (test_id, "approved"))
        self.arm.end_limits.assert_awaited_once()
        self.arm.set_linear_limit.assert_not_called()
        self.arm.move_forward.assert_not_called()

    async def test_lock_while_waiting_cannot_start_old_trial(self):
        self.arm.motion_finished.return_value = False
        asyncio.get_running_loop().call_later(.04, self.gate.revoke_permit, "收到新的联锁停机请求")
        with self.assertRaises(web.HTTPConflict) as caught:
            await self.gate.start_linear_test("approved")
        self.assertIn("新的联锁", caught.exception.text)
        self.assertIsNone(self.gate.linear_test)

    async def test_continuous_motion_and_incorrect_limit_are_distinguished(self):
        self.arm.motion_finished.return_value = False
        self.arm.feedback.return_value = (time.monotonic(), bytes((1, 0, 0, 0, 1, 0, 0, 0)))
        self.arm.rest.return_value = False
        with self.assertRaises(web.HTTPConflict) as caught:
            await self.gate.start_linear_test("approved")
        self.assertIn("尚未确认停稳", caught.exception.text)
        self.arm.end_limits.return_value = (20, 5, 20, 5)
        with self.assertRaises(web.HTTPConflict) as caught:
            await self.gate.start_linear_test("approved")
        self.assertIn("回读为 20 mm/s，预期 10 mm/s", caught.exception.text)
        self.assertIsNone(self.gate.linear_test)
        self.arm.move_forward.assert_not_called()


class PiperReconnectTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_feedback_loss_keeps_link_and_full_loss_reconnects_locked(self):
        first, second = PiperCan(Mock()), PiperCan(Mock())
        gate = JointGate(":memory:", PiperCan(None))
        self.addCleanup(gate.db.close)
        gate.ticket = (7, "stop-request")
        gate.locked = True
        opened, closed = [], []

        @contextmanager
        def connect(_interface):
            arm = (first, second)[len(opened)]
            arm_feedback(arm)
            opened.append(arm)
            try:
                yield arm
            finally:
                closed.append(arm)

        async def wait_for(predicate):
            async def poll():
                while not predicate():
                    await asyncio.sleep(.01)
            await asyncio.wait_for(poll(), 3)

        with (patch("safetyhoop.piper_gate.open_can", connect),
              patch("safetyhoop.piper_gate.CAN_SILENCE_SECONDS", .12),
              self.assertLogs("safetyhoop.piper_gate")):
            watcher = asyncio.create_task(watch_can(gate, "usb:piper-can"))
            try:
                await wait_for(lambda: gate.can_state == "receiving")
                gate.epoch = "old-epoch"
                del first.frames[0x263]
                await wait_for(lambda: gate.epoch is None)
                self.assertEqual(opened, [first])
                self.assertEqual(gate.can_state, "receiving")
                self.assertIn("0x263", gate.permit_revoked_reason)
                gate.hold_target = (0,) * 6
                gate.confirmed = gate.ticket
                first.frames.clear()
                await wait_for(lambda: gate.can_state == "reconnecting")
                self.assertIsNone(gate.arm.feedback(STATUS))
                await wait_for(lambda: gate.can_state == "receiving" and gate.arm is second)
                self.assertTrue(second.healthy())
                self.assertIsNone(gate.permit())
                self.assertIsNone(gate.confirmed)
                self.assertIsNone(gate.hold_target)
                self.assertEqual(gate.ticket, (7, "stop-request"))
                self.assertEqual(closed, [first])
                first.bus.send.assert_not_called()
                second.bus.send.assert_not_called()
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
        self.assertEqual(closed, [first, second])


class Clock:
    def __init__(self):
        self.now = 100.

    def time(self):
        return self.now

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class PiperTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.arm = Mock()
        sdk = SimpleNamespace(C_PiperInterface_V2=Mock(return_value=self.arm))
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict("sys.modules", {"piper_sdk": sdk}))
        stack.enter_context(patch("safetyhoop.piper.time", self.clock))
        stack.enter_context(patch("safetyhoop.piper_control.time", self.clock))
        stack.enter_context(patch("examples.piper_readonly_probe.time", self.clock))
        self.sdk = sdk

    def test_stop_requires_distinct_new_emergency_samples(self):
        self.arm.GetArmStatus.side_effect = [
            feedback(99, 1), feedback(100.01, 1), feedback(100.02, 0),
            feedback(100.03, 1), feedback(100.04, 1),
        ]
        result = stop_piper({"interface": "can0"})
        self.assertEqual(result.state, "device_ack")
        self.assertIn("实际停稳待核验", result.detail)
        self.assertEqual(self.arm.GetArmStatus.call_count, 5)
        self.sdk.C_PiperInterface_V2.assert_called_once_with("can0", judge_flag=False)
        self.arm.ConnectPort.assert_called_once_with(piper_init=False)
        self.arm.EmergencyStop.assert_called_once_with(0x01)
        self.arm.ResetPiper.assert_not_called()
        self.arm.DisconnectPort.assert_called_once()

    def test_repeated_or_old_status_never_confirms_a_stop(self):
        for stamp in (99., 100.01):
            with self.subTest(stamp=stamp):
                self.clock.now = 100.
                self.arm.GetArmStatus.return_value = feedback(stamp, 1)
                result = stop_piper({"interface": "can0"})
                self.assertEqual(result.state, "unknown")

    def test_readonly_probe_requests_version_without_arm_commands(self):
        self.arm.GetArmStatus.side_effect = [feedback(0, 0), feedback(100.01, 0)]
        self.arm.GetPiperFirmwareVersion.side_effect = [-0x4AF, "S-V1.5-8"]
        result = inspect("can0")
        self.assertEqual((result["firmware"], result["control_mode"], result["arm_status"]), ("S-V1.5-8", 1, 0))
        self.arm.SearchPiperFirmwareVersion.assert_called_once()
        self.arm.EmergencyStop.assert_not_called()
        self.arm.PiperInit.assert_not_called()
        self.arm.ResetPiper.assert_not_called()
        self.arm.DisconnectPort.assert_called_once()
