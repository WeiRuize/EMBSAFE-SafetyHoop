import asyncio
from aiohttp.helpers import ceil_timeout
import base64
import hashlib
import ssl
import subprocess
import tempfile
import unittest

from async_case import AsyncCase
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from aiohttp import ClientError, ClientSession, TCPConnector, WSServerHandshakeError, WSMsgType
from aiohttp.test_utils import TestServer

from examples.go2_readonly_probe import inspect_go2
from safetyhoop.adapters import StopOutcome
from safetyhoop.peer import connect_hoop
from safetyhoop.protocol import Frame, message, now_ms
from safetyhoop.security import HoopIdentity, STOP_NONCE_SECONDS, client_tls, server_tls
from safetyhoop.server import GATEWAY, create_app, create_hoop_app
from test_gateway import receive, stop_challenge

PEER = "hoop-test"
ROBOT = "go2-test"
PASSWORD = "operator-test-password"


class PKI:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.ca("root")
        self.ca("foreign-root")
        self.server_cert, self.server_key = self.issue("server", "root", 1, "serverAuth", "IP:127.0.0.1")
        self.cert, self.key = self.issue("hoop", "root", 2, "clientAuth")
        self.other_cert, self.other_key = self.issue("other-hoop", "root", 3, "clientAuth")
        self.foreign_cert, self.foreign_key = self.issue("foreign-hoop", "foreign-root", 1, "clientAuth")
        self.root = directory + "/root.crt"
        self.fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(self.cert).read_text())).hexdigest()

    def openssl(self, *argv):
        subprocess.run(["openssl", *argv], cwd=self.directory, check=True, capture_output=True, timeout=10)

    def ca(self, name):
        self.openssl(
            "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", name + ".key", "-out", name + ".crt", "-days", "1", "-subj", "/CN=" + name,
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-addext", "subjectKeyIdentifier=hash",
        )

    def issue(self, name, ca, serial, purpose, san=None):
        self.openssl(
            "req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", name + ".key", "-out", name + ".csr", "-subj", "/CN=" + name,
        )
        ext = (
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
            "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always,issuer\nextendedKeyUsage=" + purpose
        )
        if san:
            ext += "\nsubjectAltName=" + san
        (self.directory / (name + ".ext")).write_text(ext + "\n")
        self.openssl(
            "x509", "-req", "-in", name + ".csr", "-CA", ca + ".crt", "-CAkey", ca + ".key",
            "-set_serial", str(serial), "-days", "1", "-sha256", "-extfile", name + ".ext", "-out", name + ".crt",
        )
        return str(self.directory / (name + ".crt")), str(self.directory / (name + ".key"))


class CountingDriver:
    def __init__(self):
        self.calls = 0

    async def stop(self):
        self.calls += 1
        return StopOutcome("sdk_ack", "test driver only")


