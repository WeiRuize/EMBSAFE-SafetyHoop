// English display strings. Protocol values, IDs and operator notes retain their original values.
const messages: Record<string, string> = {
  "安全算法": "Safety algorithms",
  "管理算法文件，为不同机器人选择安全算法。": "Manage algorithm files and select an algorithm for each robot.",
  "执行接口待接入": "Execution not connected",
  "当前算法配置": "Current algorithm configuration",
  "当前机器人": "Current robot",
  "已选择算法": "Selected algorithm",
  "未选择": "None selected",
  "仅保存配置，不改变当前联锁与停机行为。": "Configuration only. Existing interlocks and stop behavior are unchanged.",
  "清除选择": "Clear selection",
  "算法库": "Algorithm library",
  "选择仅对当前机器人保存": "Selections are saved per robot",
  "正在加载算法库": "Loading algorithms",
  "上传第一个安全算法": "Upload your first safety algorithm",
  "上传算法文件后，即可为当前机器人保存选择。": "Upload an artifact, then select it for the current robot.",
  "上传者": "Uploaded by",
  "已选择": "Selected",
  "选择此算法": "Select algorithm",
  "不适用当前机型": "Incompatible model",
  "上传算法": "Upload algorithm",
  "文件与配置持久化保存": "Files and configuration are stored persistently",
  "点击选择或拖入算法文件": "Choose a file or drag it here",
  "最大 20 MB": "Up to 20 MB",
  "算法文件": "Algorithm file",
  "算法名称": "Algorithm name",
  "例如：人体接近检测": "e.g. Human proximity detection",
  "版本": "Version",
  "适用机型": "Compatible model",
  "全部机型": "All models",
  "处理中": "Processing",
  "上传至算法库": "Upload to library",
  "上传仅存档；不会执行代码、加载模型或解压文件。": "Artifacts are stored only. Code is not executed, models are not loaded, and archives are not extracted.",
  "当前入口只读": "This entry is read-only",
  "算法列表加载失败，请刷新后重试": "Could not load algorithms. Refresh to retry.",
  "请选择非空的 .py、.onnx 或 .zip 文件，最大 20 MB": "Choose a non-empty .py, .onnx or .zip file, up to 20 MB.",
  "请先选择算法文件": "Choose an algorithm file first.",
  "上传失败，请重试": "Upload failed. Please retry.",
  "算法已上传，请在算法库中选择": "Uploaded. Select the algorithm from the library.",
  "选择已保存，尚未接入算法执行": "Selection saved. Algorithm execution is not connected.",
  "已清除算法选择": "Selection cleared.",
  "选择保存失败": "Could not save selection.",
  "请填写有效的算法名称、版本和适用机型": "Enter a valid algorithm name, version and model.",
  "请选择 .py、.onnx 或 .zip 文件": "Choose a .py, .onnx or .zip file.",
  "适用机型无效": "Invalid robot model.",
  "文件不能超过 20 MB": "Files must not exceed 20 MB.",
  "不能上传空文件": "Empty files are not allowed.",
  "算法选择格式无效": "Invalid selection format.",
  "目标机器人不存在": "Robot not found.",
  "算法不存在": "Algorithm not found.",
  "算法不适用于当前机型": "Algorithm is not compatible with this model.",
  "等待设备信息": "Waiting for device information",

  个人信息: "Profile",
  账户设置: "Account settings",
  基本资料: "Personal details",
  修改密码: "Change password",
  登录账号: "Username",
  显示名称: "Display name",
  邮箱: "Email",
  所属组织: "Organization",
  创建时间: "Created",
  最近登录: "Last sign-in",
  当前密码: "Current password",
  新密码: "New password",
  确认新密码: "Confirm new password",
  退出登录: "Sign out",
  保存中: "Saving",
  保存修改: "Save changes",
  关闭: "Close",
  两次输入的新密码不一致: "New passwords do not match",
  个人资料已保存: "Profile saved",
  "密码已更新，其他登录会话已退出":
    "Password updated. Other sessions have been signed out.",
  "退出失败，请重试": "Could not sign out. Please try again.",
  "新密码须为 12 至 128 个字符":
    "Use 12\u2013128 characters for your new password",
  当前密码不正确或暂时无法验证:
    "Current password is incorrect or temporarily locked",
  个人资料格式无效: "Invalid profile details",
  请填写显示名称: "Enter a display name",
  邮箱格式无效: "Invalid email address",

  日志来源: "Log source",
  本机型模拟日志: "Model simulation log",
  实机历史日志: "Hardware audit history",
  当前未接入该机型的历史数据库:
    "No historical database connected for this model",
  机型预览: "Model preview",
  机器人机型: "Robot models",
  切换机型: "Switch model",
  "此机型未接入当前公网入口，暂无实时状态和相机画面。":
    "This model is not connected to this public viewer. Live status and camera feeds are unavailable.",
  机械臂: "Robotic arm",
  占位算法触发模拟停机: "The placeholder algorithm triggered a simulated stop",
  占位算法未触发停机: "The placeholder algorithm did not trigger a stop",
  "Go2 联调占位，尚无算法判定": "Go2 integration placeholder. No decision yet.",
  "算法占位，尚无安全判定": "Algorithm placeholder. No safety decision yet.",
  "SDK 调用异常": "SDK call failed",
  "SDK 无法加载": "Could not load SDK",
  相机源中断: "Camera source disconnected",
  相机数据流就绪: "Camera stream ready",
  实时链路拓扑: "Live control topology",
  控制链路拓扑: "Control topology",
  感知通道: "Perception",
  帧传输中: "Streaming",
  帧已采集: "Frame captured",
  无新鲜帧: "No recent frames",
  安全箍: "Safety hoop",
  控制在线: "Control online",
  控制离线: "Control offline",
  状态未知: "Status unknown",
  安全控制: "Safety controls",
  "等待新鲜输入及判定结果。": "Waiting for fresh input and a new decision.",
  "收到结果后显示判定依据。": "The decision reason will appear here.",
  停机执行: "Stop receipt",
  连接中断: "Disconnected",
  等待停机请求: "Awaiting a stop request",
  联锁状态连接中断: "Interlock connection lost",
  控制台: "Console",
  "· 帧 #": "· Frame #",
  底盘反馈: "Chassis feedback",
  "纵向 / 横向速度": "Forward / lateral speed",
  "角速度 / 转向角": "Yaw rate / steering angle",
  "电池 / 故障码": "Battery / fault code",
  "控制模式 / 车辆状态码": "Control mode / vehicle status code",
  "等待登记 CAN 接口": "Awaiting CAN interface registration",
  等待底盘反馈: "Awaiting chassis feedback",
  反馈程序不可用: "Feedback service unavailable",
  判定详情: "Decision details",
  算法来源: "Algorithm",
  关联输入帧: "Input frame",
  结果接收时间: "Received at",
  安全箍链路: "Safety hoop link",
  双链路在线: "Both links online",
  离线: "Offline",
  心跳: "Heartbeat",
  等待心跳: "Awaiting heartbeat",
  严重: "Critical",
  警告: "Warning",
  信息: "Info",
  运行日志: "Event log",
  "链路变化、算法告警及停机回执":
    "Link changes, safety alerts and stop receipts",
  日志级别: "Log severity",
  全部级别: "All levels",
  时间: "Time",
  级别: "Level",
  设备: "Device",
  事件: "Event",
  网关: "Gateway",
  当前筛选下没有日志: "No events match this filter",
  登记硬件已匹配: "Registered hardware matched",
  等待登记硬件接入: "Awaiting registered hardware",
  多个设备匹配同一登记: "Multiple devices match this registration",
  硬件身份不匹配: "Hardware identity mismatch",
  硬件探测失败: "Hardware probe failed",
  等待硬件探测: "Awaiting hardware detection",
  模拟模式: "Simulation",
  "实机画面 · 模拟停机": "Live video · simulated stop",
  "真机 · 仅联锁 ROS cmd_vel": "Live · ROS cmd_vel interlock only",
  "真机 · PiPER 关节与夹爪联锁": "Live · PiPER joint and gripper interlock",
  真机模式: "Live hardware",
  展开导航: "Expand navigation",
  收起导航: "Collapse navigation",
  监控设备: "Monitored devices",
  选择机器人: "Select robot",
  工作区导航: "Workspace navigation",
  设备总览: "Device overview",
  感知画面: "Camera feeds",
  安全箍网关: "Safety Hoop Gateway",
  "控制协议 v1": "Control protocol v1",
  运行监控: "Monitoring",
  远程只读: "Remote · read only",
  控制台在线: "Console online",
  网关连接中: "Connecting to gateway",
  "设备 ID": "Device ID",
  等待网关连接: "Waiting for gateway",
  当前网关未报告硬件绑定: "Hardware binding not reported",
  链路拓扑: "Control topology",
  软件停机需配合独立硬件急停回路:
    "Use software stops alongside an independent hardware E-stop.",
  画面: " feed",
  模拟: "Simulated",
  实时: "Live",
  中断: "Interrupted",
  等待: "Waiting",
  画面暂不可用: "Feed unavailable",
  正在加载画面: "Loading feed",
  画面连接中断: "Camera disconnected",
  等待相机帧: "Waiting for camera frames",
  算法输入: "Algorithm input",
  监看: "Monitor",
  "算法输入 ·": "Algorithm input ·",
  设备相机: "Device cameras",
  路在线: "online",
  暂无相机: "No cameras",
  暂无相机配置: "No cameras configured",
  "帧 #": "Frame #",
  "帧 —": "Frame —",
  "已发送 #": "Sent #",
  待转发: "Awaiting transfer",
  模拟软件停机: "Simulate stop",
  "锁定 ROS 运动": "Lock ROS motion",
  保持姿势并锁定: "Hold pose and lock",
  软件停走: "Stop motion",
  软件急停: "Software E-stop",
  "已请求接管 CAN，等待保持姿势回执":
    "CAN takeover requested. Awaiting pose-hold confirmation.",
  "网关已受理，等待执行回执":
    "Request accepted. Awaiting the controller receipt.",
  模拟场景已提交: "Simulation scenario submitted",
  "已确认停稳，可人工审核放行":
    "Standstill confirmed. Ready for release review.",
  "审核已放行，等待新的操作指令": "Release approved. Awaiting a new command.",
  请求失败: "Request failed",
  待机: "Standby",
  "CAN 控制": "CAN control",
  "示教已结束，等待确认接管 CAN":
    "Teaching ended. Awaiting CAN takeover approval.",
  示教中: "Teaching",
  等待反馈: "Awaiting feedback",
  人工审核放行: "Review release",
  复核保持状态: "Verify pose hold",
  复核停稳: "Verify standstill",
  模拟入侵: "Simulate intrusion",
  "主控模式 ·": "Controller mode ·",
  "复核会检查六轴使能和停稳。若当前记录来自旧版急停，需现场恢复后重新保持姿势。":
    "Verification checks that all six axes are enabled and stationary. For a legacy stop, reset on site and hold the pose again.",
  "确认实车停稳后，复核当前锁定。":
    "Confirm the robot has stopped, then verify the current lock.",
  "接管 CAN 并保持姿势": "Take CAN control and hold pose",
  发送软件停机: "Request software stop",
  目标设备: "Target device",
  "。放行后由操作员重新发出新的运动指令。":
    ". After release, the operator must issue a new motion command.",
  "先发送新的 ROS 零速指令，再发出新的运动指令。":
    "Send a new zero-velocity ROS command before issuing a new motion command.",
  "审核通过后机械臂继续保持当前位置，控制程序获取新的运动许可后才能发送新指令。":
    "After approval, the arm holds its position. The controller needs a new motion permit before it can send new commands.",
  "本次前移上限 10 mm/s": "Limit this forward move to 10 mm/s",
  审核原因: "Reason for release",
  "已确认现场安全、机械臂保持姿势且停稳":
    "I confirmed the area is safe and the arm is stationary and holding its pose.",
  "已确认现场安全、设备停稳、遥控器回中":
    "I confirmed the area is safe, the robot has stopped and the remote is centered.",
  "我已结束示教录制，确认机械臂已停稳、工作区内无人，且独立急停可用。":
    "I ended teaching and confirmed the arm is stationary, the workspace is clear and the independent E-stop is available.",
  取消: "Cancel",
  确认放行: "Approve release",
  确认接管: "Confirm takeover",
  确认停机: "Confirm stop",
  执行中: "In progress",
  已调用驱动: "Sent to driver",
  "SDK 已应答": "SDK acknowledged",
  设备已应答: "Device acknowledged",
  停走命令已应答: "Stop command acknowledged",
  停稳与联锁已确认: "Standstill and interlock confirmed",
  模拟已停机: "Simulated stop",
  调用失败: "Driver call failed",
  结果未知: "Outcome unknown",
  "联锁未接入 · 当前仅支持软件停走":
    "No interlock connected. Software stop only.",
  尚未触发停机锁定: "No active stop lock",
  正在确认停稳与运动锁定: "Verifying standstill and motion lock",
  "运动已锁定 · 待人工审核": "Motion locked · awaiting review",
  "运动锁定未确认 · 请现场处置": "Motion lock unconfirmed. Check on site.",
  正在等待控制器确认放行: "Awaiting controller release confirmation",
  "放行结果未知 · 请现场核验": "Release outcome unknown. Verify on site.",
  监测未告警: "No active alert",
  风险告警: "Risk alert",
  停机级告警: "Stop-level alert",
  判定未知: "Decision unknown",
  等待算法回传: "Awaiting decision",
  结果已过期: "Decision expired",
  本次前移限速已准备: "Forward speed limit ready",
  "原限速待恢复，普通审核放行仍可用":
    "Previous speed limit pending restoration. Standard release review is available.",
  "PiPER CAN 反馈中断，系统正在自动重连。运动许可已关闭。":
    "PiPER CAN feedback lost. Reconnecting automatically. Motion permission is disabled.",
  "此记录缺少原保持姿势。请点「保持姿势并锁定」，按当前姿势建立新记录。":
    "The original hold pose is missing. Select “Hold pose and lock” to record the current pose.",
  "请点「复核保持状态」核对本次记录的原姿势。":
    "Select “Verify pose hold” to check the recorded pose.",
  "当前未核验姿势保持。检查现场后可重新执行「保持姿势并锁定」。":
    "Pose hold is unverified. Check the site, then select “Hold pose and lock” again.",
  "PiPER 主控拒绝了目标姿态（0x04）。请按原厂流程检查目标和限位。":
    "PiPER rejected the target pose (0x04). Check the target and limits using the manufacturer's procedure.",
  "当前是示教模式。切到可控模式、六轴反馈就绪后会自动放行。":
    "Teaching mode is active. Motion permission returns in a controllable mode once all six axes report ready.",
  "请先在腕部结束示教，再使用「保持姿势并锁定」。":
    "End teaching at the wrist before selecting “Hold pose and lock”.",
  "示教已结束。「保持姿势并锁定」会请你确认切换到 CAN 控制。":
    "Teaching ended. “Hold pose and lock” will ask you to confirm switching to CAN control.",
  联锁控制器反馈中断: "Interlock controller feedback lost",
  "ROS 运动指令通道未就绪": "ROS motion channel not ready",
  "CAN 正在重连 · 运动许可关闭":
    "Reconnecting CAN · motion permission disabled",
  "已审核 · 等待新零速指令": "Approved · awaiting a new zero-velocity command",
  "ROS 运动许可已关闭": "ROS motion permission disabled",
  "ROS 运动许可已开启": "ROS motion permission enabled",
  "ROS cmd_vel 已锁定 · 待人工审核": "ROS cmd_vel locked · awaiting review",
  正在锁定运动指令并确认姿势保持: "Locking motion and verifying pose hold",
  "已放行 · 可接收新指令": "Released · ready for new commands",
  "无急停锁定 · 等待运动条件就绪": "No stop lock · awaiting motion readiness",
  "CAN 反馈未确认": "CAN feedback unconfirmed",
  "ROS 停机已锁定": "ROS stop interlock engaged",
  "PiPER 当前保持未确认": "PiPER pose hold unconfirmed",
  "PiPER 姿势保持已确认": "PiPER pose hold confirmed",
  "PiPER 旧版停机记录": "Legacy PiPER stop record",
  无停机记录: "No stop recorded",
  四足机器人: "Quadruped",
  双臂机器人: "Dual-arm robot",
  六轴机械臂: "Six-axis arm",
  四轮独立转向底盘: "Four-wheel steering chassis",
  "Unitree RobotSkills · 本地控制器": "Unitree RobotSkills · local controller",
  "Go2 原厂适配器 · ROS 2": "Go2 vendor adapter · ROS 2",
  "PiPER 关节控制器 · CAN": "PiPER joint controller · CAN",
  模拟场景回放: "Simulated camera replay",
  模拟执行器: "Simulated actuator",
  模拟人员侵入作业区: "Simulated person entered the work area",
  模拟样例未触发停机: "The simulation did not trigger a stop",
  模拟执行器已进入停机状态: "Simulated actuator stopped",
  "PiPER 腕部 D405": "PiPER wrist D405",
  "Go2 机身前相机": "Go2 onboard front camera",
  "Go2 机身前置相机": "Go2 onboard front camera",
  "Go2 SportClient.StopMove 返回 0；物理停稳待核验":
    "Go2 StopMove returned 0. Verify physical standstill.",
  "Go2 原厂停机服务不可用，未发送停机请求":
    "Go2 vendor stop service unavailable. No stop request was sent.",
  "Go2 原厂停机服务回执超时": "Go2 vendor stop acknowledgement timed out",
  "Go2 原厂适配器确认 StopMove 成功；物理停稳待核验":
    "Go2 adapter acknowledged StopMove. Verify physical standstill.",
  "RANGER MINI V3 尚未登记 CAN 接口":
    "No CAN interface registered for RANGER MINI V3",
  "V3 底盘零速命令已写入 CAN，物理停稳待核验":
    "Chassis zero-velocity command written to CAN. Verify physical standstill.",
  "CAN 接口不可用": "CAN interface unavailable",
  未收到系统状态反馈: "No system state feedback received",
  "底盘未处于 CAN 控制模式": "Chassis is not in CAN control mode",
  "已确认停稳并锁定 ROS cmd_vel": "Standstill confirmed and ROS cmd_vel locked",
  "仍无法确认停稳与运动联锁，现场确认设备状态后重试":
    "Standstill and motion interlock unconfirmed. Check the robot on site and retry.",
  控制器已确认停稳并锁定运动:
    "Controller confirmed standstill and locked motion",
  "放行未确认，现场核验后复核当前锁定":
    "Release unconfirmed. Verify on site and recheck the current lock.",
  "操作员确认接管 PiPER CAN": "Operator approved PiPER CAN takeover",
  "CAN 接管未确认。请核对示教已结束、六轴使能和停稳":
    "CAN takeover unconfirmed. Check that teaching ended, all six axes are enabled and the arm is stationary.",
  "PiPER 六轴保持使能和当前姿势，运动指令已锁定":
    "All six PiPER axes remain enabled and hold their pose. Motion commands are locked.",
  "未确认 PiPER 姿势保持，请现场核验":
    "PiPER pose hold unconfirmed. Verify on site.",
  "未确认六轴使能并保持原姿势。确认现场安全后，可重新发起姿势保持":
    "Unable to verify that all six axes are enabled and holding the original pose. Confirm site safety before requesting pose hold again.",
  "未确认姿势保持，运动权限仍未开放。请复核保持状态":
    "Pose hold unconfirmed. Motion permission is disabled. Verify the hold state.",
  "PiPER 尚未接入姿势保持控制器": "PiPER pose-hold controller is not connected",
  "PiPER 连续新鲜反馈处于急停模式；实际停稳待核验":
    "Recent PiPER feedback consistently reports E-stop mode. Verify physical standstill.",
  "PiPER 停机命令已调用，设备急停模式未确认":
    "PiPER stop command sent. Device E-stop mode unconfirmed.",
  "网关曾退出，执行结果未知；记录已保留":
    "Gateway restarted. Outcome unknown. Record retained.",
  未注册目标设备: "Target device is not registered",
  "此请求不支持接管 CAN": "CAN takeover is unavailable for this request",
  "请求 ID 已用于其他停机请求":
    "Request ID already used for a different stop request",
  "目标设备已有停机请求在执行，请查询其结果":
    "A stop is already in progress. Check its receipt.",
  "已受理，等待驱动响应": "Accepted. Awaiting driver response.",
  收到软件停机请求: "Software stop requested",
  操作员手动停机: "Manual stop by operator",
  等待绑定的联锁控制器确认停机:
    "Awaiting stop confirmation from the bound interlock controller",
  "驱动响应超时，执行结果未知": "Driver response timed out. Outcome unknown.",
  驱动调用异常: "Driver error",
  联锁未确认: "Interlock unconfirmed",
  此设备尚未接入运动联锁: "Motion interlock is not connected for this device",
  "当前停机锁定未确认、正在放行或记录已过期":
    "Stop lock is unconfirmed, release is in progress or the record has expired.",
  当前没有需要复核的停机记录: "No stop record requires verification",
  当前停机记录已变化: "The current stop record has changed",
  控制器放行结果未经确认: "Controller release unconfirmed",
  审核期间收到新的停机请求: "A new stop request arrived during review",
  "控制器确认放行，等待新的操作指令":
    "Controller confirmed release. Awaiting new commands.",
  停机请求正在执行: "Stop request in progress",
  "当前设备已锁定，请走人工审核放行流程":
    "Device locked. Use the manual release review.",
  已复位模拟状态: "Simulation reset",
  待提交的停机挑战已达上限: "Too many outstanding stop challenges",
  "停机挑战无效、已使用或与请求不匹配":
    "Stop challenge is invalid, already used or does not match the request",
  停机挑战已过期: "Stop challenge expired",
  "限速准备未经控制器确认，请查看当前锁定和反馈":
    "Controller did not confirm the speed limit. Check the lock and feedback.",
  已准备本次前移限速: "Forward speed limit prepared",
  "请求体需要 JSON 对象": "Request body must be a JSON object",
  无效的接管请求: "Invalid takeover request",
  "此设备不支持接管 CAN": "CAN takeover is unavailable for this device",
  需要人工确认现场条件: "Operator must confirm site conditions",
  此设备不支持临时末端限速:
    "Temporary end-effector speed limiting is unavailable on this device",
  此审核选项不适用于当前设备: "Release option is unavailable on this device",
  模拟安全箍控制链路离线: "Simulated safety hoop control link offline",
  相机数据链路尚未建立: "Camera data link is not established",
  无法送达模拟安全箍: "Could not reach the simulated safety hoop",
  控制链路在线: "Control link online",
  感知链路在线: "Perception link online",
  安全箍控制链路离线: "Safety hoop control link offline",
  安全箍感知链路离线: "Safety hoop perception link offline",
  "Go2 原厂停机未执行": "Go2 vendor stop did not execute",
  "Go2 原厂适配器返回非预期回执":
    "Unexpected receipt from the Go2 vendor adapter",
  "请求超时，请查看执行回执":
    "Request timed out. Check the receipt for the outcome.",
  无法连接网关: "Unable to reach the gateway",
};

