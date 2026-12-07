import asyncio
from io import BytesIO

from .protocol import MAX_JPEG


async def teleimager_frames(source):
    import zmq
    from zmq.asyncio import Context

    socket = Context.instance().socket(zmq.SUB)
    try:
        socket.setsockopt(zmq.SUBSCRIBE, b"")
        socket.setsockopt(zmq.CONFLATE, 1)
        socket.setsockopt(zmq.MAXMSGSIZE, MAX_JPEG)
        socket.connect(source)
        while True:
            yield await asyncio.wait_for(socket.recv(), 8)
            await asyncio.sleep(.25)
    except zmq.ZMQError as exc:
        raise OSError("TeleImager 相机连接中断") from exc
    finally:
        socket.close(linger=0)


def stereo_views(jpeg, views, shape):
    from PIL import Image

    images = {None: jpeg}
    try:
        frame = Image.open(BytesIO(jpeg), formats=("JPEG",))
    except Image.DecompressionBombError as exc:
        raise ValueError("TeleImager JPEG 尺寸过大") from exc
    with frame:
        width, height = frame.size
        if [height, width] != shape or width * height > 8_847_360:
            raise ValueError("TeleImager JPEG 尺寸与双目配置不符")
        middle = width // 2
        for view in views:
            start = 0 if view == "left" else middle
            image = BytesIO()
            frame.crop((start, 0, start + middle, height)).convert("RGB").save(image, "JPEG", quality=85)
            images[view] = image.getvalue()
    return images
