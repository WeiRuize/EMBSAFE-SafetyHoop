# 安全箍控制网关架构

## Go2 与 PiPER 现网架构

每台机器人对应一个网关实例。感知塔（192.168.1.108）保有现场控制接口和唯一的审核数据库。独立 RK3588（192.168.1.112）运行 PiPER 安全箍客户端、可发现的 HTTPS Dashboard 入口。图中实线表示接入联锁的指令或管理数据，虚线表示能直接驱动机器人的入口。

```mermaid
flowchart TB
  subgraph Shared["感知与人工审核"]
    C["Go2 机身前相机 / PiPER 腕部 D405"] -->|"只读采集"| GW["对应机器人的网关 · 状态与 SQLite 审计"]
    GW -->|"mTLS · 相机帧"| H["PiPER 独立 RK3588 / Go2 感知塔客户端 · 占位算法"]
    H -->|"mTLS · 心跳、判定"| GW
    GW -->|"画面、判定、停机回执"| UI["独立 RK3588 的 HTTPS 入口 / 原本地 Dashboard"]
    UI -->|"锁定、人工审核放行"| GW
  end
  subgraph Dog["Go2 · ROS 速度转发层"]
    V["网页遥控 / 导航 / 模型"] -->|"原 cmd_vel"| G["Go2 速度联锁"]
    G -->|"联锁后速度话题"| A["adapter_go2"]
    A --> B["Go2 机身控制器"]
    R["原厂手持遥控"] -.-> B
  end
  subgraph Arm["PiPER · CAN 写入前"]
    F["前移脚本 / 已接入的任务"] -->|"motion.sock"| P["PiPER 运动联锁"]
    P -->|"USB-CAN"| M["PiPER 主控"]
    T["robotics_1 PICO 关节与夹爪"] -->|"专用 SSH 身份 → motion.sock"| P
    X["其他直写 CAN 的程序"] -.-> M
  end
  GW -->|"锁定 / 放行"| G
  GW -->|"control.sock · 保持姿势 / 放行"| P
```

| 控制来源 | 实际覆盖范围 |
| --- | --- |
| Go2 的 ROS 网页遥控、导航、PICO 或模型 | 只要速度指令经过原 `/GSM20260005/cmd_vel` 和受控适配器，就受同一联锁约束。人工放行后先收一条新零速，再接受新运动指令。机身遥控和直达原厂 SDK / DDS 的输入在范围外。 |
| PiPER 前移脚本、其他运动任务 | 通过 `motion.sock` 提交的运动指令受控。锁定使驱动保持当前姿势，同时撤销本轮运动许可。人工放行会签发新许可，持旧许可的命令不能续跑。 |
| PiPER 的 PICO、ROS 驱动或模型 | 已将 `robotics_1` 的 PICO 主程序共享驱动接到 `motion.sock`，关节、夹爪均使用本次许可。已发送过夹爪目标时，锁定会取当前开度并验证保持。其他 ROS 节点或模型需使用受控入口，直接写 CAN 的程序不在覆盖范围。 |

独立硬件急停保留在设备侧。两台目标的安全箍证书绑定均配置为 `allow_stop=false`。当前算法占位，PiPER 客户端上传心跳和判定，人工通过 Dashboard 发起软件锁定。安全箍心跳丢失会产生离线告警，当前策略不会据此自动停机。

### 启动与即插即用边界

2026-11-23 现场接入 PiPER。Go2 网线未接，整机冷启动与物理拔插按现场安排延期。

| 位置 | 自启单元及职责 | 本次验收 |
| --- | --- | --- |
| 独立板 `192.168.1.112` | PiPER mTLS 客户端、HTTPS Dashboard 入口、Avahi 服务公告，均已启用自启 | 其他工作站经 DNS-SD 发现 `rk3588.local:8893`。带证书校验的真实 Dashboard 返回连续腕部帧、占位算法结果和控制心跳。 |
| 感知塔 · PiPER | 网关、D405 发布自启，CAN 联锁由登记的 USB-CAN 触发；原同机只读客户端已停用 | 联锁服务重启后保留现场原急停，六轴和夹爪反馈可读，PICO 原驱动连接被拒。原本地 Dashboard 和独立板访问的是同一网关。 |
| 感知塔 · Go2 | 网关、ROS 速度联锁、只读 mTLS 客户端均已启用自启 | 客户端双链路握手成功。现场 `eth1` 无载波，原厂报告没有运行中的运动适配器；保留原 remap，等实车接回再核验路由。 |

