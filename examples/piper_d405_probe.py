"""Read one JPEG from the PiPER wrist D405 ROS 2 topic."""

import argparse
import asyncio
import json
from contextlib import aclosing
from pathlib import Path

from safetyhoop.camera import ros2_jpeg_frames
from safetyhoop.protocol import MAX_JPEG


async def probe(topic):
    async with aclosing(ros2_jpeg_frames({"topic": topic})) as frames:
        jpeg = await asyncio.wait_for(anext(frames), timeout=9)
    if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9") or len(jpeg) > MAX_JPEG:
        raise ValueError("话题首帧需要是 1 MiB 内的 JPEG")
    return {"sensor_id": "PIPER-WRIST-D405", "topic": topic, "jpeg_bytes": len(jpeg)}


def main():
    profile = json.loads(Path(__file__).with_name("piper_d405_camera.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default=profile["cameras"][0]["topic"], help="D405 color CompressedImage topic")
    args = parser.parse_args()
    if not args.topic.startswith("/"):
        parser.error("请输入绝对 ROS 2 话题名")
    try:
        print(json.dumps(asyncio.run(probe(args.topic)), ensure_ascii=False))
    except (asyncio.TimeoutError, ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"D405 检查失败 · {exc}\n")


if __name__ == "__main__":
    main()
