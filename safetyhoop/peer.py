"""RK3588 protocol client. The command-line entry point checks both mTLS links."""

import argparse
import asyncio
from contextlib import asynccontextmanager

from aiohttp import ClientError, ClientSession, TCPConnector, WSMsgType
from yarl import URL

from .protocol import ident, message, read_message
from .security import client_tls


class HoopConnection:
    def __init__(self, control, perception, hello):
        self.control = control
        self.perception = perception
        self.robot_ids = tuple(hello["robot_ids"])
        self.stop_allowed = hello["stop_allowed"]
        self.heartbeat_seconds = hello["heartbeat_seconds"]
        self.waiters = {}

    async def _receive(self):
        try:
            async for packet in self.control:
                if packet.type != WSMsgType.TEXT:
                    break
                response = read_message(packet.data)
                waiting = self.waiters.get(response.get("request_id"))
                if waiting is None:
                    continue
                expected, future = waiting
                if not future.done() and response["type"] in (expected, "error"):
                    future.set_result(response)
        finally:
            for _, future in self.waiters.values():
                if not future.done():
                    future.set_exception(ConnectionError("安全箍控制连接已断开"))

    async def _heartbeat(self):
        while not self.control.closed:
            await self.control.send_json(message("heartbeat"))
            await asyncio.sleep(self.heartbeat_seconds)

    async def _exchange(self, kind, expected, request_id, **fields):
        if request_id in self.waiters:
            raise ValueError("该请求 ID 已有操作在等待回复")
        future = asyncio.get_running_loop().create_future()
        self.waiters[request_id] = (expected, future)
        try:
            await self.control.send_json(message(kind, request_id=request_id, **fields))
            response = await asyncio.wait_for(future, 5)
        finally:
            self.waiters.pop(request_id)
            if not future.done():
                future.cancel()
            elif not future.cancelled():
                future.exception()
        if response["type"] == "error":
            raise ValueError(response["error"])
        return response

    async def request_stop(self, robot_id, request_id, reason, frame_id=None):
        ident({"request_id": request_id}, "request_id")
        if not self.stop_allowed or robot_id not in self.robot_ids:
            raise ValueError("当前安全箍无权请求该设备停机")
        grant = await self._exchange("stop.challenge", "stop.challenge.ok", request_id, robot_id=robot_id)
        fields = dict(robot_id=robot_id, nonce=grant["nonce"], reason=reason)
        if frame_id is not None:
            fields["frame_id"] = frame_id
        return await self._exchange("stop.request", "stop.accepted", request_id, **fields)

    async def stop_status(self, request_id):
        ident({"request_id": request_id}, "request_id")
        return await self._exchange("stop.get", "stop.result", request_id)

    async def report_decision(self, robot_id, frame_id, level, reason, engine):
        await self.control.send_json(message("algorithm.result", robot_id=robot_id, frame_id=frame_id,
                                             level=level, reason=reason, engine=engine))


async def hello(ws, peer_id):
    await ws.send_json(message("hello", peer_id=peer_id))
    reply = read_message(await ws.receive_str(timeout=5))
    if reply["type"] != "hello.ok":
        raise ValueError("未获得网关握手确认")
    return reply


@asynccontextmanager
async def _open_channels(session, url, peer_id):
    ident({"peer_id": peer_id}, "peer_id")
    async with session.ws_connect(url.with_path("/ws/hoop/control")) as control:
        control_reply = await hello(control, peer_id)
        async with session.ws_connect(url.with_path("/ws/hoop/perception"), max_msg_size=2**21) as perception:
            await hello(perception, peer_id)
            connection = HoopConnection(control, perception, control_reply)
            tasks = [asyncio.create_task(connection._receive()), asyncio.create_task(connection._heartbeat())]
            try:
                yield connection
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)


@asynccontextmanager
async def connect_hoop(gateway, peer_id, ca, cert, key):
    url = URL(gateway)
    if url.scheme != "wss" or not url.host or url.user is not None or url.path != "/" or url.query or url.fragment:
        raise ValueError("需要 wss://主机名:端口，且地址不含路径或凭据")
    context = client_tls(ca, cert, key)
    async with ClientSession(connector=TCPConnector(ssl=context)) as session:
        async with _open_channels(session, url, peer_id) as connection:
            yield connection


@asynccontextmanager
async def connect_simulated_hoop(port, peer_id, token):
    """Connect to a local demo instance with its built-in fixture peer disabled."""
    url = URL.build(scheme="ws", host="127.0.0.1", port=port)
    async with ClientSession(headers={"Authorization": f"Bearer {token}"}) as session:
        async with _open_channels(session, url, peer_id) as connection:
            yield connection


def main():
    parser = argparse.ArgumentParser(description="检查 RK3588 与网关的两条 mTLS 链路")
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--peer-id", required=True)
    parser.add_argument("--ca", required=True)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    args = parser.parse_args()

    async def check():
        async with connect_hoop(args.gateway, args.peer_id, args.ca, args.cert, args.key) as peer:
            print(f"mTLS 双链路握手通过，绑定目标 {'、'.join(peer.robot_ids)}，停机授权{'开启' if peer.stop_allowed else '关闭'}")

    try:
        asyncio.run(check())
    except (ClientError, OSError, ValueError, TypeError, asyncio.TimeoutError) as exc:
        parser.exit(1, f"mTLS 连接检查失败 · {exc}\n")


if __name__ == "__main__":
    main()