// Older gateways also send fully formatted messages. Translate their known templates
// here so that the original audit rows and free-form notes stay intact.
export function english(value?: string | null): string {
  if (!value) return "";
  const key = value.trim();
  if (Object.hasOwn(messages, key))
    return value.replace(key, () => messages[key]);
  const accountEvent =
    /^([a-zA-Z0-9_.-]+) · (个人资料已更新|登录密码已更新)$/.exec(value);
  if (accountEvent)
    return (
      accountEvent[1] +
      " · " +
      (accountEvent[2] === "个人资料已更新"
        ? "Profile updated"
        : "Password updated")
    );
  const userReview = /^([a-zA-Z0-9_.-]+) 审核放行 · (.*)$/.exec(value);
  if (userReview && userReview[1] !== "operator")
    return userReview[1] + " approved release · " + userReview[2];
  const reviewPrefix = "operator 审核放行 · ";
  if (value.startsWith(reviewPrefix))
    return "Operator approved release · " + value.slice(reviewPrefix.length);
  const split = value.indexOf(" · ");
  if (split > 0 && Object.hasOwn(messages, value.slice(0, split))) {
    return (
      messages[value.slice(0, split)] + " · " + english(value.slice(split + 3))
    );
  }
  if (value.includes("；") && /^(双臂|底盘)任务控制器/.test(value))
    return value.split("；").map(english).join(". ");
  const controller =
    /^(双臂|底盘)任务控制器(停机请求已提交|超时|异常（(.*)）)$/.exec(value);
  if (controller) {
    const name =
      controller[1] === "双臂" ? "Arm controller" : "Base controller";
    if (controller[2] === "超时") return name + " timed out";
    if (controller[3]) return name + " error (" + english(controller[3]) + ")";
    return name + " stop request submitted";
  }
  return value
    .replace(/^退出码 (-?\d+)$/, "exit code $1")
    .replace(
      /^SDK 进程未返回结果（退出码 (-?\d+)）$/,
      "SDK process returned no result (exit code $1)",
    )
    .replace(
      /^零速写入结果待确认（退出码 (-?\d+)）$/,
      "Zero-velocity write unconfirmed (exit code $1)",
    )
    .replace(
      /^Go2 SportClient.StopMove 返回 (.+)；执行结果待核验$/,
      "Go2 StopMove returned $1. Verify the outcome.",
    )
    .replace(/^请求返回 (\d+)$/, "Request returned HTTP $1")
    .replace(/^无效的 (\w+)$/, "Invalid $1");
}
