"""Publish the PiPER wrist D405 color stream when no camera driver is running."""

import argparse
import time

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="D405 color V4L2 node or stable by-id symlink")
    parser.add_argument("--topic", required=True, help="D405 color CompressedImage topic from the gateway config")
    args = parser.parse_args()

    import cv2
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CompressedImage

    cv2.setNumThreads(1)
    capture = cv2.VideoCapture(args.device, cv2.CAP_V4L2)
    try:
        if not capture.isOpened():
            raise OSError(f"无法打开 D405 彩色节点 {args.device}")
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        capture.set(cv2.CAP_PROP_FPS, 15)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        rclpy.init(args=[])
        node = rclpy.create_node("safetyhoop_piper_d405")
        try:
            publisher = node.create_publisher(CompressedImage, args.topic, qos_profile_sensor_data)
            next_frame = 0.0
            while rclpy.ok():
                ok, image = capture.read()
                if not ok:
                    raise OSError("D405 彩色节点未返回图像")
                now = time.monotonic()
                if now < next_frame:
                    continue
                ok, jpeg = cv2.imencode(".jpg", image)
                if not ok:
                    raise OSError("D405 彩色图像 JPEG 编码失败")
                message = CompressedImage()
                message.header.stamp = node.get_clock().now().to_msg()
                message.header.frame_id = "piper_wrist_color_optical_frame"
                message.format = "bgr8; jpeg compressed bgr8"
                message.data = jpeg.tobytes()
                publisher.publish(message)
                next_frame = now + 0.25
        finally:
            node.destroy_node()
            rclpy.try_shutdown()
    finally:
        capture.release()


if __name__ == "__main__":
    main()
