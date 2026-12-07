import asyncio
import base64
import importlib.util
import json
import ssl
import tempfile
import unittest

from async_case import AsyncCase
from io import BytesIO
from pathlib import Path

from aiohttp import ClientSession, TCPConnector
from aiohttp.test_utils import TestServer

from examples.perception_to_stop import decode_frame
from safetyhoop.__main__ import load_config
from safetyhoop.peer import connect_hoop
from safetyhoop.security import server_tls
from safetyhoop.server import GATEWAY, create_app, create_hoop_app
from test_gateway import wait_dashboard
from test_security import PASSWORD, PEER, PKI


def config_for(cameras):
    return {
        "hoop": {"peer_id": PEER, "robot_id": "g1d", "certificate_sha256": "a" * 64, "allow_stop": False},
        "robot": {"id": "g1d", "model": "g1d", "layout": "fixed", "arm_stop_argv": ["/unused/test-stop"]},
        "cameras": cameras,
    }


class CameraConfigTests(unittest.TestCase):
    def test_legacy_and_invalid_camera_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            legacy = {"id": "fixture", "kind": "ros2-jpeg", "topic": "/fixture/jpeg"}
            config = config_for([legacy])
            config["camera"] = config.pop("cameras")[0]
            path.write_text(json.dumps(config))
            self.assertEqual(load_config(path)["camera"]["robot_id"], "g1d")
            for bad in (config_for([legacy, legacy]), {**config_for([legacy]), "camera_primary": "missing"},
                        {**config_for([legacy]), "camera": legacy},
                        config_for([{"id": "head", "kind": "teleimager", "view": "left",
                                     "source": "tcp://camera.example:55555"}])):
                with self.subTest(config=bad), self.assertRaises(ValueError):
                    path.write_text(json.dumps(bad))
                    load_config(path)


@unittest.skipUnless(all(importlib.util.find_spec(pkg) for pkg in ("zmq", "PIL")), "needs pyzmq and Pillow")
class MultiCameraTests(AsyncCase):
    async def test_teleimager_four_views_and_primary_algorithm_input(self):
        import zmq
        from PIL import Image

        def jpeg(eye, right=None):
            image = Image.new("RGB", (64 if right is None else 128, 48), eye)
            if right:
                image.paste(right, (64, 0, 128, 48))
            data = BytesIO()
            image.save(data, "JPEG")
            return data.getvalue()

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        pki = PKI(temporary.name)
        context = zmq.Context()
        self.addCleanup(context.term)
        endpoints = []
        for _ in range(3):
            publisher = context.socket(zmq.PUB)
            self.addCleanup(publisher.close, linger=0)
            port = publisher.bind_to_random_port("tcp://127.0.0.1")
            endpoints.append((publisher, f"tcp://127.0.0.1:{port}"))
        config = config_for([
            {"id": "left-head", "label": "头部左目", "source": endpoints[0][1], "kind": "teleimager",
             "view": "left", "stereo_shape": [48, 128]},
            {"id": "right-head", "label": "头部右目", "source": endpoints[0][1], "kind": "teleimager",
             "view": "right", "stereo_shape": [48, 128]},
            {"id": "left-wrist", "label": "左腕相机", "source": endpoints[1][1], "kind": "teleimager"},
            {"id": "right-wrist", "label": "右腕相机", "source": endpoints[2][1], "kind": "teleimager"},
        ])
        config["camera_primary"] = "right-head"
        config["hoop"]["certificate_sha256"] = pki.fingerprint
        path = Path(temporary.name) / "gateway.json"
        path.write_text(json.dumps(config))
        app = create_app(load_config(path), password=PASSWORD)
        console = TestServer(app, scheme="https")
        self.addAsyncCleanup(console.close)
        await console.start_server(ssl=server_tls(pki.server_cert, pki.server_key))
        hoop = TestServer(create_hoop_app(app[GATEWAY]), scheme="https")
        self.addAsyncCleanup(hoop.close)
        await hoop.start_server(ssl=server_tls(pki.server_cert, pki.server_key, pki.root))
        origin = str(console.make_url("/")).rstrip("/")
        auth = "Basic " + base64.b64encode(f"operator:{PASSWORD}".encode()).decode()
        session = await self.enterAsyncContext(ClientSession(
            headers={"Origin": origin, "Authorization": auth},
            connector=TCPConnector(ssl=ssl.create_default_context(cafile=pki.root)),
        ))
        dashboard = await self.enterAsyncContext(session.ws_connect(origin + "/ws/dashboard"))
        stereo, right_wrist_online = False, False

        async def publish():
            mono = jpeg("red")
            binocular = jpeg("red", "green")
            left, right = jpeg("blue"), jpeg("yellow")
            while True:
                endpoints[0][0].send(binocular if stereo else mono)
                endpoints[1][0].send(left)
                if right_wrist_online:
                    endpoints[2][0].send(right)
                await asyncio.sleep(.025)

        publisher = asyncio.create_task(publish())
        try:
            initial = await wait_dashboard(dashboard, lambda state: state["cameras"][2]["frame"] is not None)
            self.assertEqual([bool(camera["frame"]) for camera in initial["cameras"]], [False, False, True, False])
            self.assertIsNone(initial["frame"])
            async with session.get(origin + "/api/frame.jpg?camera=right-wrist") as response:
                self.assertEqual(response.status, 503)
            async with session.get(origin + "/api/frame.jpg?camera=invalid") as response:
                self.assertEqual(response.status, 404)

            stereo = right_wrist_online = True
            snapshot = await wait_dashboard(dashboard, lambda state: all(camera["frame"] for camera in state["cameras"]))
            self.assertEqual(snapshot["frame"], snapshot["cameras"][1]["frame"])
            self.assertEqual(len({camera["frame"]["frame_id"] for camera in snapshot["cameras"]}), 4)
            colors = []
            for camera in snapshot["cameras"]:
                async with session.get(origin + "/api/frame.jpg", params={"camera": camera["id"]}) as response:
                    response.raise_for_status()
                    with Image.open(BytesIO(await response.read())) as image:
                        self.assertEqual(image.size, (64, 48))
                        colors.append(image.getpixel((20, 20)))
            expected = [(255, 0, 0), (0, 128, 0), (0, 0, 255), (255, 255, 0)]
            for actual, target in zip(colors, expected):
                self.assertTrue(all(abs(a - b) <= 3 for a, b in zip(actual, target)))

            async with connect_hoop(str(hoop.make_url("/").with_scheme("wss")), PEER,
                                    pki.root, pki.cert, pki.key) as peer:
                metadata, _ = decode_frame(await peer.perception.receive_bytes(timeout=3))
                self.assertEqual(metadata["sensor_id"], "right-head")
                await peer.report_decision("g1d", metadata["frame_id"], "clear", "Fixture", "test")
                decision = await wait_dashboard(dashboard, lambda state: state["robots"][0]["decision"])
                self.assertEqual(decision["robots"][0]["decision"]["frame_id"], metadata["frame_id"])
        finally:
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)
