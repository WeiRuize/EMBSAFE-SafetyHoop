# EMBSAFE · 安全箍软件系统

本地控制网关连接机器人 SDK、相机和安全箍硬件。Dashboard 提供相机画面、链路心跳、算法判定、目标设备切换、停机请求与回执日志。安全算法通过协议接入，可独立运行和升级。

异地查看使用独立的只读账号和 HTTPS 隧道。[跨局域网查看与验收](deploy/REMOTE_VIEW.md)

## Dashboard 与安全算法管理

当前支持四机型 Dashboard、登录注册、个人资料、中英文切换和 7 天登录会话。`/algorithms` 为独立算法管理页，支持上传 `.py`、`.onnx`、`.zip` 文件、查看版本和 SHA-256 摘要、按机器人保存或清除算法选择。上传文件仅存档，算法执行器尚未接入；不会改变既有联锁行为。

- [Mac 本机运行与固定公网入口](deploy/LOCAL_MAC.md)
- [RK3588 部署与自启动](deploy/RK3588.md)
- [软件架构](ARCHITECTURE.md) · [通信安全机制](SECURITY_DESIGN.md)

仓库不包含运行数据库、账号密码、私钥和隧道令牌。需在部署端单独配置；示例中的实验室路径与设备标识需按现场调整。随附的 `deploy/lab-board-ca.pem` 是实验室公开 CA 证书，不含私钥，新环境应签发自己的证书。

## 技术栈与构建

Dashboard 使用 React 和严格模式 TypeScript。组件、网关协议类型和浏览器测试位于 [frontend](frontend/)。Python aiohttp 网关继续提供 HTTPS、WebSocket、mTLS 和静态页面，每台机器人的停机记录与联锁状态由原有 SQLite 库维护。Go2 ROS 和 PiPER CAN 控制进程通过已有接口工作。

修改前端后，在开发机执行以下命令。部署包带上生成的 `safetyhoop/web/app.js`、HTML、样式、vendor/ 和 models/ 目录。板上只需运行 Python 服务。

```sh
cd frontend
npm ci
npm run build
```

运行界面回归时，先激活能运行网关的 Python 环境，再在 `frontend/` 执行 `npx playwright install chromium` 和 `npm run test:e2e`。测试启动独立的本机模拟器，覆盖设备切换、收帧、停机、人工审核、过期审核和断线。构建依赖由 `package-lock.json` 锁定。

## 运行模拟闭环

需要 Python 3.10+。在本目录执行：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m safetyhoop
```

打开 [本机控制台](http://127.0.0.1:8765/)。选择设备，点击 **模拟入侵**，模拟安全箍会通过独立 WebSocket 回传判定并请求停机。也可点击 **软件急停** 并确认。看到「运动已锁定」后，点 **人工审核放行**，输入原因并确认现场条件。放行保留停机记录和审批日志。

链路拓扑使用本地随附的 Three.js 0.187.0 模块，离线局域网可用。选择设备时加载对应的本地 GLB。WebGL 2 不可用时显示该机型同视角的静态图。 [机型模型来源](safetyhoop/web/models/SOURCES.md) · [Dashboard 预览](dashboard-preview.png) · [Three.js MIT 许可](safetyhoop/web/vendor/three-LICENSE.txt)

演示相机是 ImageGen 内置工具生成的测试区画面，由网关循环发送。模拟判定来自预设事件。模拟数据在进程重启时清空。

<details>
<summary>模拟画面来源</summary>

素材保存在 [safetyhoop/demo-camera.jpg](safetyhoop/demo-camera.jpg)。生成提示词如下。

> Generate a single photorealistic landscape image for an industrial robot monitoring dashboard's simulated fixed camera feed. A high corner-mounted wide-angle security camera looks down into a compact robotics test bay, neat polished gray concrete floor, subtle yellow and black rectangular floor safety markings, a small silver industrial quadruped research robot standing at center-right in the middle distance and one technician at the far left edge outside the taped zone, dark warehouse shelving to the right, glass laboratory wall to rear, cool subdued machine-vision tones, clear photographic detail, neutral low-saturation palette, realistic industrial overhead lighting. 16:9 wide frame. It should look like a clean industrial camera frame rather than a marketing image. No labels, no text, no numbers, no logos, no UI, no bounding boxes, no watermark.

</details>

## Python 接入示例

在项目目录安装依赖后运行：

```bash
python -m examples.perception_to_stop
```

示例自行启动一个独立的回环模拟网关，并用同一个 Python 客户端接收感知帧和发送控制消息。占位算法在帧序号达到 3 时返回 `stop`。命令会依次输出 JPEG 帧、判定、停机受理及 `state=simulated` 回执。通过 `frame_id` 可以关联原始帧和回执，通过 `request_id` 可以关联受理和回执。

`run_closed_loop(peer, robot_id, evaluate, engine=...)` 依次调用：

1. 从 `peer.perception` 读取二进制帧，`decode_frame()` 拆出元数据和 JPEG。把两者交给异步算法函数 `evaluate(frame, jpeg)`，返回 `(level, reason)`。
2. 用 `await peer.report_decision(...)` 发送带 `frame_id` 的判定。仅在判定为 `stop` 时调用 `await peer.request_stop(...)`，客户端负责申请挑战并提交停机。
3. 用原 `request_id` 调用 `await peer.stop_status(request_id)`，直到状态不再是 `pending`。脚本在第一个停机回执后退出，整段演示超时为 10 秒。

真机集成时，把下面的调用接到异步函数中，传入实际的 `evaluate` 实现和绑定的机器人 ID：

```python
from examples.perception_to_stop import run_closed_loop
from safetyhoop.peer import connect_hoop

