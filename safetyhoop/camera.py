import asyncio
import time
from pathlib import Path
from uuid import uuid4

from .adapters import init_dds
from .protocol import Frame, MAX_JPEG, message, now_ms
from .teleimager import stereo_views, teleimager_frames


async def ffmpeg_frames(config):
    source = config["source"]
    is_device = source.startswith("/dev/video")
    is_rtsp = source.startswith(("rtsp://", "rtsps://"))
    options = ["-f", "v4l2"] if is_device else ["-rtsp_transport", "tcp"] if is_rtsp else []
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-loglevel", "error", *options, "-i", source,
        "-an", "-vf", "fps=4,scale='min(1024,iw)':-2", "-c:v", "mjpeg", "-q:v", "5",
        "-threads", "1", "-f", "image2pipe", "pipe:1",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        buffer = bytearray()
        while chunk := await asyncio.wait_for(process.stdout.read(65536), 8):
            buffer.extend(chunk)
            while (start := buffer.find(b"\xff\xd8")) != -1:
                if start:
                    del buffer[:start]
                end = buffer.find(b"\xff\xd9", 2)
                if end == -1:
                    break
                jpeg = bytes(buffer[:end + 2])
                del buffer[:end + 2]
                if len(jpeg) <= MAX_JPEG:
                    yield jpeg
            if len(buffer) > MAX_JPEG:
                del buffer[:-1]
        raise OSError("FFmpeg 视频源关闭")
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        await process.communicate()


async def demo_frames():
    jpeg = Path(__file__).with_name("demo-camera.jpg").read_bytes()
    while True:
        yield jpeg
        await asyncio.sleep(0.25)


async def go2_frames(config):
    def client():
        from unitree_sdk2py.go2.video.video_client import VideoClient

        init_dds(config["interface"], config.get("domain", 0))
        video = VideoClient()
        video.SetTimeout(1.0)
        video.Init()
        return video

    video = await asyncio.to_thread(client)
    while True:
        code, data = await asyncio.to_thread(video.GetImageSample)
        if code != 0:
            raise OSError(f"Go2 VideoClient 返回 {code}")
        yield bytes(data)
        await asyncio.sleep(0.25)


async def ros2_jpeg_frames(config):
    import rclpy
    from rclpy.context import Context
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
    from rclpy.signals import SignalHandlerOptions
    from sensor_msgs.msg import CompressedImage

    context = Context()
    rclpy.init(context=context, signal_handler_options=SignalHandlerOptions.NO)
    node = rclpy.create_node(f"safetyhoop_camera_{uuid4().hex[:8]}", context=context,
                             enable_rosout=False, start_parameter_services=False)
    executor = SingleThreadedExecutor(context=context)
    executor.add_node(node)
    latest = None
    last_arrival = time.monotonic()

    def receive(image):
        nonlocal latest, last_arrival
        latest = image.data
        last_arrival = time.monotonic()

    qos = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=1,
                     reliability=ReliabilityPolicy.BEST_EFFORT, durability=DurabilityPolicy.VOLATILE)
    try:
        node.create_subscription(CompressedImage, config["topic"], receive, qos)
        next_frame = 0
        while True:
            executor.spin_once(timeout_sec=0)
            now = time.monotonic()
            if now - last_arrival > 8:
                raise TimeoutError("ROS 2 相机话题暂无数据")
            if latest is not None and now >= next_frame:
                jpeg, latest = bytes(latest), None
                next_frame = now + 0.25
                yield jpeg
            await asyncio.sleep(0.025)
    finally:
        executor.shutdown()
        node.destroy_node()
        context.try_shutdown()


async def capture(state, cameras, demo):
    config = cameras[0]
    stream_ids = {camera["id"]: uuid4().hex for camera in cameras}
    stereo = [camera for camera in cameras if config.get("kind") == "teleimager" and "view" in camera]
    views = {camera["view"] for camera in stereo}
    seq = 0
    unavailable = False
    while True:
        try:
            if demo:
                frames = demo_frames()
            elif config["kind"] == "go2":
                frames = go2_frames(config)
            elif config["kind"] == "ros2-jpeg":
                frames = ros2_jpeg_frames(config)
            elif config["kind"] == "teleimager":
                frames = teleimager_frames(config["source"])
            else:
                frames = ffmpeg_frames(config)
            try:
                async for jpeg in frames:
                    if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9") or len(jpeg) > MAX_JPEG:
                        raise ValueError("视频源返回无效 JPEG 或图像超过 1 MiB")
                    receipt, receipt_ms = time.monotonic(), now_ms()
                    images = (await asyncio.to_thread(stereo_views, jpeg, views, stereo[0]["stereo_shape"])
                              if stereo else {None: jpeg})
                    if unavailable or seq == 0:
                        for camera in cameras:
                            camera_id = camera["id"]
                            state.event("info", "camera.online", f"相机数据流就绪 · {camera_id}", camera.get("robot_id"))
                            state.frame_rates[camera_id].clear()
                        unavailable = False
                    seq += 1
                    for camera in cameras:
                        camera_id = camera["id"]
                        image = images[camera.get("view") if views else None]
                        if len(image) > MAX_JPEG:
                            raise ValueError("双目图像超过 1 MiB")
                        metadata = message(
                            "perception.frame", frame_id=f"{stream_ids[camera_id]}:{seq}", seq=seq,
                            robot_id=camera.get("robot_id"), sensor_id=camera_id,
                            gateway_rx_ms=receipt_ms, encoding="jpeg", bytes=len(image), simulated=demo,
                        )
                        state.publish_frame(Frame(metadata, image, receipt))
            finally:
                await frames.aclose()
        except (asyncio.TimeoutError, ImportError, OSError, ValueError, RuntimeError) as exc:
            if not unavailable:
                for camera in cameras:
                    state.event("warn", "camera.unavailable", f"相机源中断 · {camera['id']} · {type(exc).__name__}",
                                camera.get("robot_id"))
                unavailable = True
            await asyncio.sleep(1)
