import asyncio
import base64
import json
import os
from pathlib import Path
import socket
import ssl
import sys
from tempfile import TemporaryDirectory

from aiohttp import ClientSession, TCPConnector

from async_case import AsyncCase
from safetyhoop.peer import connect_hoop
from test_security import PASSWORD, PEER, PKI, ROBOT


class BoardLinkTests(AsyncCase):
    async def test_board_peer_is_visible_on_both_authenticated_consoles(self):
        with TemporaryDirectory() as tmp:
            pki = PKI(tmp)
            ports = []
            sockets = []
            for _ in range(4):
                sock = socket.socket()
                sock.bind(("127.0.0.1", 0))
                sockets.append(sock)
                ports.append(sock.getsockname()[1])
            for sock in sockets:
                sock.close()
            local, local_peer, board, board_peer = ports
            cfg = {"hoop": {"peer_id": PEER, "robot_id": ROBOT, "certificate_sha256": pki.fingerprint,
                            "allow_stop": False},
                   "robot": {"id": ROBOT, "model": "go2", "interface": "eth0", "simulate_stop": True},
                   "board_link": {"host": "127.0.0.1", "dashboard_port": board, "peer_port": board_peer,
                                  "cert": pki.server_cert, "key": pki.server_key,"client_ca": pki.root}}
            path = Path(tmp)/"robot.json"
            path.write_text(json.dumps(cfg))
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "safetyhoop", "--config", str(path), "--database", tmp+"/gateway.db",
                "--cert", pki.server_cert, "--key", pki.server_key, "--client-ca", pki.root,
                "--port", str(local), "--hoop-port", str(local_peer), env={**os.environ,
                "SAFETYHOOP_OPERATOR_PASSWORD": PASSWORD}, stdout=asyncio.subprocess.DEVNULL)
            tls = ssl.create_default_context(cafile=pki.root)
            try:
                async with ClientSession(connector=TCPConnector(ssl=tls)) as http:
                    for _ in range(100):
                        try:
                            async with http.get(f"https://127.0.0.1:{board}/") as reply:
                                self.assertEqual(reply.status, 401)
                            break
                        except OSError:
                            await asyncio.sleep(.05)
                    async with connect_hoop(f"wss://127.0.0.1:{board_peer}", PEER, pki.root, pki.cert, pki.key) as peer:
                        self.assertFalse(peer.stop_allowed)
                        self.assertEqual(peer.robot_ids, (ROBOT,))
                        auth = "Basic "+base64.b64encode(("operator:"+PASSWORD).encode()).decode()
                        for port in (local, board):
                            url = f"https://127.0.0.1:{port}"
                            async with http.ws_connect(url+"/ws/dashboard", origin=url,
                                                       headers={"Authorization":auth}) as ws:
                                s = await ws.receive_json(timeout=3)
                                self.assertTrue(s["links"]["perception"] and s["links"]["control"])
                                self.assertEqual(s["robots"][0]["id"], ROBOT)
            finally:
                if proc.returncode is None:
                    proc.terminate()
                await asyncio.wait_for(proc.wait(), 6)
