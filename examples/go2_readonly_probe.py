"""Receive Go2 frames and report placeholder judgments over the RK3588 mTLS link."""

import argparse
import asyncio

from aiohttp import WSMsgType

from examples.perception_to_stop import decode_frame
from safetyhoop.peer import connect_hoop


async def inspect_go2(peer, robot_id, frame_limit=3, *, sensor_id=None):
    if peer.robot_ids != (robot_id,) or peer.stop_allowed:
        raise ValueError("需要绑定目标 Go2，并设置 hoop.allow_stop=false")

    received = 0
    async for packet in peer.perception:
        if packet.type == WSMsgType.ERROR:
            raise ConnectionError("Go2 感知流接收失败")
        if packet.type != WSMsgType.BINARY:
            continue
        frame, jpeg = decode_frame(packet.data)
        if frame["simulated"] is not False or frame["robot_id"] != robot_id:
            raise ValueError("预期收到绑定目标的真机帧")
        if sensor_id is not None and frame.get("sensor_id") != sensor_id:
            raise ValueError(f"相机源不符，预期 {sensor_id}，收到 {frame.get('sensor_id')}")
        if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
            raise ValueError("收到无效 JPEG 载荷")
        await peer.report_decision(
            robot_id, frame["frame_id"], "unknown", "Go2 联调占位，尚无算法判定", "go2-bench-placeholder",
        )
        received += 1
        print(f"收帧 sensor_id={frame.get('sensor_id')} seq={frame['seq']} frame_id={frame['frame_id']} "
              f"jpeg_bytes={len(jpeg)} 占位判定=unknown", flush=True)
        if frame_limit is not None and received == frame_limit:
            return frame["frame_id"]
    raise ConnectionError("Go2 感知流已关闭")


async def main():
    parser = argparse.ArgumentParser(description="在 RK3588 上验证 Go2 感知流与只读判定回传")
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--peer-id", required=True)
    parser.add_argument("--robot-id", required=True)
    parser.add_argument("--sensor-id", help="核对感知主画面的相机 ID，例如 GO2-FRONT")
    parser.add_argument("--ca", required=True)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--watch", action="store_true", help="保持只读连接并持续回传占位判定")
    args = parser.parse_args()
    async with connect_hoop(args.gateway, args.peer_id, args.ca, args.cert, args.key) as peer:
        if args.watch:
            await inspect_go2(peer, args.robot_id, frame_limit=None, sensor_id=args.sensor_id)
            return
        frame_id = await asyncio.wait_for(inspect_go2(peer, args.robot_id, sensor_id=args.sensor_id), timeout=20)
        print(f"三帧已接收，占位判定已发送，请在网关核对 frame_id={frame_id}")


if __name__ == "__main__":
    asyncio.run(main())