PiPER 在无未解除停机、网关可核对记录、反馈健康且控制模式就绪时自动签发新运动许可，插入本身没有运动输出。锁定后的重插、进程重启以及 CAN 不在线期间的 Dashboard 停机都不能解除锁定。旧版本的记录须有同一代、同一请求的审核成功审计，才会被识别为已放行。

独立板一体部署包已实现已登记硬件自动匹配。网关常驻接收离线停机，选择器仅为匹配的硬件启动对应联锁。感知塔现有双板部署的现场切换和物理插拔仍待验收。

[独立板登记、跨板部署和插拔验收](deploy/RK3588.md)

### 感知塔原厂软件可借鉴的机制

依据为本台感知塔此前留存的 systemd、ROS 包目录、启动命令和 HTTP 回包。2026-11-24 从本机和独立板均未能连回感知塔，因此当前运行版本及 `gshub-provisiond` 的内部协议仍待核实。下表描述同机原厂服务的分工，服务之间的调用关系仅列已观测部分。

| 原厂实现证据 | 安全箍已有基础 | 建议改进与验收方式 |
| --- | --- | --- |
| `robot-sport.service` 启动 ROS 2 的 `robot_switch_server`。现场安装了 `robot_adapter_interfaces` 和 `adapter_go2`、`adapter_g1d`、`adapter_fake` 等包。 | Go2 和 PiPER 已有各自的联锁进程，共用 `ControlProfile`。 | 将每个机型支持的动作、受控入口与停稳证据放入同一份能力描述，由网关下发给页面。新增 G1-D 时可先复用已有适配包做只读探测，再分别验收双臂和底盘。模拟与真机适配器跑相同的锁定、重连和旧指令拒绝测试。 |
| 原厂 `/status` 回报活动适配器、连接状态、忙闲和最近错误，`/system_info` 提供运动和反馈时效信息。 | Go2 已用原厂新鲜速度反馈核实停稳；PiPER 有六轴反馈、保持确认和许可状态。 | 优先统一只读诊断。分别显示预期与实际适配器、运动入口是否受控、反馈更新时间及最近故障。从 Dashboard 能区分“网关在线、适配器未连接”“J3 反馈过期”和“已锁定、待审核”。 |
| 现场分别运行 `data_receive.service` 和 `webrtc_publisher.service`。既有 ROS 相机话题允许安全箍并行收帧。 | 已支持旁路取帧、独立 D405 发布和多路相机展示。 | 换机型时先映射已有相机流。同一物理相机由一个采集服务打开，其他消费者复用输出。验收时断开预览，分别检查原订阅、算法收帧和联锁状态。 |

现场也观测到独立运行的 `gshub-provisiond.service`。它是否负责设备身份绑定、热插拔策略或自动选型，需要核查其单元、配置和接口。安全箍已有 systemd、udev 和 DNS-SD；设备恢复连接后，既有锁定仍由本机联锁进程和审核记录决定。

## 部署与分工

