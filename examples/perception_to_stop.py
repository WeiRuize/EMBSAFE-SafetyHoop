"""Run the perception-to-stop example against an isolated local simulation."""

import asyncio
import struct
from uuid import uuid4

from aiohttp import WSMsgType, web

from safetyhoop.peer import connect_simulated_hoop
from safetyhoop.protocol import read_message
from safetyhoop.server import GATEWAY, create_app


def decode_frame(packet):
    (header_size,) = struct.unpack_from("!I", packet)
    header_end = 4 + header_size
    if not 4 < header_end < len(packet):
        raise ValueError("无效的感知帧包长度")
    frame = read_message(packet[4:header_end])
    jpeg = packet[header_end:]
    if frame["type"] != "perception.frame" or frame["encoding"] != "jpeg" or frame["bytes"] != len(jpeg):
        raise ValueError("感知帧元数据与 JPEG 载荷不匹配")
    return frame, jpeg


async def simulated_decision(frame, _jpeg):
    """Deterministic fixture for the demo; replace this with real inference."""
    if frame["simulated"] is not True:
        raise ValueError("占位算法仅接受模拟帧")
    if frame["seq"] < 3:
        return "clear", "占位算法未触发停机"
    return "stop", "占位算法触发模拟停机"


async def run_closed_loop(peer, robot_id, evaluate, *, engine):
    if robot_id not in peer.robot_ids:
        raise ValueError(f"网关未绑定目标设备 {robot_id}")
    async for packet in peer.perception:
        if packet.type == WSMsgType.ERROR:
            raise ConnectionError("感知连接收帧失败")
        if packet.type != WSMsgType.BINARY:
            continue
        frame, jpeg = decode_frame(packet.data)
        if frame["robot_id"] != robot_id and not (frame["simulated"] and frame["robot_id"] is None):
            raise ValueError("感知帧与目标机器人不匹配")
        frame_id = frame["frame_id"]
        print(f"收帧 seq={frame['seq']} frame_id={frame_id} jpeg_bytes={len(jpeg)}")
        level, reason = await evaluate(frame, jpeg)
        await peer.report_decision(robot_id, frame_id, level, reason, engine)
        print(f"判定已发送 level={level} frame_id={frame_id}")
        if level != "stop":
            continue

        request_id = uuid4().hex
        print(f"申请软件停机 robot_id={robot_id} request_id={request_id}")
        accepted = await peer.request_stop(robot_id, request_id, reason, frame_id=frame_id)
        print(f"停机已受理 state={accepted['state']} request_id={request_id}")

        while True:
            receipt = await peer.stop_status(request_id)
            if receipt["state"] != "pending":
                print(f"停机回执 state={receipt['state']} request_id={receipt['request_id']} "
                      f"frame_id={receipt['frame_id']} detail={receipt['detail']}")
                return receipt
            await asyncio.sleep(0.05)
    raise ConnectionError("感知连接在触发停机前关闭")


async def main():
    app = create_app()
    runner = web.AppRunner(app, shutdown_timeout=2)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", port=0).start()
        port = runner.addresses[0][1]
        async with connect_simulated_hoop(port, "python-example", app[GATEWAY].token) as peer:
            receipt = await asyncio.wait_for(
                run_closed_loop(peer, "go2", simulated_decision, engine="example-placeholder"), timeout=10,
            )
        if receipt["state"] != "simulated":
            raise RuntimeError(f"模拟停机未完成 · {receipt['detail']}")
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
