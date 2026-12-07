import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from deploy.hardware import binding, detect, enrollment, register, supervise
from safetyhoop.state import State


class HardwareTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profile = self.root / "piper-lab"
        self.profile.mkdir()
        self.cfg = dict(robot=dict(id="piper-lab", model="piper"), hoop=dict(
            peer_id="board", robot_id="piper-lab", certificate_sha256="ab"*32))
        self.record = binding(self.cfg, "CAN001")

    def usb(self, port, serial, address):
        path = self.root / "bus/usb/devices" / port
        path.mkdir(parents=True)
        for name, value in dict(idVendor="1d50", idProduct="606f", serial=serial,
                                busnum="1", devnum=address).items():
            (path / name).write_text(value)
        return path

    def test_go2_replug_requires_review_receipt_and_new_neutral(self):
        from safetyhoop.go2_ros_gate import VelocityGate
        db = self.root / "gateway.db"
        state = State(db, {})
        self.addCleanup(state.db.close)
        gate = VelocityGate(":memory:")
        self.addCleanup(gate.db.close)
        gate.lock((1, "request"))
        gate.confirmed = (1, "request")
        gate.release((1, "request"), 5)
        gate.disarm()
        gate.resume_reviewed(db, "go2", 10)
        self.assertIsNone(gate.cutoff_ns)
        state.db.execute("INSERT INTO stops VALUES ('request','go2','dashboard','test','interlock_ack','',1,1,0,NULL)")
        state.event("info", "interlock.released", "review", "go2", "request")
        state.db.execute("INSERT INTO interlocks VALUES ('go2','new',2,'unconfirmed')")
        state.db.commit()
        gate.resume_reviewed(db, "go2", 10)
        self.assertIsNone(gate.cutoff_ns)
        state.db.execute("DELETE FROM interlocks")
        state.db.commit()
        gate.resume_reviewed(db, "go2", 10)
        self.assertFalse(gate.forward((0,)*6, 9, 11))
        self.assertFalse(gate.forward((1,)*6, 11, 11))
        self.assertFalse(gate.forward((0,)*6, 12, 12))
        self.assertTrue(gate.forward((1,)*6, 13, 13))

    def test_enrollment_is_idempotent_and_refuses_reassignment(self):
        register(self.profile, self.record)
        register(self.profile, self.record)
        self.assertEqual(enrollment(self.profile, self.cfg), self.record)
        self.cfg["hoop"]["certificate_sha256"] = "bc"*32
        with self.assertRaises(ValueError):
            enrollment(self.profile, self.cfg)
        with self.assertRaises(ValueError):
            register(self.profile, binding(self.cfg, "CAN002"))
        other = self.root / "other"
        other.mkdir()
        for record in [dict(self.record, robot_id="other", serial="OTHER"),
                       dict(self.record, robot_id="other", certificate_sha256="bc"*32)]:
            with self.assertRaises(ValueError):
                register(other, record)

    def test_usb_absent_match_collision_and_renumber(self):
        self.usb("1-1", "OTHER", "3")
        self.assertEqual(detect(self.record, self.root), ("absent", None))
        dev = self.usb("1-2", "CAN001", "4")
        self.assertEqual(detect(self.record, self.root), ("matched", "1:4"))
        (dev / "devnum").write_text("7")
        self.assertEqual(detect(self.record, self.root), ("matched", "1:7"))
        self.usb("2-2", "CAN001", "3")
        self.assertEqual(detect(self.record, self.root), ("ambiguous", None))

    def test_go2_uses_live_reply_and_carrier_generation(self):
        self.cfg["robot"].update(model="go2", interface="eth1")
        mac = "a2:bb:cc:dd:ee:ff"
        record = binding(self.cfg, address="192.168.123.161", mac=mac)
        port = self.root / "class/net/eth1"
        port.mkdir(parents=True)
        (port/"carrier_changes").write_text("12")
        (port/"carrier").write_text("1")
        runner = Mock(return_value=Mock(stdout=f"Unicast reply from 192.168.123.161 [{mac}]",
                                        returncode=0, stderr=""))
        self.assertEqual(detect(record, self.root, runner), ("matched","12"))
        runner.return_value.stdout += " [11:11:11:11:11:11]"
        self.assertEqual(detect(record, self.root, runner), ("mismatch",None))
        (port/"carrier").write_text("0")
        self.assertEqual(detect(record, self.root, runner), ("absent",None))

    def test_hotplug_starts_only_one_gate_per_attachment(self):
        events = iter([("absent", None), ("matched","1:4"), ("matched","1:4"),
                       ("ambiguous",None), ("matched","1:8")])
        children = [Mock(), Mock()]
        for child in children:
            child.poll.return_value = None
        spawn = Mock(side_effect=children)
        with self.assertRaises(StopIteration):
            supervise(self.record, ["gate", "--interface", "usb:piper-can"], self.root/"status.json",
                      probe=lambda _: next(events), spawn=spawn, sleep=lambda _: None)
        self.assertEqual([call.args[0][-1] for call in spawn.call_args_list],
                         ["usb:1:4@CAN001","usb:1:8@CAN001"])
        for child in children:
            child.terminate.assert_called_once()
        self.assertEqual(json.loads((self.root/"status.json").read_text())["state"],"matched")


class BoundStopTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_gate_retains_lock_without_fallback_write(self):
        from unittest.mock import AsyncMock
        from safetyhoop.adapters import GO2_CONTROL
        driver = Mock(stop=AsyncMock())
        state = State(":memory:", {"go2": dict(driver=driver, hardware_state="absent",
                         interlock=Mock(change=AsyncMock(return_value=False)), control_profile=GO2_CONTROL)})
        self.addCleanup(state.db.close)
        row = await state.wait_stop(state.request_stop("one","go2","dashboard","test"))
        self.assertEqual(row["state"], "unknown")
        self.assertEqual(state.get_interlock("go2")["phase"], "unconfirmed")
        driver.stop.assert_not_called()
