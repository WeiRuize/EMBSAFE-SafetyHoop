"""Synthetic Safety Hoop peer. It exercises the wire protocol over actual sockets."""

import asyncio
import json
import struct
from uuid import uuid4

from aiohttp import ClientSession, WSMsgType

from .protocol import HEARTBEAT_SECONDS, message, read_message


async def run_demo(base, token):
    headers = {"Authorization": f"Bearer {token}"}
    hello = message("hello", peer_id="hoop-demo")
    async with ClientSession(headers=headers) as session:
        async with session.ws_connect(f"{base}/ws/hoop/control") as control:
            await control.send_json(hello)
            robots = read_message(await control.receive_str(timeout=3))["robot_ids"]
            async with session.ws_connect(f"{base}/ws/hoop/perception", max_msg_size=2**21) as perception:
                await perception.send_json(hello)
                read_message(await perception.receive_str(timeout=3))
                latest = None
                blocked = set()
                pending_stops = {}

                async def camera():
                    nonlocal latest
                    async for packet in perception:
                        if packet.type == WSMsgType.BINARY:
                            size = struct.unpack_from("!I", packet.data)[0]
                            latest = json.loads(packet.data[4:4 + size])

                async def announce(robot_id, level, reason):
                    await control.send_json(message(
                        "algorithm.result", robot_id=robot_id, frame_id=latest["frame_id"],
                        level=level, reason=reason, engine="demo-fixture",
                    ))

                async def heartbeat():
                    while not control.closed:
                        await control.send_json(message("heartbeat"))
                        if latest and latest["seq"] > 2:
                            for robot_id in robots:
                                if robot_id in blocked:
                                    await announce(robot_id, "stop", "模拟人员侵入作业区")
                                else:
                                    await announce(robot_id, "clear", "模拟样例未触发停机")
                        await asyncio.sleep(HEARTBEAT_SECONDS)

                camera_task = asyncio.create_task(camera())
                heartbeat_task = asyncio.create_task(heartbeat())
                try:
                    async for packet in control:
                        if packet.type != WSMsgType.TEXT:
                            continue
                        data = packet.json()
                        if data["type"] == "demo.reset":
                            robot_id = data["robot_id"]
                            blocked.discard(robot_id)
                            pending_stops = {key: stop for key, stop in pending_stops.items()
                                             if stop["robot_id"] != robot_id}
                        if data["type"] == "demo.scenario" and latest:
                            robot_id = data["robot_id"]
                            blocked.add(robot_id)
                            await announce(robot_id, "stop", "模拟人员侵入作业区")
                            request_id = uuid4().hex
                            pending_stops[request_id] = dict(request_id=request_id, robot_id=robot_id,
                                                             reason="模拟人员侵入作业区", frame_id=latest["frame_id"])
                            await control.send_json(message("stop.challenge", request_id=request_id, robot_id=robot_id))
                        if data["type"] == "stop.challenge.ok":
                            stop = pending_stops.pop(data["request_id"], None)
                            if stop is not None:
                                await control.send_json(message("stop.request", nonce=data["nonce"], **stop))
                        if data["type"] == "error":
                            pending_stops.pop(data["request_id"], None)
                finally:
                    for task in (camera_task, heartbeat_task):
                        task.cancel()
                    await asyncio.gather(camera_task, heartbeat_task, return_exceptions=True)
