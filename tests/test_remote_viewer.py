import asyncio
import base64
import os
from pathlib import Path
import secrets
import socket
import sys
from tempfile import TemporaryDirectory

from aiohttp import ClientSession, WSServerHandshakeError
from async_case import AsyncCase


class RemoteViewerTests(AsyncCase):
    async def test_loopback_viewer_under_https_tunnel(self):
        # The proxy terminates HTTPS and preserves the browser Host and Origin.
        with TemporaryDirectory() as folder:
            password = secrets.token_urlsafe(28)
            secret_file = Path(folder) / "viewer.password"
            secret_file.write_text(password)
            with socket.socket() as local, socket.socket() as viewer:
                local.bind(("127.0.0.1", 0))
                viewer.bind(("127.0.0.1", 0))
                port = local.getsockname()[1]
                viewer_port = viewer.getsockname()[1]
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "safetyhoop", "--port", str(port), "--viewer-port", str(viewer_port),
                env={**os.environ, "SAFETYHOOP_VIEWER_PASSWORD_FILE": str(secret_file)},
                stdout=asyncio.subprocess.DEVNULL)
            try:
                async with ClientSession() as http:
                    url = f"http://127.0.0.1:{viewer_port}"
                    def credentials(user):
                        encoded = base64.b64encode(f"{user}:{password}".encode()).decode()
                        return {"Host": "monitor.example.test", "Authorization": "Basic " + encoded}
                    headers = credentials("viewer")
                    for _ in range(100):
                        try:
                            async with http.get(url) as reply:
                                self.assertEqual(reply.status, 200)
                                self.assertIn("/viewer/login", await reply.text())
                                self.assertNotIn("WWW-Authenticate", reply.headers)
                            break
                        except OSError:
                            await asyncio.sleep(.05)
                    async with http.get(url + "/api/viewer/snapshot", headers=credentials("operator")) as reply:
                        self.assertEqual(reply.status, 401)
                    site = {"Host": "monitor.example.test", "Origin": "https://monitor.example.test"}
                    for supplied, status in (("incorrect", 401), (password, 303)):
                        async with http.post(url + "/viewer/login", headers=site,
                                             data=dict(username="viewer", password=supplied),
                                             allow_redirects=False) as reply:
                            self.assertEqual(reply.status, status)
                            self.assertNotIn("WWW-Authenticate", reply.headers)
                            if status == 303:
                                cookie = reply.cookies["__Host-embsafe-viewer"]
                                self.assertTrue(cookie["httponly"] and cookie["secure"])
                                self.assertEqual(int(cookie["max-age"]), 604800)
                    for value, status in ((cookie.value + "x", 401), (cookie.value, 200)):
                        async with http.get(url + "/api/viewer/snapshot",
                                            cookies={cookie.key: value}) as reply:
                            self.assertEqual(reply.status, status)
                            self.assertNotIn("WWW-Authenticate", reply.headers)
                    profile = dict(display_name="研究员", email="user@example.test", organization="实验室")
                    session_headers = {"Host": "monitor.example.test", "Cookie": cookie.key + "=" + cookie.value}
                    async with http.get(url + "/api/account/profile", headers=session_headers) as reply:
                        self.assertEqual((await reply.json())["username"], "viewer")
                    async with http.post(url + "/api/account/profile", headers=session_headers, json=profile) as reply:
                        self.assertEqual(reply.status, 403)
                    session_headers["Origin"] = "https://monitor.example.test"
                    async with http.post(url + "/api/account/profile", headers=session_headers, json=profile) as reply:
                        self.assertEqual((await reply.json())["display_name"], "研究员")
                    for path in ("/", "/styles.css", "/app.js", "/topology.js"):
                        async with http.get(url + path, headers=headers) as reply:
                            self.assertEqual(reply.status, 200)
                    async with http.get(url + "/api/viewer/snapshot") as reply:
                        self.assertEqual(reply.status, 401)
                    async with http.get(url + "/api/viewer/snapshot", headers=headers) as reply:
                        self.assertEqual(reply.headers["Cache-Control"], "no-store")
                        self.assertTrue((await reply.json())["view_only"])
                    async with http.get(url, headers=headers) as reply:
                        self.assertIn("<html data-view-only ", await reply.text())
                    with self.assertRaises(WSServerHandshakeError) as rejected:
                        await http.ws_connect(url + "/ws/dashboard", headers=headers, origin="https://elsewhere.test")
                    self.assertEqual(rejected.exception.status, 403)
                    async with http.ws_connect(url + "/ws/dashboard", headers=headers, origin="https://monitor.example.test") as ws:
                        for _ in range(35):
                            snap = await ws.receive_json(timeout=3)
                            if snap["frame"] and snap["links"]["control"]:
                                break
                        else:
                            self.fail("只读连接未收到心跳和相机帧")
                        self.assertTrue(snap["view_only"])
                        async with http.get(url + "/api/frame.jpg", headers=headers) as reply:
                            self.assertEqual(reply.status, 200)
                            self.assertTrue((await reply.read()).startswith(b"\xff\xd8"))
                    for path in ("stop-challenge","stop","release","recheck","scenario","reset","prepare-limit"):
                        async with http.post(url + "/api/"+path, headers={**headers, "Origin": "https://monitor.example.test"}, json={}) as reply:
                            self.assertEqual(reply.status, 404)
                    async with http.get(url + "/ws/hoop/control", headers=headers) as reply:
                        self.assertEqual(reply.status, 404)
                    local_url = f"http://127.0.0.1:{port}"
                    async with http.ws_connect(local_url + "/ws/dashboard", origin=local_url) as ws:
                        self.assertFalse((await ws.receive_json()).get("view_only", False))
            finally:
                proc.terminate()
                await asyncio.wait_for(proc.wait(),8)

    async def test_public_demo_keeps_hardware_history_separate(self):
        from aiohttp.test_utils import TestClient, TestServer
        import sqlite3
        from safetyhoop.server import Gateway, create_viewer_app

        with TemporaryDirectory() as folder:
            demo = Path(folder) / "demo.sqlite3"
            old = Path(folder) / "hardware.sqlite3"
            hw = sqlite3.connect(old)
            hw.execute("CREATE TABLE events(id,ts_ms,level,text,robot_id,request_id)")
            hw.execute("INSERT INTO events VALUES(9,123,'info','historical row','ranger-lab',NULL)")
            hw.commit()
            hw.close()
            gateway = Gateway(None, "token", None, str(demo))
            headers = {"Authorization": "Basic " + base64.b64encode(b"viewer:test").decode()}
            app = create_viewer_app(gateway, "test", public_demo=True, history={"ranger-mini": old})
            try:
                async with TestClient(TestServer(app)) as client:
                    for public_path in ("/", "/viewer/register", "/auth.css", "/auth.js", "/embsafe-logo.png"):
                        self.assertEqual((await client.get(public_path)).status, 200)
                    fields = dict(username="new_user", display_name="测试账号",
                                  password="new user password", confirm_password="new user password")
                    self.assertEqual((await client.post("/viewer/register", data=fields)).status, 403)
                    origin = "https://" + client.make_url("/").raw_authority
                    registered = await client.post("/viewer/register", data=fields,
                                                   headers={"Origin": origin}, allow_redirects=False)
                    self.assertEqual(registered.status, 303)
                    cookie = registered.cookies["__Host-embsafe-viewer"]
                    own = {"Cookie": cookie.key + "=" + cookie.value, "Origin": origin}
                    profile = await client.get("/api/account/profile", headers=own)
                    self.assertEqual((await profile.json())["username"], "new_user")
                    duplicate = await client.post("/viewer/register", data=fields,
                                                  headers={"Origin": origin}, allow_redirects=False)
                    self.assertEqual(duplicate.status, 400)
                    result = await client.get("/api/viewer/snapshot", headers=headers)
                    snap = await result.json()
                    self.assertEqual(len(snap["robots"]), 4)
                    self.assertTrue(snap["demo"] and snap["public_demo"])
                    self.assertEqual(snap["history"]["ranger-mini"][0]["text"], "historical row")
                    path = "/api/stop-challenge"
                    data = dict(robot_id="go2", request_id="demo-stop-01")
                    self.assertEqual((await client.post(path, headers=headers, json=data)).status, 403)
                    headers["Origin"] = "https://" + client.make_url("/").raw_authority
                    self.assertEqual((await client.post(path, headers=headers, json=data)).status, 200)
                    self.assertEqual((await client.get("/ws/hoop/control", headers=headers)).status, 404)
            finally:
                await gateway.state.shutdown()
