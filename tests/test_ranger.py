import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from safetyhoop.__main__ import load_config
from safetyhoop.adapters import RangerMiniV3


class RangerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.config = {"model": "ranger-mini", "helper": "/opt/bin/ranger-mini-v3", "variant": "v3"}

    async def test_unassigned_port_never_launches_can_helper(self):
        driver = RangerMiniV3(self.config)
        with patch("safetyhoop.adapters.run_stop_command", new_callable=AsyncMock) as run:
            self.assertEqual(await driver.feedback(), {"status": "unconfigured"})
            self.assertEqual((await driver.stop()).state, "failed")
            run.assert_not_awaited()

    async def test_feedback_and_stop_use_separate_helper_operations(self):
        driver = RangerMiniV3({**self.config, "interface": "can1"})
        with patch("safetyhoop.adapters.run_stop_command", new_callable=AsyncMock) as run:
            run.return_value = (0, b'{"battery_v":24.6,"linear_m_s":0.0}')
            self.assertEqual((await driver.feedback())["battery_v"], 24.6)
            run.assert_awaited_with([self.config["helper"], "feedback", "can1"], capture_output=True)
            run.return_value = (4, b"")
            self.assertEqual(await driver.feedback(), {"status": "offline"})
            for code, expected in [(0, "dispatched"), (5, "failed"), (6, "unknown")]:
                run.return_value = code
                self.assertEqual((await driver.stop()).state, expected)
                run.assert_awaited_with([self.config["helper"], "stop", "can1"])

    def test_scout_control_config_cannot_activate_ranger(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "gateway.json"
            cfg = {"robot": {"id": "base", **self.config, "variant": "omni"},
                   "hoop": {"peer_id": "peer", "robot_id": "base", "certificate_sha256": "0" * 64}}
            path.write_text(json.dumps(cfg))
            with self.assertRaisesRegex(ValueError, "variant=v3"):
                load_config(path)