- **机器人侧网关**使用 Python 和 aiohttp 承载协议、状态、审计和浏览器页面。相机源从 Go2 SDK、V4L2、RTSP 或已有 ROS 2 JPEG 发布取得帧。SDK 停机调用在有超时的子进程中执行，Dashboard 与安全箍使用同一个停机协调器。
- **安全箍侧**接收感知、运行算法并独立回传结果。算法按照自己的判断决定是否另发停机请求。网关接收结构化判定并展示，判定模块与机器人 SDK 无直接依赖。
- **Dashboard** 使用 React + TypeScript，在开发机构建为本地静态文件，由 aiohttp 提供页面。页面从网关接收链路、算法结果和停机回执的状态快照，并从相机接口获取画面。Three.js 展示逻辑链路和回执状态，WebGL 不可用时保留平面示意和完整控制功能。 [Three.js 线框示例](https://threejs.org/examples/?q=wire) · [Foxglove 图像面板](https://docs.foxglove.dev/docs/visualization/panels/image) · [诊断面板](https://docs.foxglove.dev/docs/visualization/panels/diagnostics) · [日志面板](https://docs.foxglove.dev/docs/visualization/panels/log)
- **独立硬件急停**负责网络、主机或程序失效时的现场停机。网关的在线、接收、驱动应答和设备应答均为联调状态。现场停机功能需结合实际设备额定接口、制动行为和风险评估。 [ISO 13850](https://www.iso.org/standard/59970.html)

真机按一个网关实例到一个目标机器人部署。安全箍连接光靠 IP 可达性不足以区分 DDS 和普通 TCP，Go2 SDK 需要绑定能直连机器人 DDS 网络的网卡。SocketCAN 由网关所在 Linux 主机提供。模拟模式同时注册四个设备并共享一路场景相机。

网关的共享停机接口由设备适配器声明可选能力。只有配置了独立控制 Socket 的 PiPER 声明 `motion_capabilities.takeover`，由 Dashboard 操作员显式确认后触发。PiPER 服务通过真实 CAN 反馈确定模式、使能和六轴状态，启动和状态查询只接收反馈。运动联锁覆盖经过它的任务，其他上位机的直接 CAN 路径需要设备侧控制仲裁才能一并锁住。 [PiPER 接线与开机条件](DEPLOYMENT.md#piper-机械臂接入)

## Go2 遥控和 ROS 速度指令

```mermaid
flowchart LR
  Remote["宇树原厂遥控器"] --> Body["Go2 机身运动控制器"]
  subgraph Tower["RK3588 感知塔"]
    Pub["现有 ROS 发布者"] --> Topic["现有 cmd_vel"]
    Topic --> Gate["ROS 速度联锁"]
    Gate --> Internal["联锁后的内部速度话题"]
    Internal --> Adapter["原厂 adapter_go2"]
    Camera["Go2 机身前置相机"] --> View["SDK 只读采集"]
    GW["安全箍网关与停机审计"] -->|"锁定 / 经审核放行"| Gate
    Gate -->|"请求停走 / 查询反馈"| Adapter
  end
  Adapter -->|"Unitree SDK"| Body
  EStop["独立急停回路"] --> Body
  Dashboard["本地 Dashboard"] --> GW
  View --> Dashboard
```

本台 Go2 已启用 ROS 速度联锁，原厂适配器的速度订阅重映射到内部话题。默认接法中的原厂适配器直接订阅 `cmd_vel`，Dashboard 可请求一次 `StopMove`。现有速度发布者、其他订阅者和相机入口继续使用原话题。联锁在感知塔的 ROS 速度转发层丢弃指令，机身原厂遥控与独立急停走各自的控制路径。

## 安全箍 WebSocket v1

真机安全箍连接默认端口 8766 上的 `/ws/hoop/control`，收到 `hello.ok` 后连接同一端口的 `/ws/hoop/perception`。两个握手都使用 TLS 1.3 双向证书，并校验同一个已注册的证书指纹和 `peer_id`。模拟对端在回环使用独立 Bearer 凭据。每条链路只容纳一个会话。控制端每秒发一次 `heartbeat`，超过四秒无心跳时网关关闭两条链路并记录告警。安全箍断开后应重连控制、再重连感知。链路断开只更新链路和判定状态，独立硬件回路承担掉线停机。 [真机部署](DEPLOYMENT.md)

所有 JSON 消息包含整数 `v: 1` 和字符串 `type`。设备 ID、会话 ID、帧 ID、请求 ID 长度为 1–96，首字符为 ASCII 字母或数字，其余可包含 ASCII 字母、数字、`_.:-`。

| 通道与方向 | 消息 | 字段与含义 |
| --- | --- | --- |
| 两条 · 安全箍发出 | `hello` | `peer_id` |
| 两条 · 网关回传 | `hello.ok` | `robot_ids`、`heartbeat_seconds`、`simulated`、`stop_allowed` |
| 控制 · 安全箍发出 | `heartbeat` | 无额外字段 |
| 控制 · 网关回传 | `heartbeat.ok` | `gateway_ms`，Unix 毫秒 |
| 控制 · 安全箍发出 | `algorithm.result` | `robot_id`、`frame_id`、`engine`、`reason`、`level`。级别取 `clear`、`warn`、`stop` 或 `unknown` |
| 控制 · 安全箍发出 | `stop.challenge` | `request_id`、`robot_id`。证书身份必须获准对该目标停机 |
| 控制 · 网关回传 | `stop.challenge.ok` | `request_id`、`robot_id`、一次性 `nonce`、`expires_in_ms` |
| 控制 · 安全箍发出 | `stop.request` | `request_id`、`robot_id`、`nonce`、`reason`。可选 `frame_id` 用于日志关联 |
| 控制 · 网关回传 | `stop.accepted` | `request_id`、`robot_id`、当前 `state` |
| 控制 · 网关回传 | `stop.result` | 请求字段、`source`、`state`、`detail`、`requested_ms`、`updated_ms`、`active` |
| 控制 · 安全箍发出 | `stop.get` | `request_id`，查询本 peer 的结果，网关返回 `stop.result` |
| 控制 · 网关回传 | `error` | `request_id` 可空，`code` 为 `invalid` 或 `forbidden`，`error` 描述错误 |
| 感知 · 网关发出 | 二进制 `perception.frame` | 4 字节大端无符号 JSON 长度、UTF-8 JSON、JPEG 原始字节 |

感知包 JSON 头包含 `frame_id`、`seq`、`sensor_id`、`robot_id`、`gateway_rx_ms`、`encoding: "jpeg"`、`bytes` 和 `simulated`。模拟共享相机的 `robot_id` 为 null，真实相机关联目标设备。帧 ID 由启动时生成的流 ID 与帧序号组成。`gateway_rx_ms` 表示网关取得帧的时间，端到端物理延迟需独立测量。

网关保持最新画面，慢消费者可能跳过中间帧。JPEG 上限 1 MiB。超过两秒无新帧后停止显示和转发旧画面。算法结果关联最近接收的帧，迟到的旧帧结果不会覆盖更新的结果。Dashboard 在心跳、图像或判定过期时显示断开或过期。停机请求始终独立校验目标设备和请求 ID，即使相机中断也可发送。

```json
{"v":1,"type":"hello","peer_id":"hoop-rk3588"}
{"v":1,"type":"algorithm.result","robot_id":"go2-lab","frame_id":"stream:42","level":"stop","engine":"safety-model","reason":"人员进入作业区"}
{"v":1,"type":"stop.challenge","request_id":"3b786c9d-6b26-4fb2-8c88-94d8776c9584","robot_id":"go2-lab"}
{"v":1,"type":"stop.request","request_id":"3b786c9d-6b26-4fb2-8c88-94d8776c9584","robot_id":"go2-lab","nonce":"REPLACE_WITH_RETURNED_NONCE","frame_id":"stream:42","reason":"人员进入作业区"}
```

其中 `stream:42` 应替换为收到的真实帧 ID。`nonce` 须使用网关为该请求签发的值，五秒内仅可提交一次，并且只能在签发挑战的控制连接使用。超过有效期或更换连接后须重新申请；同一停机动作仍复用原请求 ID。Dashboard 先同源 `POST /api/stop-challenge`，传 `robot_id` 和 `request_id`，再用返回的 `nonce` 提交同源 `POST /api/stop`。Dashboard 通过 `/ws/dashboard` 接收快照，通过 `/api/frame.jpg` 请求当前预览帧。

## 停机结果与现场边界

| 状态 | 含义 |
| --- | --- |
| `pending` | 请求写入审计，等待适配器响应 |
| `dispatched` | 本地停机接口调用返回，等待设备反馈 |
| `sdk_ack` | Go2 SDK 返回成功，等待运动核验 |
| `adapter_ack` | Go2 原厂 ROS 适配器确认 StopMove 成功，等待运动核验 |
| `interlock_ack` | 运动控制器确认停稳及指定范围的运动锁定 |
| `device_ack` | PiPER 反馈进入急停模式，等待运动核验 |
| `simulated` | 模拟执行器进入停机状态 |
| `failed` | 适配器明确报告错误或未能加载 |
| `unknown` | 执行超时、回执不明确或网关曾中断 |

请求先通过授权及一次性挑战检查，再写入 SQLite 并执行。安全箍可用 `stop.get` 查询同一身份与目标的原请求；同一 ID 和内容使用新挑战再次提交时返回原记录。同一设备一次只执行一个请求。断线不取消已受理的调用。网关重启时把未完成记录标成 `unknown`，保留审计记录，不自动重发或恢复运动。执行回执和涉及帧的判定事件记录帧 ID，停机事件同时记录请求 ID。

### 停机锁定与人工审核

停机请求关联持久化锁定记录。运动控制器确认联锁范围内的输入已被阻断且实车停稳后，Dashboard 才开放人工审核。审核要求同源的登录操作员提交现场确认与原因，通过专用一次性挑战绑定设备和当前停机请求。安全箍协议只具备停机权限。每次提交及结果关联原停机请求写入审计。当前部署的审核身份为现有 `operator` 账号。

本台 Go2 的真机 Dashboard 显示「仅联锁 ROS cmd_vel」。原厂 `StopMove` 支持单次软件停走，机身遥控器持续输入可以再次驱动 Go2。覆盖手持遥控的整机联锁需要能约束全部运动入口的机身控制器。 [运动控制器接入契约](DEPLOYMENT.md#运动联锁控制器接入)
