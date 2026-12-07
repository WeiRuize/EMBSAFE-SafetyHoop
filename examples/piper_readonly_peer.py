"""Run the registered robot safety-hoop client with read-only mTLS access."""

import argparse
import asyncio

from aiohttp import WSMsgType

from examples.perception_to_stop import decode_frame
from safetyhoop.peer import connect_hoop


async def observe(peer, robot_id, sensor_id):
    if peer.robot_ids != (robot_id,) or peer.stop_allowed:
        raise ValueError("需要绑定指定机器人，并保持 hoop.allow_stop=false")
    print(f"安全箍 mTLS 双链路在线 · {robot_id} · 停机授权关闭", flush=True)
    first_frame = True
    async for packet in peer.perception:
        if packet.type == WSMsgType.ERROR:
            raise ConnectionError("机器人感知流接收失败")
        if packet.type != WSMsgType.BINARY:
            continue
        frame, jpeg = decode_frame(packet.data)
        if frame["simulated"] is not False or frame["robot_id"] != robot_id or frame["sensor_id"] != sensor_id:
            raise ValueError("感知帧与绑定的 机器人和相机不匹配")
        if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
            raise ValueError("收到无效的相机 JPEG")
        await peer.report_decision(robot_id, frame["frame_id"], "unknown",
                                   "算法占位，尚无安全判定", "readonly-placeholder")
        if first_frame:
            print(f"收到首帧 · {sensor_id} · {len(jpeg)} 字节", flush=True)
            first_frame = False
    raise ConnectionError("机器人感知链路已关闭")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("gateway", "peer-id", "robot-id", "sensor-id", "ca", "cert", "key"):
        parser.add_argument(f"--{field}", required=True)
    args = parser.parse_args()
    async with connect_hoop(args.gateway, args.peer_id, args.ca, args.cert, args.key) as peer:
        await observe(peer, args.robot_id, args.sensor_id)


if __name__ == "__main__":
    asyncio.run(main())