async with connect_hoop(
    "wss://gateway-ot.example:8766", "hoop-rk3588",
    "gateway-ca.pem", "rk3588-client-chain.pem", "rk3588-client.key",
) as peer:
    receipt = await run_closed_loop(peer, "go2-lab", evaluate, engine="safety-algorithm")
```

正式部署时按现场策略管理超时和重连。长耗时推理应放到工作线程或进程，以免阻塞心跳。请在示例生成请求 ID 的位置加入持久化，重连后用原 ID 查询。 [示例代码](examples/perception_to_stop.py) · [真机部署](DEPLOYMENT.md#安全箍程序接入)

## 接入真机

在 Linux 机器人侧运行网关，每实例对应一台机器人，可接入多路相机。安全箍 RK3588 经独立 mTLS 端口接入，Dashboard 使用 HTTPS 端口。每台安全箍配置证书指纹、设备标识、绑定目标与停机授权。部署时先以仅监测权限检查双链路。 [证书、端口与真机部署说明](DEPLOYMENT.md)

| 设备 | 真机配置与停机行为 |
| --- | --- |
| Unitree Go2 | `model: "go2"`，指定 `interface` 和可选 DDS `domain`。安装官方 SDK2 Python，停机调用 `SportClient.StopMove()`。控制器返回 0 时展示 SDK 应答。相机可设 `{"id":"CAM-01","kind":"go2"}`，通过同一 DDS 网卡取图。 |
| Unitree G1-D | `model: "g1d"`，按设备选 `layout: "fixed"` 或 `"mobile"`。将 `arm_stop_argv` 绑定到当前拥有运动控制权的双臂任务控制器。移动版同时配置 `base_stop_argv`，两路并发调用，各自报告结果。 |
| AgileX PiPER | `model: "piper"`，可通过 SocketCAN 或支持 `gs_usb` 的 USB-CAN 接入。配置 `piper_joint_can` 联锁后，从 Dashboard 停机及人工审核放行，机械臂运动通过专用控制器。 [接入和测试说明](DEPLOYMENT.md#piper-机械臂接入) |
| RANGER MINI V3 | `model: "ranger-mini"`、`variant: "v3"` 和辅助程序绝对路径。登记 `interface` 后读取系统与运动反馈；操作员停机时仅在 CAN 控制模式发送零速。省略接口可在未接车时部署。 |

### 相机配置

`cameras` 中的画面同时显示在 Dashboard，`camera_primary` 指定安全箍算法接收的相机，省略时使用列表首项。现有单路 `camera` 配置仍可使用。每路采集独立维护新鲜度，掉线时对应画面显示中断。相机重连期间控制通道继续工作。

G1-D 固定底座示例使用官方 RobotSkills 绘画执行器和机身 TeleImager。命令配置须匹配运行中的双臂控制器。把 `g1d-camera.example`、端口和尺寸替换为机身图像服务的实际配置。头部 `head_camera` 须开启双目并输出左右拼接的 JPEG，`stereo_shape` 填写实际 `image_shape`，顺序为高、宽。两个腕部端口分别取 `left_wrist_camera` 与 `right_wrist_camera`，当前版配置项为 `color_zmq_port`，旧版为 `zmq_port`。在网关安装 `pyzmq` 和 `Pillow` 后接入已运行的机身图像服务。 [宇树 G1-D 相机接入说明](https://github.com/unitreerobotics/unitree_robotskills/blob/main/unitree_gpt6/g1d_draw/README.md#check-connectivity-and-cameras) · [TeleImager 配置](https://github.com/unitreerobotics/teleimager#22-start-the-server)

```json
{
  "hoop": {
    "peer_id": "hoop-rk3588",
    "robot_id": "g1d-lab",
    "certificate_sha256": "REPLACE_WITH_RK3588_LEAF_CERTIFICATE_SHA256",
    "allow_stop": false
  },
  "robot": {
    "id": "g1d-lab",
    "model": "g1d",
    "layout": "fixed",
    "arm_stop_argv": [
      "/绝对路径/robot-paint-execute", "stop", "--config", "/绝对路径/device.json"
    ]
  },
  "camera_primary": "G1D-HEAD-L",
  "cameras": [
    {"id": "G1D-HEAD-L", "label": "头部左目", "kind": "teleimager", "source": "tcp://g1d-camera.example:55555", "view": "left", "stereo_shape": [480, 1280]},
    {"id": "G1D-HEAD-R", "label": "头部右目", "kind": "teleimager", "source": "tcp://g1d-camera.example:55555", "view": "right", "stereo_shape": [480, 1280]},
    {"id": "G1D-WRIST-L", "label": "左腕相机", "kind": "teleimager", "source": "tcp://g1d-camera.example:55556"},
    {"id": "G1D-WRIST-R", "label": "右腕相机", "kind": "teleimager", "source": "tcp://g1d-camera.example:55557"}
  ]
}
```

USB/V4L2 或 RTSP 相机使用 `"kind": "ffmpeg"`，并安装 FFmpeg。在 `source` 中填写 `/dev/video0` 或实际 RTSP URL。现有 ROS 2 JPEG 话题可通过 `"kind": "ros2-jpeg"` 独立旁路订阅。省略相机配置可单测控制链路。 [感知塔旁路配置](DEPLOYMENT.md#go2-感知塔只读联调)

RANGER MINI V3 在 Linux 下载官方 [ugv_sdk](https://github.com/agilexrobotics/ugv_sdk) 后构建：

```bash
cmake -S native -B build/ranger -DUGV_SDK_SOURCE=/path/to/ugv_sdk
cmake --build build/ranger
```

在真机联调前，应确认停机命令的控制权和独立硬件急停。Go2 或 RANGER MINI V3 的并行运动发布器可能覆盖软件停机请求。PiPER 的设备急停模式可能伴随机械臂下降。G1-D 移动版需要同时核验底盘和双臂的停机覆盖。 [Unitree 安全说明](https://github.com/unitreerobotics/unitree_robotskills/blob/main/docs/safety.md) · [PiPER 官方示例](https://github.com/agilexrobotics/piper_sdk_demo/blob/master/README%28EN%29.MD)

## 验证

```bash
python -m unittest discover -s tests -v
```

集成测试使用 OpenSSL 临时证书和回环端口，覆盖 mTLS、设备授权、停机重放与模拟闭环。Go2、PiPER、G1-D 与 RANGER MINI V3 的真机固件、SDK、命令权限和物理停稳仍须台架实测。

[功能复核清单](ACCEPTANCE.md) · [架构和 WebSocket 协议](ARCHITECTURE.md) · [通信与控制安全设计](SECURITY_DESIGN.md)
