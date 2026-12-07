# PiPER 腕部 D405

Dashboard 显示 D405 的彩色画面。把 [相机配置](piper_d405_camera.json) 中的 `cameras` 和 `camera_primary` 合入 PiPER 网关配置。若现场已有相机驱动，沿用其彩色 JPEG 话题，并把 `topic` 改为实际名称。网关通过 ROS 2 建立独立订阅，现有相机发布和订阅继续运行。 [RealSense ROS 2 话题及参数](https://github.com/realsenseai/realsense-ros/blob/ros2-master/README.md)

相机尚无驱动进程时，在**连接 D405 的上位机**安装 RealSense ROS 2 驱动和 `compressed_image_transport`。加载 ROS 2 环境后，使用枚举得到的 D405 序列号启动驱动。参数值前的 `_` 保证 ROS 将序列号按字符串读取。 [RealSense ROS 2 驱动](https://github.com/realsenseai/realsense-ros/blob/ros2-master/README.md) · [RealSense 压缩图像说明](https://github.com/realsenseai/realsense-ros/issues/3370)

```bash
rs-enumerate-devices -s
ros2 launch realsense2_camera rs_launch.py \
  camera_namespace:=piper camera_name:=wrist device_type:=d405 \
  serial_no:=_D405_SERIAL enable_color:=true
```

在网关所用的 ROS 域中运行以下命令。检查脚本成功时会输出相机 ID、话题和 JPEG 字节数。Dashboard 应显示「PiPER 腕部 D405」并持续更新。若现场话题不同，通过 `--topic` 传入实际话题。

```bash
ros2 topic info /piper/wrist/color/image_raw/compressed
python -m examples.piper_d405_probe
```

腕部 D405 已连接感知塔时，若没有运行 RealSense ROS 驱动，可用独立发布进程发布彩色 JPEG。进程需要 ROS 2 和带 V4L2 支持的 OpenCV。先确认彩色节点空闲，再选用 `/dev/v4l/by-id/` 下已核验的彩色入口。启动网关和发布进程时都加载同一个 ROS 2 环境。

```bash
source /opt/ros/humble/setup.bash
python -m examples.piper_d405_publisher \
  --device /dev/v4l/by-id/usb-Intel_R__RealSense_TM__Depth_Camera_405_Intel_R__RealSense_TM__Depth_Camera_405-video-index4 \
  --topic /piper/wrist/color/image_raw/compressed
```

感知塔 `192.168.1.108` 使用 [D405 发布单元](safetyhoop-piper-d405.service) 和 [PiPER Dashboard 单元](safetyhoop-piper-dashboard.service) 挂到 `multi-user.target`。发布单元等到彩色设备可用后启动，启动失败每 3 秒重试。两个单元独立于 PiPER CAN 和 Go2 联锁，Dashboard 使用原有回环端口、证书和停机数据库。

在机械臂停稳、运动许可关闭时，可以重启这两个单元验收恢复。用 `systemctl is-enabled` 和 `systemctl is-active` 检查两个单元，再打开 Dashboard 确认 PiPER 腕部图像连续更新。整机冷启动验证需安排共享感知塔的维护窗口。

PiPER 安全箍客户端由 [只读客户端单元](safetyhoop-piper-peer.service) 开机启动，通过 `wss://127.0.0.1:8894` 建立两条 mTLS 链路。客户端使用 PiPER 专用证书，网关在 `config.piper.json` 绑定证书指纹、`hoop-piper` 和 `piper-lab`，保持 `hoop.allow_stop=false`。客户端只回传与真实 D405 帧关联的 `unknown` 占位判定。证书路径按单元文件设置，签发 CA 的私钥与运行凭据分开保存。 [mTLS 部署与轮换](../DEPLOYMENT.md#证书和配置)
