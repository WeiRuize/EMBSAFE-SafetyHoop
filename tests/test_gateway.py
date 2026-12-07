import asyncio
from aiohttp.helpers import ceil_timeout
import json
import struct
import tempfile
import unittest

from async_case import AsyncCase
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from aiohttp import ClientSession, UnixConnector, WSServerHandshakeError, WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer

from examples.perception_to_stop import run_closed_loop, simulated_decision
from safetyhoop.adapters import G1D, SimulatedRobot, StopOutcome, stop_go2
from safetyhoop.demo import run_demo
from safetyhoop.interlock import MotionInterlock
from safetyhoop.peer import connect_simulated_hoop
from safetyhoop.protocol import message
from safetyhoop.server import GATEWAY, Gateway, create_app
from safetyhoop.state import State, StopConflict

TOKEN = "isolated-test-token"


async def receive(ws, kind):
    async with ceil_timeout(3):
        while True:
            data = await ws.receive_json()
            if data["type"] == kind:
                return data


async def stop_challenge(ws, robot_id, request_id):
    await ws.send_json(message("stop.challenge", robot_id=robot_id, request_id=request_id))
    return (await receive(ws, "stop.challenge.ok"))["nonce"]


async def operator_stop(client, origin, robot_id, request_id):
    data = {"robot_id": robot_id, "request_id": request_id}
    async with client.post("/api/stop-challenge", json=data, headers=origin) as response:
        response.raise_for_status()
        data["nonce"] = (await response.json())["nonce"]
    return await client.post("/api/stop", json=data, headers=origin)


async def wait_dashboard(ws, condition):
    async with ceil_timeout(5):
        while True:
            snapshot = await ws.receive_json()
            if condition(snapshot):
                return snapshot


