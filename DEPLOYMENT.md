# 真机通信安全部署

独立 RK3588 的现网地址、TLS 信任、自启单元、PiPER 上电规则和一体部署步骤见[独立板接入说明](deploy/RK3588.md)。


## 一台安全箍绑定一台机器人

每个网关进程管理一台机器人，维护一组安全箍证书绑定。运行网关和客户端需要 Python 3.10+、支持 TLS 1.3 的 OpenSSL 和项目的 `requirements.txt`。在机器人侧网关和 RK3588 各部署一份项目。具备 Go2 DDS 网口的感知塔也可暂时同时运行两个独立进程，用回环连接验证应用层。机器人 SDK 安装在网关侧。 [机型配置](README.md#接入真机)

| 默认端口 | 访问者 | 身份校验 |
| --- | --- | --- |
| TCP 8766 | RK3588 的控制和感知 WebSocket | TLS 1.3 双向证书校验，并比对设备叶证书 SHA-256 指纹与 `peer_id` |
| TCP 8765 | 操作员 Dashboard | TLS 1.3 服务端证书、操作员凭据与同源校验 |

在防火墙上将 8766 限定到安全箍有线网，将 8765 限定到运维网。根据实际网卡地址填写 `--host` 和 `--hoop-host`。mTLS 由网关进程直接终止，网络转发保留 TLS 连接。 [TLS 1.3 规范](https://www.rfc-editor.org/info/rfc9846/) · [Python TLS 证书校验](https://docs.python.org/3/library/ssl.html#ssl.CERT_REQUIRED)

## 证书和配置

1. 在网关和 RK3588 分别生成私钥，由现场 CA 签发。网关证书须包含客户端实际使用的 DNS 名称或 IP 的 SAN，且用途为 `serverAuth`；安全箍证书用途为 `clientAuth`。证书文件可包含叶证书和中间证书链，叶证书排在首位。将服务端签发 CA 的信任链装到 RK3588 和操作员客户端，网关单独配置用于验签安全箍的客户端 CA。私钥由对应服务用户读取。
2. 在可信环境核对**该台 RK3588 的叶证书**并读取指纹。将 `config.example.json` 复制成 `config.local.json`，填入冒号分隔或连续的 SHA-256 十六进制指纹。按实际设备填写 `hoop.peer_id`。将 `hoop.robot_id` 和 `robot.id` 设为同一个目标，先保持 `hoop.allow_stop: false`。

   ```bash
   openssl x509 -in rk3588-client.pem -noout -fingerprint -sha256
   ```

3. 在网关为服务进程注入长度至少 16 字符的 `SAFETYHOOP_OPERATOR_PASSWORD`，使用实际地址和证书路径启动。控制台用户名为 `operator`。每实例使用独立数据库。

   ```bash
   python -m safetyhoop --config config.local.json \
     --host 192.168.10.20 --port 8765 \
     --hoop-host 192.168.42.1 --hoop-port 8766 \
     --cert /etc/safetyhoop/gateway-chain.pem --key /etc/safetyhoop/gateway.key \
     --client-ca /etc/safetyhoop/hoop-client-ca.pem \
     --database runtime/go2-lab.sqlite3
   ```

4. 在 RK3588 验证双链路。健康检查只完成 TLS 和协议握手，保持停机授权关闭即可运行。预期输出包含绑定的目标 ID 与“停机授权关闭”。

   ```bash
   python -m safetyhoop.peer --gateway wss://gateway-ot.example:8766 \
     --peer-id hoop-rk3588 \
     --ca /etc/safetyhoop/gateway-ca.pem \
     --cert /etc/safetyhoop/rk3588-client-chain.pem \
     --key /etc/safetyhoop/rk3588-client.key
   ```

5. 现场确认控制权、独立硬件急停和机器人处于台架测试状态后，将 `hoop.allow_stop` 改为 `true` 并重启网关。先核对停机受理与驱动回执，再独立测量实际停稳与失效行为。配置中的停机授权作用于 RK3588。通过 Dashboard 验证身份的操作员可向该网关的注册机器人提交停机。

旧版真机配置迁移到新版时，将原有顶层 `peer_id` 改为 `hoop` 证书绑定。安全箍端升级为 mTLS 客户端，并在 `stop.request` 前完成挑战。Bearer 凭据仅用于本机模拟。

替换安全箍证书时同步更新指纹并重启网关。撤销该台安全箍控制权时可将 `allow_stop` 设为 `false`，重启后仅允许监测；撤销连接权时替换该证书绑定，必要时同步更新 CA 信任链。本版使用静态绑定配置，证书轮换与撤销由部署流程完成。

## 安全箍程序接入

`safetyhoop.peer.connect_hoop` 提供 TLS 主机名验证、双通道握手和心跳。现有算法可从 `peer.perception` 读取二进制帧，用 `peer.report_decision(...)` 回传判定，用 `peer.request_stop(robot_id, request_id, reason, frame_id=None)` 执行挑战和提交。该调用返回网关受理状态；用 `await peer.stop_status(request_id)` 读取待执行状态或最终回执。

可先运行完整的 [Python 接入示例](README.md#python-接入示例) 验证调用顺序，再替换占位算法函数并切换到真机的 mTLS 连接。

在首次发送前由调用方生成并记录唯一请求 ID。连接断开时重连并按原 ID 查询；如要重试同一动作，使用同一请求 ID 和相同内容，客户端会申请新挑战。旧挑战为一次性凭据，控制连接关闭或超过五秒后失效。Dashboard 也通过一次性挑战提交停机。端到端停机链路增加一次往返，台架验收须包含带宽压力下的延迟。 [协议字段](ARCHITECTURE.md#安全箍-websocket-v1)

## Go2 感知塔只读联调

优先读取原服务已经发布的快照或镜像。感知塔已有 ROS 2 JPEG 话题时，网关可选下面的采集配置：

```json
{"camera":{"id":"TOWER-LEFT","kind":"ros2-jpeg","topic":"/GSM20260005/camera/left/jpeg"}}
```

`ros2-jpeg` 要求加载 ROS 2 环境，并使用可导入 `rclpy`、`sensor_msgs` 和本项目依赖的 Python。网关建立独立图像订阅，使用 Best Effort、Volatile 和单帧队列，按最多约 4 Hz 转发。原服务保留自己的图像订阅。旁路只监听配置的图像话题，控制主题和厂商执行服务继续由现有系统管理。

保持 `hoop.allow_stop=false`，在 RK3588 用以下命令收三帧并回传 `unknown` 占位判定。网关和客户端同板运行时使用回环地址：

```bash
python -m examples.go2_readonly_probe --gateway wss://127.0.0.1:8766 \
  --peer-id tower-rk3588 --robot-id go2-lab \
  --ca pki/ca.pem --cert pki/rk3588.pem --key pki/rk3588.key
```

旁路启用前后用同一个独立观察订阅测相机帧率和断流，并核对原控制话题的发布者、订阅者和原控制服务状态。已有运动服务处于工作状态时，还需观察它在旁路运行期间保持正常。验证真实停机前，确认当前命令所有者和独立硬件急停，由当前控制服务处理停机及命令抑制，避免后续速度命令覆盖停机。

## 本机 Dashboard 联调

在 Go2 联调配置中设置 `robot.simulate_stop: true` 和 `hoop.allow_stop: false`，用真实画面演练操作员停机。网关用模拟执行器返回回执，页面标注「实机画面 · 模拟停机」。只读客户端可加 `--watch` 持续收帧并回传占位判定。

感知塔网关保留 HTTPS 回环监听，本机通过 SSH 转发连接。在一个本机终端保持下列命令运行：

```bash
ssh -N -L 127.0.0.1:8876:127.0.0.1:8765 go2_tang
```

在另一终端从项目目录运行本地桥接，将路径替换为实际的远程联调目录和已核对的本地 CA 文件：

```bash
ssh go2_tang 'cat /远程联调目录/runtime/operator.password' |
  python -m examples.local_dashboard --ca /本地路径/tower-ca.pem
```

打开 [本机 Dashboard](http://127.0.0.1:8875/)，点击「模拟软件停机」并确认，检查停机回执与日志。桥接仅监听本机回环，校验转发后的 HTTPS 证书，拒绝跨源控制请求。

### 通过原厂 Go2 控制服务停机

感知塔上的原厂适配器应与 Go2 的实际有线接口一致。用链路状态和 Go2 地址的 ARP 应答核对接口，再通过原厂控制入口连接。启动后确认原厂 `/status` 为 `CONNECTED`、`/system_info` 有新鲜的运动状态、原控制发布者与 `adapter_go2` 订阅者均已就位。

配置 `robot.stop_backend: "vendor-ros"` 和 `robot.simulate_stop: false`，使 Dashboard 通过 `/adapter_go2/safe_stop` 请求原厂适配器停止运动。要求原厂参数 `safe_stop_action: "stop_move"`。当网关普通用户与原厂 root 用户之间出现 ROS 服务发现成功、调用超时，设置 `robot.ros_fastdds_profile` 为 [环回 UDP XML](examples/go2_fastdds_loopback.xml) 的绝对路径。该配置只作用于停机子进程，摄像头和原厂 ROS 进程继续使用原来的传输设置。

在现场确认安全后测试。Dashboard 显示「停走命令已应答」时，原厂适配器已确认 `StopMove` 成功。仅配置原厂停走接口时，页面禁用人工放行。Go2 ROS 速度联锁的独立配置见下文。

### 运动联锁控制器接入

在机身侧或实际拥有全部运动控制权的一侧实现锁定。遥控输入可绕过 ROS `cmd_vel` 时，必须在机身侧约束遥控运动，同时保留独立急停。现有相机和控制服务可继续运行，已锁定期间由运动控制器丢弃送达的运动指令。Go2 的 `SwitchJoystick` 是独立 SDK 方法，单凭该方法无法证明 ROS、App 与其他来源都受到联锁。 [宇树 Go2 SDK](https://github.com/unitreerobotics/unitree_sdk2_python/blob/master/unitree_sdk2py/go2/sport/sport_client.py)

网关用 `robot.interlock_socket` 指定控制器 Unix Socket 的绝对路径。Socket 及父目录须由可信服务账号管理，限定网关账号访问。接口使用 HTTP POST，JSON 请求包含 `robot_id`、`request_id` 和递增的 `generation`，成功响应返回相同字段以及对应状态。

| 路径 | HTTP 200 对应状态及条件 |
| --- | --- |
| `/interlock/lock` | `locked`。先锁存运动权限，丢弃排队轨迹和输入，再执行停走并以新鲜反馈确认停稳。 |
| `/interlock/release` | `released`。只接受当前锁定的请求 ID 和代次，检查现场联锁条件及摇杆回中，等待新的操作指令。 |

控制器须持久保存锁定和最新代次，重启或通信中断时保持锁定。过期代次或不匹配的请求须拒绝，重复请求需幂等。允许紧急停机抢占放行，放行不得回放旧指令。网关会在两秒内等待接口回执，失败时可提交原有停走命令并显示「运动锁定未确认」。放行未获确认时，页面保留记录并要求现场核验。更换网关数据库前先按控制器流程核对代次和锁定。

### Go2 ROS 速度联锁台架

联锁范围为现有 ROS `cmd_vel` 话题。原厂手持遥控直达机身，ROS 动作服务、其他直接 SDK 运动入口及独立急停各有自己的路径。 [控制路径图](ARCHITECTURE.md#go2-遥控和-ros-速度指令)

启用前先核验独立急停，停机后只把 `adapter_go2` 的速度订阅重映射到新建内部话题，例如 `--ros-args -r /GSM20260005/cmd_vel:=/safetyhoop/go2/cmd_vel_gated`。保留原发布者、其他订阅者和所有感知链路。联锁节点须为内部话题唯一发布者，原厂适配器须只从该内部话题接收速度。部署时核对原厂启动入口能持久应用这条重映射。回滚应在现场安全条件下执行，恢复原订阅连接并重新核对拓扑。

在感知塔设置板内 Fast DDS 环回配置，并启动 `python -m safetyhoop.go2_ros_gate --robot-id go2-lab --input /GSM20260005/cmd_vel --output /safetyhoop/go2/cmd_vel_gated --socket /绝对路径/go2-ros.sock --database /绝对路径/go2-ros.sqlite3`。网关用 `robot.interlock_socket` 对应该 Socket，并设置 `robot.interlock_scope: "ros_cmd_vel"`。从本机 Dashboard 执行一次锁定与现场审核来初始化运动许可。进程重启后仍需重新授权。

联锁节点先关闭速度转发，再调用原厂 `safe_stop`，同时检查实际路由和新鲜速度反馈。锁定期间丢弃收到的速度。放行后等待新的零速指令，随后只转发发布于放行和零速之后、年龄不超过 250 毫秒的 ROS 样本。发布源和网关应在同一个感知塔时钟域。验收记录锁定前后原话题端点、相机、输入丢弃和内部话题实际输出，现场独立核验停稳。

Dashboard 顶部提供「人工审核放行」。Go2 停走后最多等待 2.2 秒，收到连续四次有效停稳反馈才开放审核。若停稳未确认，可在确认现场安全后点「复核停稳」，重新检查当前锁定记录、ROS 路由和新鲜速度反馈。复核成功后仍需单独审核才能放行。

本台感知塔的联锁由 `safetyhoop-go2-ros-gate.service` 启动，Socket 为 `/run/safetyhoop-go2/ros-gate.sock`。Dashboard 使用 `config.dashboard-ros.json`。原厂程序保存在 `/opt/ros/humble/lib/adapter_go2/adapter_go2_node.safetyhoop-original`，原启动路径上的小型包装器给它追加唯一一条 ROS 速度话题重映射。原厂程序通过 `dpkg-divert` 保留，以免包更新绕过重映射。现场回滚时先确认安全、停止 Go2 适配器，恢复原启动路径与网关配置，再核验原 `cmd_vel` 订阅。联锁转发进程重启后默认关闭输出。

## PiPER 机械臂接入

PiPER 使用独立的关节控制进程。任务程序通过本机专用运动 Socket 提交六轴关节目标，Dashboard 通过另一个 Socket 提交停机和人工审核。部署时让关节任务经此进程发送 CAN，保留相机和状态订阅。直接接入物理 CAN 的控制程序、外部控制器和设备自带示教模式都在该联锁范围之外。独立硬件急停继续使用。

使用配置为 1 Mbit/s 的专用 SocketCAN 接口，或在缺少 `gs_usb` 内核驱动的设备用用户态 USB CAN。USB-CAN 长期部署使用 `usb:piper-can`，它解析 `/dev/piper-can` 到本次插入的 USB 地址。`usb:BUS:ADDRESS` 仍可用于临时诊断。探测只监听反馈并发送一次固件查询，运行时由联锁服务独占适配器。

**与既有上位机并行时**，先核对上位机使用的物理适配器。若它使用同一只用户态 `usb:piper-can`，保持原服务占用，暂缓配置本服务自启。可给安全箍分配专用适配器，或在上位机本身已使用 SocketCAN 时，让两个进程分别打开同一个已配置好的 CAN 网络接口。SocketCAN 会把匹配的反馈分别分发给订阅者。并行部署需在现场验证监听期间原控制正常，且验证停机期间由设备侧仲裁或上位机联锁阻止旁路继续发运动指令。 [libusb 接口占用](https://libusb.sourceforge.io/api-1.0/group__libusb__dev.html) · [Linux SocketCAN 接收机制](https://docs.kernel.org/networking/can.html)

```bash
python -m pip install 'python-can[gs-usb]==4.6.1' 'piper-sdk==0.6.2'
python -m examples.piper_readonly_probe --interface usb:4:3
```

在具备持续反馈的目标主机启动控制进程。`--database` 为控制器专用数据库，和网关停机数据库配对保留。两个 Socket 放在专用目录内，控制 Socket 限制网关访问，运动 Socket 只授权给受控任务程序。下例默认两个 Socket 仅服务账号可访问。

```bash
install -d -m 700 "$HOME/safetyhoop-piper"
python -m safetyhoop.piper_gate --robot-id piper-lab --interface usb:piper-can \
  --socket "$HOME/safetyhoop-piper/control.sock" \
  --motion-socket "$HOME/safetyhoop-piper/motion.sock" \
  --database "$HOME/safetyhoop-piper/latch.sqlite3"
```

在单独网关实例设置 `robot.model: "piper"`、`robot.id: "piper-lab"`、`robot.interface: "usb:piper-can"`、`robot.interlock_scope: "piper_joint_can"` 和 `robot.interlock_socket` 的对应绝对路径，使用与 PiPER 目标 ID 匹配的独立设备绑定。进程启动或重启时默认关闭运动许可。完成首次 Dashboard 停机和现场审核后才能接新任务。

### PiPER USB-CAN 热插拔

和 robotics_1 的真机程序一样，内核 `gs_usb` 已绑定时，先把该转接器对应的 SocketCAN 接口配置为 1 Mbit/s 并启用。传入 `--interface usb:piper-can` 时，联锁进程按设备别名定位内核接口，每次重连都重新解析接口名。它复用已绑定的驱动，并保留现有用户态转接器的接入方式。板载 `can0` 等接口可能连接不同的总线。

读取适配器的 USB 厂商 ID、产品 ID、序列号，再给目标设备配置 udev 规则。以下以 `1d50:606f` 的 candleLight 适配器为例，替换序列号和服务组。

```udev
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="1d50", ATTR{idProduct}=="606f", ATTR{serial}=="<适配器序列号>", MODE:="0660", GROUP:="<服务组>", SYMLINK+="piper-can", TAG+="systemd", ENV{SYSTEMD_ALIAS}+="/dev/piper-can", ENV{SYSTEMD_WANTS}+="safetyhoop-piper-gate.service"
```

把规则保存为 `/etc/udev/rules.d/99-safetyhoop-piper-can.rules`。在 `safetyhoop-piper-gate.service` 的 `[Unit]` 设置 `BindsTo=dev-piper\x2dcan.device` 和 `After=dev-piper\x2dcan.device`，在 `[Service]` 设置实际的 `User`、`Group`、`WorkingDirectory` 和上述控制进程命令，传入 `--interface usb:piper-can`。保留同一个控制 Socket 和 SQLite 数据库，并同步 `robot.interface`。

专用适配器在开机枚举和热插拔时由上述 udev 规则启动同一个 systemd 服务。重新加载规则后，分别在重插和重启后用 `readlink -f /dev/piper-can` 和 `systemctl status safetyhoop-piper-gate.service` 核对别名和进程。再用下文的 `--status` 检查 `joint_feedback` 等于 `6`，核对实际 `control_mode`、`teach_status`，并确认 `armed` 为 `false`。启动和状态查询只接收反馈，切换模式仍需收到操作员已确认的接管请求。旧任务不会随重连启动。 [systemd 设备单元文档](https://www.freedesktop.org/software/systemd/man/latest/systemd.device.html)

PiPER 主控和六轴驱动、速度反馈全部消失后，控制进程关闭并重新打开自己的 CAN 接口。失败时以 1、2、4、8 秒间隔重试，控制 Socket 仍提供 `can_state` 和反馈。单轴反馈超时继续撤销运动许可，其他轴仍有反馈时维持 CAN 会话。断链后旧的姿势保持确认和运动许可失效，恢复后由操作员重新确认保持和放行。建议在专用服务的 `[Service]` 中设 `TimeoutStopSec=8s`，避免用户态 USB 驱动退出卡死时阻塞服务重载。若 USB 设备仍可枚举但重开接口持续收不到帧，检查转接器固件和供电。共享且整组供电的集线器无法独立给转接器断电，生产部署宜选用支持内核 SocketCAN 的适配器配置及独立端口。

在支持无缝模式切换的 PiPER 固件上，用 Dashboard 的「保持姿势并锁定」关闭运动权限，再用低速 Move J 保持停机时测得的六轴角度。六轴驱动持续回报使能、机械臂停稳、各关节与目标之差不超过 0.25° 后，网关确认姿势保持。若反馈不足，软件仍锁住新指令，Dashboard 显示保持未确认。现场独立硬件急停继续使用。 [松灵 ROS 保持当前位置实现](https://github.com/agilexrobotics/agx_arm_ros/blob/ros2/src/agx_arm_ctrl/agx_arm_ctrl/agx_arm_ctrl_single_node.py#L1095-L1118)

在 Dashboard 用同一个「保持姿势并锁定」按钮。主控已在 CAN 模式时直接保持实测姿势。腕部已结束录制而主控仍显示示教时，弹窗要求操作员确认允许切换到 CAN。控制器锁住普通运动指令，检查六轴使能、停稳和本机固件 `S-V1.9-0`，以实时关节角度发低速 Move J。主控回报 CAN 模式且保持姿势后，Dashboard 才开放人工审核放行。示教仍在录制、反馈不新鲜或固件不匹配时，控制器保留锁定。

人工审核前确认现场安全、机械臂保持姿势且停稳。审核只签发新的运动许可，机械臂会继续保持到收到新目标。遇到放行失败，点「复核保持状态」重新检查六轴反馈。若这条记录来自旧版固件急停或控制器已重启，需在确保支撑和驱动正常后，重新执行「保持姿势并锁定」生成一条新记录。旧版急停后可能缓降，按厂商流程在现场复位。 [松灵旧版固件急停行为](https://github.com/agilexrobotics/piper_sdk/issues/20)

任务程序在同一上位机操作 `motion.sock`。对 `/motion/epoch` 提交 `{"robot_id":"piper-lab"}` 获取当次放行的 `epoch`。再对 `/motion/joint` 提交 `robot_id`、`epoch`、生成新目标时的 `issued_ns=time.monotonic_ns()`、六个整数 `joints_mdeg` 和整数 `speed_pct`。收到 `409` 时清除上次许可和所有待发目标，等待新的人工操作。旧许可、乱序、重复或超过 250 ms 的目标都会被丢弃。`dispatched` 表示指令已提交 CAN，运动仍以设备反馈为准。

测试脚本默认在本机用 HTTPS 和虚拟 CAN 跑闭环。`--status` 只观察实机，输出六轴使能、姿势保持、运动许可及转发和丢弃计数。

```bash
python -m examples.test_piper_interlock
python -m examples.test_piper_interlock --status "$HOME/safetyhoop-piper/control.sock"
```

`examples.piper_forward_test` 使用原厂 SDK 编码 `Move L`。在 Dashboard 已确认姿势保持后，运行下列命令。脚本连续提交 10 次前移请求并校验全部被拦截。确认驱动就绪、Dashboard 审核放行并核验基座正 X 方向的空间后，在同一命令末尾加 `--execute --step-mm 5`。脚本申请当次许可，仅发送一次低速前移，核对末端位置反馈和实际位移。 [腕部 D405 配置](examples/piper_d405_camera.md) · [前移测试脚本](examples/piper_forward_test.py)

```bash
python -m examples.piper_forward_test \
  --control-socket "$HOME/safetyhoop-piper/control.sock" \
  --motion-socket "$HOME/safetyhoop-piper/motion.sock"
```

如需验收 30 cm 行程，确认从当前姿态到基座 +X 方向的整段空间已清空，再使用 `--execute --travel-mm 300`。脚本每次最多发送 5 mm，连续 20 秒无至少 0.1 mm 的有效前移或单段满 60 秒时停止发送后续指令。主控连续回报到位、六轴停稳且测到有效位移后，脚本按实际位置计算下一段，并核对最终总行程。等待单段完成时，短暂位姿漏帧只会暂停核验。位姿缺失达 0.5 秒、越出轨迹容差或运动许可撤销时，脚本停止发送后续指令。

可用 `--speed-pct 6` 调整 SDK 的 Move L 速度指令。测试范围为 1% 至 6%，默认 3%。速度参数与步长一起通过当前人工放行许可校验，停机保持姿势命令使用独立的速度设置。

普通放行只检查当前锁定及原姿势的新鲜反馈。需要限速前移时，在 Dashboard 的「人工审核放行」窗口勾选「本次前移上限 10 mm/s」。网关在锁定期间准备并核对限速，成功后才提交这次审核。放行后 65 秒内启动前移脚本。脚本自动使用本次 Dashboard 审核的限速。沿基座 +X 前移 20 cm 用 `--execute --travel-mm 200`。若要求脚本在普通放行时也必须核验本次 10 mm/s 上限，加上 `--linear-limit-mm-s 10`，缺少限速授权时脚本会在发送运动指令前退出。旧版 CLI 的 `--prepare-limit` 入口仍可单独使用。新锁定会废止前次测试资格。恢复原限速只在运动权限已关闭、CAN 主控确认停稳时进行，待恢复状态在页面展示。普通放行后硬件可暂时保持较低上限，直到下次锁定并停稳。闸门重启后在 Dashboard 点「复核保持状态」，按原记录的六轴目标和新鲜反馈复核，再人工放行。旧记录如果缺少姿势目标，页面会提示建立新锁定。 [松灵 CAN 末端速度协议](https://github.com/agilexrobotics/piper_sdk/blob/master/CHANGELOG.MD#217-id-0x479-end-effector-speedacceleration-parameter-setting-command)

### PiPER 基座 +X 的只读 IK 预演

感知塔的 `~/safetyhoop-piper-ik` 单独安装了 robotics_1 的 Placo 0.9.25、`teleop/ik_solver.py`、`teleop/safety.py`、responsive 配置及相同的 PiPER URDF。机械臂停稳后，在该目录运行以下命令。将 `can3` 换成本次 PiPER USB-CAN 对应的 SocketCAN 接口。

```bash
cd ~/safetyhoop-piper-ik && ./venv/bin/python piper_ik_preview.py --solver-root . --can-interface can3 --travel-mm 200
```

程序被动采集六轴和末端反馈，比对 CAN 与模型的起始位姿，在模型里保持起始朝向、Y 和 Z，沿基座 +X 求连续关节解。`reached` 表示模型能否覆盖全程，`planned_delta_mm` 给出模型位移。退出码 2 表示未规划到终点。规划过程不发送 CAN 帧。现有 `examples.piper_forward_test` 的执行路径仍为主控 Move L。

预演默认约束起始工具朝向。如果任务只要求末端沿基座 +X 移动，可在同一命令后加 `--position-only` 选择 robotics_1 的位置 IK。`max_orientation_change_deg` 是预演中相对起始朝向的最大变化角。两种预演均使用同一组关节限位；全程碰撞、现场障碍与真机跟踪仍需单独验证。

### PiPER 真机 EEF 前移 30 cm

Dashboard 审核放行后，在感知塔运行 `~/safetyhoop-piper.knt4Xinn/forward_30cm`。入口用 `gripper_base` 作 EEF，在 `base_link` 的 +X 方向规划 300 mm，Y、Z 取起始位置，使用 robotics_1 的位置 IK。控制器从六轴反馈生成整条轨迹，每次只把下一组关节目标发给机械臂。客户端退出后停止请求后续点。锁定时本次许可失效，重新审核只接受新任务。勾选临时限速时沿用原有硬件回读及恢复流程。完成信息给出 CAN 反馈的 EEF 位移。

## 本机回归

```bash
python -m unittest discover -s tests -v
python -m safetyhoop
```

测试需要 Python 3.11+ 和 OpenSSL 命令行，临时签发证书并用回环 TLS 验证通信。默认模拟仍在 HTTP 回环端口启动，使用独立模拟凭据和相同的停机挑战流程。 [复核清单](ACCEPTANCE.md)

### Go2 与 PiPER 共享部署

感知塔的两个机型目录通过各自的 `safetyhoop` 链接读取同一份 `~/safetyhoop-core/current/safetyhoop` 包。发布以工作区 `SafetyHoop_Software/safetyhoop` 为源，先在独立版本目录验收，再切换 `current` 链接。配置、证书、数据库、Socket 和 SDK 依赖留在各机型目录。服务端通用控制入口为 `/interlock/{lock,recheck,release}`；PiPER 兼容旧的 `/interlock/hold/…`。仅启用此能力的机型提供经操作员认证的一次性 `/api/prepare-limit-challenge` 和 `/api/prepare-limit`。运动凭据及动作端点保留在本地运动 Socket。