class MtlsTests(AsyncCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.pki = PKI(temporary.name)

    def config(self, allow_stop=True):
        return {"hoop": {"peer_id": PEER, "robot_id": ROBOT, "certificate_sha256": self.pki.fingerprint,
                         "allow_stop": allow_stop},
                "robot": {"id": ROBOT, "model": "go2", "interface": "eth0"}}

    async def start(self, allow_stop=True):
        console = create_app(config=self.config(allow_stop), password=PASSWORD)
        self.gateway = console[GATEWAY]
        self.driver = CountingDriver()
        self.gateway.state.robots[ROBOT]["driver"] = self.driver
        self.console = TestServer(console, scheme="https")
        self.addAsyncCleanup(self.console.close)
        await self.console.start_server(ssl=server_tls(self.pki.server_cert, self.pki.server_key))
        self.hoop = TestServer(create_hoop_app(self.gateway), scheme="https")
        self.addAsyncCleanup(self.hoop.close)
        await self.hoop.start_server(ssl=server_tls(self.pki.server_cert, self.pki.server_key, self.pki.root))

    def client(self, context=None):
        if context is None:
            context = client_tls(self.pki.root, self.pki.cert, self.pki.key)
        return ClientSession(connector=TCPConnector(ssl=context))

    async def connect(self, session, channel="control"):
        ws = await self.enterAsyncContext(session.ws_connect(self.hoop.make_url("/ws/hoop/" + channel)))
        await ws.send_json(message("hello", peer_id=PEER))
        return ws, await receive(ws, "hello.ok")

    async def test_reference_rk3588_client_over_mtls_and_idempotency(self):
        await self.start()
        url = str(self.hoop.make_url("/").with_scheme("wss"))
        args = (url, PEER, self.pki.root, self.pki.cert, self.pki.key)
        async with connect_hoop(*args) as peer:
            self.assertEqual((peer.robot_ids, peer.stop_allowed), ((ROBOT,), True))
            self.assertTrue(self.gateway.links()["perception"])
            accepted = await peer.request_stop(ROBOT, "board-stop", "test")
            self.assertEqual(accepted["type"], "stop.accepted")
            row = await self.gateway.state.wait_stop(self.gateway.state.get_stop("board-stop"))
            self.assertEqual(row["state"], "sdk_ack")
        async with connect_hoop(*args) as peer:
            self.assertEqual((await peer.stop_status("board-stop"))["state"], "sdk_ack")
            self.assertEqual((await peer.request_stop(ROBOT, "board-stop", "test"))["state"], "sdk_ack")
        self.assertEqual(self.driver.calls, 1)

    async def test_mtls_rejects_missing_untrusted_and_unbound_certificates(self):
        loop = asyncio.get_running_loop()
        self.addCleanup(loop.set_debug, loop.get_debug())
        loop.set_debug(False)
        await self.start()
        url = self.hoop.make_url("/ws/hoop/control")
        for context in (ssl.create_default_context(cafile=self.pki.root),
                        client_tls(self.pki.root, self.pki.foreign_cert, self.pki.foreign_key)):
            async with self.client(context) as session:
                with self.assertRaises(ClientError) as denied:
                    await session.ws_connect(url, headers={"Authorization": "Bearer no-fallback"})
                self.assertNotIsInstance(denied.exception, WSServerHandshakeError)
        async with self.client(client_tls(self.pki.root, self.pki.other_cert, self.pki.other_key)) as session:
            for channel in ("control", "perception"):
                with self.assertRaises(WSServerHandshakeError) as denied:
                    await session.ws_connect(self.hoop.make_url("/ws/hoop/" + channel))
                self.assertEqual(denied.exception.status, 403)
        async with self.client(client_tls(self.pki.directory / "foreign-root.crt", self.pki.cert, self.pki.key)) as session:
            with self.assertRaises(ClientError):
                await session.ws_connect(url)
        async with self.client() as session:
            with self.assertRaises(ClientError):
                await session.ws_connect(url, server_hostname="wrong-host.example")
        self.assertEqual(self.driver.calls, 0)

    async def test_bound_peer_id_and_target_are_authorized_on_each_link(self):
        await self.start()
        session = await self.enterAsyncContext(self.client())
        async def wrong_hello(channel):
            async with session.ws_connect(self.hoop.make_url("/ws/hoop/" + channel)) as ws:
                await ws.send_json(message("hello", peer_id="different-hoop"))
                self.assertEqual((await ws.receive(timeout=2)).data, 1008)
        await wrong_hello("control")
        control, _ = await self.connect(session)
        await wrong_hello("perception")
        await self.connect(session, "perception")
        await control.send_json(message("stop.challenge", robot_id="different-robot", request_id="cross-target"))
        self.assertEqual((await receive(control, "error"))["code"], "forbidden")
        grant = await stop_challenge(control, ROBOT, "cross-target")
        await control.send_json(message("stop.request", robot_id="different-robot", request_id="cross-target",
                                        nonce=grant, reason="test"))
        self.assertEqual((await receive(control, "error"))["code"], "forbidden")
        self.assertEqual(self.driver.calls, 0)

    async def test_monitor_only_certificate_cannot_request_stop(self):
        await self.start(allow_stop=False)
        session = await self.enterAsyncContext(self.client())
        ws, hello = await self.connect(session)
        self.assertFalse(hello["stop_allowed"])
        await self.connect(session, "perception")
        for kind in ("stop.challenge", "stop.request"):
            await ws.send_json(message(kind, robot_id=ROBOT, request_id="readonly", nonce="fake", reason="test"))
            self.assertEqual((await receive(ws, "error"))["code"], "forbidden")
        self.assertIsNone(self.gateway.state.get_stop("readonly"))
        self.assertEqual(self.driver.calls, 0)

    async def test_go2_readonly_probe_reports_three_frames_without_stop(self):
        await self.start(allow_stop=False)
        url = str(self.hoop.make_url("/").with_scheme("wss"))
        jpeg = (Path(__file__).resolve().parents[1] / "safetyhoop" / "demo-camera.jpg").read_bytes()
        async with connect_hoop(url, PEER, self.pki.root, self.pki.cert, self.pki.key) as peer:
            async with ceil_timeout(5):
                with redirect_stdout(StringIO()):
                    probe = asyncio.create_task(inspect_go2(peer, ROBOT))
                    self.addCleanup(probe.cancel)
                    for seq in (1, 2, 3):
                        frame_id = f"go2-fixture:{seq}"
                        metadata = message("perception.frame", frame_id=frame_id, seq=seq, robot_id=ROBOT,
                                           simulated=False, encoding="jpeg", bytes=len(jpeg), gateway_rx_ms=now_ms())
                        self.gateway.state.publish_frame(Frame(metadata, jpeg, monotonic()))
                        while self.gateway.state.decision.get(ROBOT, {}).get("frame_id") != frame_id:
                            await asyncio.sleep(0.01)
                    await probe
            self.assertEqual(probe.result(), "go2-fixture:3")
            self.assertEqual(self.gateway.state.decision[ROBOT]["level"], "unknown")
            self.assertEqual(self.driver.calls, 0)

    async def test_hardware_dashboard_can_use_an_isolated_simulated_stop(self):
        config = self.config(allow_stop=False)
        config["robot"]["simulate_stop"] = True
        with patch.dict("safetyhoop.server.DRIVERS", {"go2": lambda _config: self.fail("已打开真实驱动")}):
            app = create_app(config, password=PASSWORD)
        console = TestServer(app, scheme="https")
        self.addAsyncCleanup(console.close)
        await console.start_server(ssl=server_tls(self.pki.server_cert, self.pki.server_key))
        origin = str(console.make_url("")).rstrip("/")
        auth = "Basic " + base64.b64encode(f"operator:{PASSWORD}".encode()).decode()
        headers = {"Origin": origin, "Authorization": auth}
        payload = {"robot_id": ROBOT, "request_id": "dashboard-simulated-stop"}
        async with self.client(ssl.create_default_context(cafile=self.pki.root)) as session:
            async with session.ws_connect(console.make_url("/ws/dashboard"), headers=headers) as ws:
                status = await ws.receive_json(timeout=2)
                self.assertFalse(status["demo"])
                self.assertTrue(status["robots"][0]["stop_simulated"])
            async with session.post(console.make_url("/api/stop-challenge"), json=payload, headers=headers) as response:
                self.assertEqual(response.status, 200)
                payload["nonce"] = (await response.json())["nonce"]
            async with session.post(console.make_url("/api/stop"), json=payload, headers=headers) as response:
                self.assertEqual(response.status, 202)
                accepted = await response.json()
        self.assertEqual((await app[GATEWAY].state.wait_stop(accepted))["state"], "simulated")

    async def test_nonce_expiry_payload_binding_and_reconnect(self):
        await self.start()
        session = await self.enterAsyncContext(self.client())
        control, _ = await self.connect(session)
        old = await stop_challenge(control, ROBOT, "prior-socket")
        await control.close()
        control, _ = await self.connect(session)

        async def rejected(request_id, nonce):
            await control.send_json(message("stop.request", robot_id=ROBOT, request_id=request_id,
                                            nonce=nonce, reason="test"))
            self.assertEqual((await receive(control, "error"))["code"], "forbidden")
            self.assertIsNone(self.gateway.state.get_stop(request_id))

        await rejected("prior-socket", old)
        fresh = await stop_challenge(control, ROBOT, "expires")
        await rejected("different-request", fresh)
        with patch("safetyhoop.security.monotonic", return_value=monotonic() + STOP_NONCE_SECONDS + 1):
            await rejected("expires", fresh)
        self.assertEqual(self.driver.calls, 0)

    async def test_console_auth_origin_separate_port_and_replay(self):
        await self.start()
        context = ssl.create_default_context(cafile=self.pki.root)
        async with self.client(context) as session:
            scheme_origin = str(self.console.make_url("")).rstrip("/")
            endpoint = self.console.make_url("/api/stop")
            challenge = self.console.make_url("/api/stop-challenge")
            auth = "Basic " + base64.b64encode(f"operator:{PASSWORD}".encode()).decode()
            headers = {"Authorization": auth, "Origin": scheme_origin}
            payload = {"robot_id": ROBOT, "request_id": "web-stop"}
            async with session.post(challenge, json=payload, headers={"Origin": scheme_origin}) as response:
                self.assertEqual(response.status, 401)
            async with session.post(challenge, json=payload, headers={**headers, "Origin": "https://other"}) as response:
                self.assertEqual(response.status, 403)
            with self.assertRaises(WSServerHandshakeError) as denied:
                await session.ws_connect(self.console.make_url("/ws/hoop/control"), headers=headers)
            self.assertEqual(denied.exception.status, 401)
            for kind in ("scenario", "reset"):
                async with session.post(self.console.make_url("/api/" + kind), json=payload, headers=headers) as response:
                    self.assertEqual(response.status, 404)
            async with session.post(challenge, json=payload, headers=headers) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                payload["nonce"] = (await response.json())["nonce"]
            async with session.post(endpoint, json=payload, headers=headers) as response:
                self.assertEqual(response.status, 202)
            async with session.post(endpoint, json=payload, headers=headers) as response:
                self.assertEqual(response.status, 403)
            self.assertEqual(self.driver.calls, 1)

    def test_bad_binding_fails_configuration(self):
        config = self.config()
        config["hoop"]["robot_id"] = "wrong"
        with self.assertRaises(ValueError):
            HoopIdentity.from_config(config)
