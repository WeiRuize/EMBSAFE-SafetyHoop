# 功能复核清单

2026-11-22。34 项自动化测试通过。Go2 与感知塔已完成真实图像及 mTLS 回环联调，本机 Dashboard 已完成 Go2 实车 ROS 锁定、持续非零输入拦截、人工审核及零速后接受新指令的验收。PiPER 已完成官方 SDK 虚拟 CAN 验证。Go2 原厂遥控已观察到能覆盖单次 StopMove，ROS 速度联锁的范围为 `cmd_vel`。

| 功能 | 结论 | 已验证或待验证的内容 |
| --- | --- | --- |
| Go2 适配 | 静止工况实车调用与回执通过 | 厂商适配器通过 `eth1` 连通 Go2 并返回新鲜状态，本机 Dashboard 通过原厂 ROS 服务确认 StopMove 成功。早期 `gmac0` 台架通过原生 DDS 状态及前置 JPEG 读取。 |
| G1-D 适配 | 模拟通过，控制器接入已编写 | 用本地替身验证固定版的双臂命令以及移动版任一路失败的报告。待绑定实际双臂控制器，移动版还须绑定底盘控制器，并分别实测。 |
| AgileX PiPER 适配 | 姿势保持停机、审核放行和 SDK 前移已通过虚拟 CAN 验证 | 固件 `S-V1.9-0` 的旧版固件急停已实测，末端下降约 40 mm。改用姿势保持后，实机保持与 30 cm 前移待重新验收。 |
| RANGER MINI V3 | 独立板 ARM64 构建；离线部署 | 接入专用 CAN 后验收速度、电压、控制模式、零速命令与实际停稳。零速回执只确认本地写入。 |
| 相机和感知 WebSocket | 软件闭环通过 | JPEG 二进制分帧、帧 ID、长度和安全箍接收通过。另以本地视频文件验证 FFmpeg 转 JPEG。真实 USB、RTSP、Go2 内置相机和 RK3588 有线吞吐待测。当前支持每实例至多一路相机。 |
| 安全算法接口 | 软件闭环通过 | 模拟 peer 用真实协议回传带帧 ID 的判定；仅回传判定不会执行停机。真实安全算法仍需独立接入。 |
| Python 接入示例 | 模拟闭环通过 | 独立运行收取三帧 JPEG，第三帧触发模拟 Go2 停机，并通过请求 ID 查询到关联该帧的 `simulated` 回执。 [运行说明](README.md#python-接入示例) |
| 安全箍与操作员停机接口 | 模拟闭环通过 | 验证目标隔离、重复请求去重、回执、掉线后继续执行及重连可查、进程重启后保留未知状态。物理停机需在现场验收。 |
| Dashboard 和 3D 拓扑 | 浏览器验收通过 | 验证设备切换、手动停机确认和取消、模拟入侵、复位、日志筛选、390px 窄屏及 WebGL 上下文丢失后的平面降级和停机操作。 [新版预览](dashboard-preview.png) |
| 通信鉴权与停机授权 | 本机 TLS 集成测试通过 | 拒绝缺失证书、不受信证书、受信但未绑定的证书、错误主机名、错误设备标识、错绑目标和仅监测设备的停机请求。Dashboard 验证操作员凭据和同源。 |
| 停机防重放 | 软件测试通过 | 拒绝重复、过期、跨连接和不匹配请求 ID 的挑战。重连按请求 ID 查询，同一动作使用新挑战重新提交时仅执行一次。 |
| 现场保护和后续权限 | 待实测与扩展 | 独立网关与 RK3588 的有线 mTLS、独立硬件急停、实际停稳和运动联锁待确认。逐操作员角色与分离审计仍可扩展。 |

## Go2 感知塔台架记录

- 感知塔 `192.168.1.108` 使用板载 Python 3.10 和 ROS Humble。网关和安全箍客户端为两个独立进程，mTLS 和 Dashboard HTTPS 通过板内回环连接。初次台架 Go2 原生 DDS 走感知塔有线网口 `gmac0`。
- 发现厂商感知接收服务停止后，经现有感知启动接口开启输出。网关从已经发布的 ROS 2 左相机 JPEG 话题独立旁路取帧。只监测客户端收三帧并回传 `unknown`，Dashboard 状态快照核对到相同帧 ID，停机挑战被拒绝。
- 真实图像经过停机挑战与受理后，隔离的模拟执行器返回 `simulated`，原相机的并行观察订阅在约五秒内收到 50 帧，平均 10.0 Hz。启用前后原相机发布者和控制话题的发布、订阅计数一致。厂商运动适配器在整个测试中为 `DISCONNECTED`。原运动业务实际运行时仍需复测。
- 在本机浏览器打开 Dashboard，确认实时相机和占位判定在线。点击「模拟软件停机」并确认后，页面显示「模拟已停机」，感知塔数据库记录 `dashboard / simulated`。跨源停机请求返回 HTTP 403。 [本机联调说明](DEPLOYMENT.md#本机-dashboard-联调)
- 原厂控制恢复。板上 Go2 流量实际进入 `eth1`，原 `gmac0` 无载波。将专用静态地址与原厂适配器绑定迁到 `eth1`，原运动服务保留原进程。原厂适配器恢复 `CONNECTED` 并订阅现有 `cmd_vel`。
- 实车停机。首次 Dashboard 请求因原厂 ROS 回包超时被记录为 `unknown`。停机子进程改用环回 UDP 后，静止 Go2 的重测请求 `98483ba1-dd88-4309-a321-720791b6bcf0` 在浏览器及数据库显示 `adapter_ack`。网关从受理到回执为 572 毫秒。急停前后原相机和控制话题端点一致，原相机实测分别为 9.99 Hz 和 10.00 Hz，原服务持续运行。 [原厂停机部署](DEPLOYMENT.md#通过原厂-go2-控制服务停机)
- 停机联锁与审核。使用模拟运动控制器验证锁定期间拒绝后续动作，网关重启保留锁定，新停机使旧审核失效，授权放行后接收新指令。本机浏览器确认审核表单和审计日志。真机页面显示「联锁未接入」，放行接口返回 HTTP 409；相机旁路和原厂适配器继续在线。 [控制器接入](DEPLOYMENT.md#运动联锁控制器接入)

### Go2 原厂联锁能力复核

感知塔实装 `robot-sport 0.1.7-1`。Go2 原厂适配器通过 `eth1` 保持 `CONNECTED`。只读 SDK 查询得到运动模式 `mcf`、`silent=false`、Sport 服务 API `1.0.0.1`。此 API 版本用于识别接口，整机固件版本仍须从原厂渠道确认。

已安装适配器的 `safe_stop` 配置为一次 `StopMove`，`emergency_stop` 声明为关节阻尼。公开 SDK 提供遥控输入开关、RPC 租约和 Silent 模式。已核对的接口未给出同时锁定机身遥控与 ROS 运动指令、保留独立急停、锁定跨断线保持并由操作员复位的契约。当前 Go2 上未启用这些模式切换或联锁放行。 [Sport SDK](https://github.com/unitreerobotics/unitree_sdk2_python/blob/master/unitree_sdk2py/go2/sport/sport_client.py) · [RPC 租约](https://github.com/unitreerobotics/unitree_sdk2_python/blob/master/unitree_sdk2py/rpc/lease_client.py) · [MotionSwitcher SDK](https://github.com/unitreerobotics/unitree_sdk2/blob/main/include/unitree/robot/b2/motion_switcher/motion_switcher_client.hpp)

只读复核中，原 `cmd_vel` 发布者及 Go2 订阅者与联调基线一致，原相机旁路测得 9.6 Hz，本机 Dashboard 相机返回 HTTP 200。接入覆盖全部运动入口的机身控制器并核验独立急停后，验收应覆盖两段：锁定期间分别持续输入遥控和 ROS 运动指令，记录车辆持续停稳及原有端点在线；人工审核、摇杆回中后，确认旧命令保持丢弃，只有新的显式指令能使车辆运动。

### 实车型号与固件溯源

用户确认机型为 Go2。历史项目和 LightNav 界面使用 Go2 EDU 标签，后者来自代码固定名称，尚未用这台设备的铭牌或 App 信息确认子型号。感知塔有线直连的 Go2 可达。再次直接查询机身，Sport 服务 API 为 `1.0.0.1`，RobotState 服务 API 为 `1.0.0.2`，运动模式为 `mcf`、`silent=false`。Go2 公开 RobotState 接口提供服务列表和服务控制，未提供整机固件版本查询。历史 `v2.4` 文件与 MetaCam API 一起采集，相机档案的 `1.0.6` 也属于 MetaCam-Air2。需以这台 Go2 的 Unitree Go App 当前固件版本或原厂按设备序列号确认的版本为准。 [RobotState 接口](https://github.com/unitreerobotics/unitree_sdk2/blob/main/include/unitree/robot/go2/robot_state/robot_state_client.hpp) · [Unitree Go 设备和固件信息](https://marketing.unitree.com/go2/docPrivacy.html)

本轮感知塔已重启，原相机和 `cmd_vel` 发布节点仍在，Go2 适配器为 `DISCONNECTED`，相机接收服务为 `STOPPED`。没有重新启动运动或感知服务。恢复联调时需重新采集端点和相机帧率基线。

需宇树按该机子型号及固件确认是否有覆盖机身遥控和 ROS 的持久化运动禁止接口、独立急停输入，以及可授权的锁定状态查询和复位。控制器应保持独立急停优先，复位急停回路后仍需 Dashboard 人工审核，收到摇杆回中和新的运动指令才恢复运动。验收时保留原 ROS 发布与订阅，在控制器执行层拒绝锁定期间的指令。 [宇树技术支持](https://www.unitree.com/contact/)

### Go2 ROS 速度联锁隔离验收

在感知塔上用隔离网络命名空间验证原厂 `adapter_go2` 能将速度订阅重映射到内部话题。使用 ROS Humble 与替身控制器，持续发送 20 条非零速度，锁定期间内部话题输出为 0；放行后持续发送非零速度仍为 0，发送新零速后才转发 5 条新的运动指令。本机浏览器在隔离网关验证了仅 ROS 标识、锁定、审核与审计。 [Go2 控制路径图](ARCHITECTURE.md#go2-遥控和-ros-速度指令)

### Go2 ROS 速度联锁真机验收

生产侧已把感知塔的 `adapter_go2` 速度订阅切换到 `/safetyhoop/go2/cmd_vel_gated`。原 `/GSM20260005/cmd_vel` 和相机发布者的 GID 与切换前一致。原厂手持遥控和独立急停的设备配置保持原样。真机 Dashboard 显示「真机 · 仅联锁 ROS cmd_vel」。

本机 Dashboard 的锁定请求 `b6b4859d-2ee1-46e0-b38f-9302d947ee4e` 获得 `interlock_ack`。实车锁定后，原速度话题上连续 32 条非零试验指令全部被联锁丢弃，内部转发为 0，实车反馈平面速度最大 0.01044 m/s。锁定期间原相机旁路实测 9.81 Hz。

现场操作者确认安全条件并批准该记录。获授权后在 Dashboard 代为提交，审计中记录 `interlock.review` 和 `interlock.released`。放行后、收到新零速前，连续 20 条非零指令仍全部被丢弃。收到新零速后，Go2 原厂适配器进入 `connected_commanding`，8 条新非零速度及最后 8 条零速均通过联锁。测试收尾时 Go2 为 `connected_idle`，平面速度为 0 m/s。 [部署和回滚](DEPLOYMENT.md#go2-ros-速度联锁台架)

网页遥控测试的停机记录 `a05c346b-e53f-4c27-b469-8b4e71c8f7fc` 关住了 ROS 输出，但最初只取得原厂停走应答。更新后等待连续停稳反馈，并从 Dashboard 复核了该条原记录。顶部「人工审核放行」恢复可用，复核过程保持锁定。

## PiPER 迁移验证

使用独立验证脚本，通过 Dashboard HTTPS 和虚拟 CAN 验证停机只下发测得的六轴姿势、六轴使能不足时拒绝确认、持续关节输入无法覆盖锁定、审核后只转发新命令。SDK 前移脚本在锁定时连续 10 次被拒，审核后通过单段 5 mm 和分段 30 cm 验证。旧停机记录和重启均不会自动恢复运动权限。 [PiPER 接入](DEPLOYMENT.md#piper-机械臂接入)

感知塔的 USB-CAN 现按适配器序列号授权和启动。两次系统端口重连均验证了新地址自动授权和服务自动启动，但未恢复六轴报文。现场物理拔插后，USB 地址从 `/dev/bus/usb/004/009` 变为 `/dev/bus/usb/004/010`，`/dev/piper-can`、服务账号权限和六轴反馈均自动恢复。固件报告示教录制已结束，控制模式仍为示教。Dashboard 保持锁定，30 cm 前移未执行。 [热插拔部署](DEPLOYMENT.md#piper-usb-can-热插拔)

「接管 CAN」已通过虚拟 CAN 闭环验证。普通停机凭据无法用于接管。示教录制中或固件版本不匹配时，接管不会发送运动帧。接管成功后先保持刚测得的六轴角度，仍需人工审核才接受新指令。真机接管待操作员现场确认后验收。

运行自动化复核：

```bash
python -m unittest discover -s tests -v
```

[架构与协议](ARCHITECTURE.md) · [通信与控制安全设计](SECURITY_DESIGN.md) · [真机部署](DEPLOYMENT.md)

## 独立 RK3588 与 PiPER 接入 · 2026-11-23

- `192.168.1.112` 已通过既有 SSH 主机公钥核对为独立 RK3588。PiPER 跨板 mTLS 客户端、HTTPS 入口、DNS-SD 公告均已启用开机自启。工作站发现 `rk3588.local:8893` 对应 `192.168.1.112`。未认证访问返回 HTTP 401。
- 使用原操作员身份在新入口读取真实 Dashboard，连续收到 `PIPER-WRIST-D405` 序号 137–140，心跳年龄 250–940 ms，JPEG 接口返回 94,233 字节，占位判定引擎为 `readonly-placeholder`。网关与本地 Dashboard 使用同一数据库。
- PiPER 联锁服务在原急停记录下重启。重启后有六轴和夹爪反馈、运动许可关闭，现场仍报模式 2，当前保持姿势未经新反馈确认。`robotics_1` 的原遥操驱动 `connect()` 经受限 SSH 明确收到「运动锁定」。未代为放行，未发实车动作。
- 自动化覆盖首次接入、审核后重插、带锁重启、断线期间网关急停、旧版已审核记录迁移、旧关节与夹爪指令拒绝，以及两个 Dashboard 入口共享同一 mTLS 会话。首次自动放行只发放软件许可，不产生 CAN 动作。
- Go2 现场未连接。只读客户端已自启并握手，保留原厂受控速度订阅。实体断电冷启动、物理插拔、PiPER 人工放行后的 PICO 实动以及 Go2 实车路由待现场窗口验收。