class GatewayTests(AsyncCase):
    async def asyncSetUp(self):
        self.app = create_app(token=TOKEN)
        self.client = await self.enterAsyncContext(TestClient(TestServer(self.app)))
        self.url = str(self.client.make_url("")).rstrip("/")
        self.origin = {"Origin": self.url}
        self.auth = {"Authorization": f"Bearer {TOKEN}"}
        self.hello = message("hello", peer_id="test-hoop")
        self.gateway = self.app[GATEWAY]

    async def connect(self, channel):
        ws = await self.enterAsyncContext(
            self.client.ws_connect("/ws/hoop/" + channel, headers=self.auth, max_msg_size=2**21)
        )
        await ws.send_json(self.hello)
        self.assertIn("go2", (await receive(ws, "hello.ok"))["robot_ids"])
        return ws

    async def test_perception_and_stop_round_trip(self):
        control = await self.connect("control")
        perception = await self.connect("perception")
        packet = await perception.receive(timeout=3)
        self.assertEqual(packet.type, WSMsgType.BINARY)
        header_size = struct.unpack_from("!I", packet.data)[0]
        header = json.loads(packet.data[4:4 + header_size])
        jpeg = packet.data[4 + header_size:]
        self.assertEqual(header["type"], "perception.frame")
        self.assertEqual(header["bytes"], len(jpeg))
        self.assertTrue(jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9"))
        await control.send_json(message("algorithm.result", robot_id="go2", frame_id=header["frame_id"],
                                        level="stop", engine="fixture", reason="zone"))
        await control.send_json(message("heartbeat"))
        await receive(control, "heartbeat.ok")
        self.assertIsNone(self.gateway.state.get_stop("go2-request"))
        self.assertEqual(self.gateway.state.decision["go2"]["level"], "stop")

        request = message("stop.request", robot_id="go2", request_id="go2-request",
                          nonce=await stop_challenge(control, "go2", "go2-request"),
                          frame_id=header["frame_id"], reason="zone")
        await control.send_json(request)
        self.assertEqual((await receive(control, "stop.accepted"))["state"], "pending")
        await control.send_json(request)
        self.assertEqual((await receive(control, "error"))["code"], "forbidden")
        result = await receive(control, "stop.result")
        self.assertEqual(result["state"], "simulated")
        self.assertEqual(result["frame_id"], header["frame_id"])
        self.assertEqual(self.gateway.state.db.execute("SELECT COUNT(*) FROM stops").fetchone()[0], 1)
        await control.send_json({**request, "robot_id": "piper",
                                 "nonce": await stop_challenge(control, "piper", "go2-request")})
        self.assertIn("请求 ID", (await receive(control, "error"))["error"])
        await control.send_json(message("stop.get", request_id="go2-request"))
        self.assertEqual((await receive(control, "stop.result"))["robot_id"], "go2")

    async def test_python_example_keeps_frame_linked_to_stop_receipt(self):
        port = self.client.make_url("/").port
        async with connect_simulated_hoop(port, "python-example", TOKEN) as peer:
            with redirect_stdout(StringIO()):
                receipt = await run_closed_loop(peer, "go2", simulated_decision, engine="example-placeholder")
            decision = self.gateway.state.decision["go2"]
            self.assertEqual((decision["level"], decision["frame_id"]), ("stop", receipt["frame_id"]))
            self.assertEqual((receipt["robot_id"], receipt["state"]), ("go2", "simulated"))
            self.assertEqual(receipt, message("stop.result", **self.gateway.state.get_stop(receipt["request_id"])))

    async def test_dashboard_commands_and_events(self):
        peer = asyncio.create_task(run_demo(self.url, TOKEN))
        try:
            async with self.client.ws_connect("/ws/dashboard", headers=self.origin) as ws:
                baseline = await wait_dashboard(ws, lambda s: s["links"]["control"] and s["robots"][0]["decision"])
                self.assertEqual(baseline["robots"][0]["decision"]["level"], "clear")
                capture = await self.client.get("/api/frame.jpg")
                self.assertEqual(capture.content_type, "image/jpeg")
                await capture.read()

                response = await self.client.post("/api/scenario", json={"robot_id": "go2"}, headers=self.origin)
                self.assertEqual(response.status, 202)
                stopped = await wait_dashboard(ws, lambda s: (s["robots"][0]["stop"] or {}).get("state") == "simulated")
                stop = stopped["robots"][0]["stop"]
                self.assertEqual(stop["source"], "hoop:hoop-demo")
                self.assertEqual(stopped["robots"][0]["decision"]["level"], "stop")
                self.assertTrue(any(item["request_id"] == stop["request_id"] for item in stopped["events"]))
                self.assertTrue(all(robot["stop"] is None for robot in stopped["robots"][1:]))

                review = {"robot_id": "go2", "request_id": stop["request_id"]}
                self.assertEqual(stopped["robots"][0]["interlock"]["phase"], "locked")
                response = await self.client.post("/api/reset", json={"robot_id": "go2"}, headers=self.origin)
                self.assertEqual(response.status, 409)
                challenge = await self.client.post("/api/release-challenge", json=review, headers=self.origin)
                review.update(nonce=(await challenge.json())["nonce"], confirmed=True, note="现场已清空")
                response = await self.client.post("/api/release", json=review, headers=self.origin)
                self.assertEqual(response.status, 200)
                await wait_dashboard(ws, lambda s: s["robots"][0]["stop"] is None)
                self.assertTrue(any(event["kind"] == "interlock.review" and "现场已清空" in event["text"]
                                    for event in self.gateway.state.snapshot(True, {})["events"]))
                response = await operator_stop(self.client, self.origin, "piper", "manual")
                self.assertEqual(response.status, 202)
                snapshot = await wait_dashboard(ws, lambda s: (s["robots"][2]["stop"] or {}).get("state") == "simulated")
                self.assertEqual(snapshot["robots"][2]["stop"]["source"], "dashboard")
        finally:
            peer.cancel()
            await asyncio.gather(peer, return_exceptions=True)

    async def test_release_requires_consent_and_a_challenge_for_the_current_stop(self):
        for robot_id in ("go2", "piper"):
            await operator_stop(self.client, self.origin, robot_id, "first-" + robot_id)
            await self.gateway.state.wait_stop(self.gateway.state.get_stop("first-" + robot_id))
        review = {"robot_id": "go2", "request_id": "first-go2"}
        response = await self.client.post("/api/release-challenge", json=review, headers=self.origin)
        review["nonce"] = (await response.json())["nonce"]
        review["note"] = "reviewed at rest"
        response = await self.client.post("/api/release", json=review, headers=self.origin)
        self.assertEqual(response.status, 400)
        review["confirmed"] = True
        response = await self.client.post("/api/release", json=review, headers={"Origin": "https://elsewhere.test"})
        self.assertEqual(response.status, 403)
        response = await self.client.post(
            "/api/release", json={**review, "robot_id": "piper", "request_id": "first-piper"}, headers=self.origin,
        )
        self.assertEqual(response.status, 403)
        await operator_stop(self.client, self.origin, "go2", "new-stop")
        await self.gateway.state.wait_stop(self.gateway.state.get_stop("new-stop"))
        response = await self.client.post("/api/release", json=review, headers=self.origin)
        self.assertEqual(response.status, 409)
        self.assertEqual(self.gateway.state.get_interlock("go2")["request_id"], "new-stop")

    async def test_heartbeat_expires_and_perception_closes(self):
        control = await self.connect("control")
        await self.connect("perception")
        self.assertTrue(self.gateway.links()["perception"])
        result = await control.receive(timeout=5)
        self.assertIn(result.type, (WSMsgType.CLOSE, WSMsgType.CLOSED))
        async with self.client.ws_connect("/ws/dashboard", headers=self.origin) as ws:
            snapshot = await wait_dashboard(ws, lambda s: not s["links"]["control"] and not s["links"]["perception"])
            self.assertTrue(any(item["kind"] == "link.control.offline" for item in snapshot["events"]))

    async def test_accepted_stop_survives_disconnect(self):
        control = await self.connect("control")
        nonce = await stop_challenge(control, "g1d", "reconnect")
        await control.send_json(message("stop.request", robot_id="g1d", request_id="reconnect", nonce=nonce, reason="test"))
        self.assertEqual((await receive(control, "stop.accepted"))["state"], "pending")
        await control.close()
        control = await self.connect("control")
        await control.send_json(message("stop.get", request_id="reconnect"))
        row = await receive(control, "stop.result")
        result = await self.gateway.state.wait_stop(row)
        self.assertEqual(result["state"], "simulated")
        await control.send_json(message("stop.get", request_id="reconnect"))
        self.assertEqual((await receive(control, "stop.result"))["state"], "simulated")

    async def test_unauthorized_and_wrong_target_are_rejected(self):
        with self.assertRaises(WSServerHandshakeError) as denied:
            await self.client.ws_connect("/ws/hoop/control")
        self.assertEqual(denied.exception.status, 401)
        denied = await self.client.post("/api/stop", json={"robot_id": "go2", "request_id": "denied"})
        self.assertEqual(denied.status, 403)
        denied = await self.client.post("/api/stop", headers=self.origin,
                                        json={"robot_id": "unregistered", "request_id": "denied"})
        self.assertEqual(denied.status, 400)
        self.assertIsNone(self.gateway.state.get_stop("denied"))

    async def test_dashboard_websocket_is_read_only(self):
        async with self.client.ws_connect("/ws/dashboard", headers=self.origin) as ws:
            self.assertTrue((await ws.receive_json())["demo"])
            await ws.send_json({"type": "stop.request", "robot_id": "go2"})
            self.assertEqual((await ws.receive(timeout=2)).data, 1008)
        self.assertFalse(self.gateway.state.pending)

    async def test_all_four_simulated_targets_accept_independent_stops(self):
        expected = ("go2", "g1d", "piper", "ranger-mini")
        for robot_id in expected:
            async with self.client.post(
                "/api/stop-challenge", headers=self.origin,
                json={"robot_id": robot_id, "request_id": robot_id, "takeover": True, "confirmed": True},
            ) as denied:
                self.assertEqual(denied.status, 403)
            response = await operator_stop(self.client, self.origin, robot_id, robot_id)
            self.assertEqual(response.status, 202)
        async with self.client.ws_connect("/ws/dashboard", headers=self.origin) as ws:
            snapshot = await wait_dashboard(ws, lambda s: all(
                (robot["stop"] or {}).get("state") == "simulated" for robot in s["robots"]
            ))
            self.assertEqual(tuple(robot["id"] for robot in snapshot["robots"]), expected)
            self.assertFalse(any(robot["motion_capabilities"]["takeover"] for robot in snapshot["robots"]))

    async def test_can_profile_cannot_be_selected_by_other_models(self):
        devices = (
            {"model": "go2", "stop_backend": "vendor-ros"},
            {"model": "g1d", "arm_stop_argv": ["/bin/false"]},
            {"model": "ranger-mini", "interface": "can0", "variant": "v3", "helper": "/bin/false"},
            {"model": "piper", "interface": "can0", "interlock_scope": None},
        )
        for device in devices:
            with self.subTest(model=device["model"]):
                gateway = Gateway({
                    "hoop": {"peer_id": "test-hoop", "robot_id": "target", "certificate_sha256": "a" * 64},
                    "robot": {"id": "target", "interlock_scope": "piper_joint_can",
                              "interlock_socket": "/run/unused.sock", **device},
                }, TOKEN, "password", ":memory:")
                try:
                    robot, = gateway.state.snapshot(False, gateway.links())["robots"]
                    self.assertEqual(robot["interlock"]["phase"], "unavailable")
                    self.assertFalse(robot["motion_capabilities"]["takeover"])
                    with self.assertRaisesRegex(ValueError, "不支持接管"):
                        gateway.state.request_stop("wrong-model", "target", "dashboard", "test", takeover=True)
                finally:
                    await gateway.state.shutdown()

    async def test_persist_and_retry_after_restart(self):
        class Delayed:
            async def stop(self):
                await asyncio.sleep(5)
                return StopOutcome("simulated", "simulation")

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.db"
            robots = {"go2": {"driver": Delayed()}}
            state = State(path, robots)
            state.request_stop("recover", "go2", "dashboard", "test")
            task = state.pending["go2"]
            task.cancel()
            await state.shutdown()
            restarted = State(path, robots)
            try:
                row = restarted.request_stop("recover", "go2", "dashboard", "test")
                self.assertEqual(row["state"], "unknown")
                self.assertEqual(restarted.pending, {})
                self.assertEqual(restarted.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 2)
            finally:
                await restarted.shutdown()

    async def test_interlock_persists_and_new_stop_supersedes_inflight_release(self):
        release_entered, release_continue = asyncio.Event(), asyncio.Event()
        active = None

        async def authority(request):
            nonlocal active
            payload = await request.json()
            if request.match_info["action"] == "lock":
                active = payload
                return web.json_response({**payload, "state": "locked"})
            if payload["request_id"] == "first":
                release_entered.set()
                await release_continue.wait()
            if active != payload:
                return web.Response(status=409)
            active = None
            return web.json_response({**payload, "state": "released"})

        async def move(_request):
            return web.Response(status=423 if active else 204)

        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            sock = str(Path(temp) / "control.sock")
            database = Path(temp) / "state.db"
            app = web.Application()
            app.router.add_post("/interlock/{action}", authority)
            app.router.add_post("/move", move)
            runner = web.AppRunner(app)
            await runner.setup()
            await web.UnixSite(runner, sock).start()
            robots = {"go2": {"driver": SimulatedRobot(), "interlock": MotionInterlock(sock)}}
            state = State(database, robots)
            try:
                first = state.request_stop("first", "go2", "dashboard", "obstruction")
                self.assertEqual((await state.wait_stop(first))["state"], "interlock_ack")
                await state.shutdown()
                state = State(database, robots)
                self.assertEqual(state.get_interlock("go2")["phase"], "locked")

                async with ClientSession(connector=UnixConnector(path=sock)) as commands:
                    for _ in range(3):
                        async with commands.post("http://localhost/move") as response:
                            self.assertEqual(response.status, 423)
                    release = asyncio.create_task(state.release("go2", "first", "Area clear"))
                    await asyncio.wait_for(release_entered.wait(), 1)
                    new = state.request_stop("new", "go2", "dashboard", "new obstruction")
                    self.assertEqual((await state.wait_stop(new))["state"], "interlock_ack")
                    release_continue.set()
                    with self.assertRaises(StopConflict):
                        await release
                    self.assertEqual(state.get_interlock("go2")["request_id"], "new")
                    async with commands.post("http://localhost/move") as response:
                        self.assertEqual(response.status, 423)
                    await state.release("go2", "new", "Confirmed clear")
                    self.assertIsNone(state.get_interlock("go2"))
                    async with commands.post("http://localhost/move") as response:
                        self.assertEqual(response.status, 204)
            finally:
                release_continue.set()
                await state.shutdown()
                await runner.cleanup()

    async def test_unavailable_authority_does_not_allow_release(self):
        class StopOnly:
            async def stop(self):
                return StopOutcome("adapter_ack", "stop accepted")

        with tempfile.TemporaryDirectory() as temp:
            socket_path = str(Path(temp) / "absent.sock")
            robots = {"go2": {"driver": StopOnly(), "interlock": MotionInterlock(socket_path)}}
            state = State(":memory:", robots)
            try:
                row = state.request_stop("fail-closed", "go2", "dashboard", "obstruction")
                self.assertEqual((await state.wait_stop(row))["state"], "adapter_ack")
                self.assertEqual(state.get_interlock("go2")["phase"], "unconfirmed")
                with self.assertRaises(StopConflict):
                    await state.release("go2", "fail-closed", "Area clear")
            finally:
                await state.shutdown()

    def test_go2_vendor_stop_requires_an_explicit_stop_move_ack(self):
        cases = [
            (True, True, "safe_stop success (action=stop_move)", "adapter_ack"),
            (True, True, "not connected; safe_stop is a no-op", "failed"),
            (True, True, "safe_stop success (action=damp)", "unknown"),
            (True, False, "", "unknown"),
            (False, False, "", "failed"),
        ]
        for available, replied, detail, expected in cases:
            with self.subTest(available=available, replied=replied, detail=detail):
                ros = Mock()
                trigger = Mock()
                modules = {"rclpy": ros, "std_srvs.srv": SimpleNamespace(Trigger=trigger)}
                node = ros.create_node.return_value
                client = node.create_client.return_value
                client.wait_for_service.return_value = available
                future = client.call_async.return_value
                future.done.return_value = replied
                future.result.return_value = SimpleNamespace(success=True, message=detail)
                with patch.dict("sys.modules", modules):
                    outcome = stop_go2({"stop_backend": "vendor-ros"})
                self.assertEqual(outcome.state, expected)
                node.create_client.assert_called_once_with(trigger, "/adapter_go2/safe_stop")
                self.assertEqual(client.call_async.call_count, int(available))
                ros.shutdown.assert_called_once()

    async def test_g1d_partial_dispatch_surfaces_failure(self):
        fixed = G1D({"arm_stop_argv": ["/usr/bin/true"]})
        mobile = G1D({"arm_stop_argv": ["/usr/bin/true"], "base_stop_argv": ["/usr/bin/false"]})
        self.assertEqual((await fixed.stop()).state, "dispatched")
        result = await mobile.stop()
        self.assertEqual(result.state, "failed")
        self.assertIn("底盘任务控制器异常", result.detail)
