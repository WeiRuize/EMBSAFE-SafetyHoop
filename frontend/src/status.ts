import type { Camera, Robot, Snapshot } from "./protocol";

const clock = new Intl.DateTimeFormat("zh-CN", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});
export const time = (ms?: number) => (ms ? clock.format(ms) : "—");
const states: Record<string, string> = {
  pending: "执行中",
  dispatched: "已调用驱动",
  sdk_ack: "SDK 已应答",
  device_ack: "设备已应答",
  adapter_ack: "停走命令已应答",
  interlock_ack: "停稳与联锁已确认",
  simulated: "模拟已停机",
  failed: "调用失败",
  unknown: "结果未知",
};
const lockStates: Record<string, string> = {
  unavailable: "联锁未接入 · 当前仅支持软件停走",
  ready: "尚未触发停机锁定",
  engaging: "正在确认停稳与运动锁定",
  locked: "运动已锁定 · 待人工审核",
  unconfirmed: "运动锁定未确认 · 请现场处置",
  releasing: "正在等待控制器确认放行",
  release_unknown: "放行结果未知 · 请现场核验",
};
const verdicts: Record<string, [string, string]> = {
  clear: ["监测未告警", "good"],
  warn: ["风险告警", "warn"],
  stop: ["停机级告警", "critical"],
  unknown: ["判定未知", "warn"],
  waiting: ["等待算法回传", "neutral"],
  stale: ["结果已过期", "warn"],
};

export function deviceStatus(
  robot: Robot,
  snapshot: Snapshot,
  connected: boolean,
  age: number,
) {
  const { demo, links } = snapshot;
  const cameras: Camera[] = (snapshot.cameras ?? []).filter(
    (c) => !c.robot_id || c.robot_id === robot.id,
  );
  const previous = snapshot.frame;
  if (
    !cameras.length &&
    previous &&
    (!previous.robot_id || previous.robot_id === robot.id)
  ) {
    cameras.push({
      id: previous.sensor_id,
      label: previous.sensor_id,
      primary: true,
      legacy: true,
      frame: previous,
    });
  }
  const primary = cameras.find((c) => c.primary);
  const frame = primary?.frame;
  const camera = Boolean(connected && frame && frame.age_ms + age < 2000);
  const control =
    connected &&
    links.control &&
    (links.heartbeat_age_ms ?? Infinity) + age < 4000;
  const decision = robot.decision;
  const decisionFresh =
    decision &&
    control &&
    camera &&
    snapshot.ts_ms - decision.ts_ms + age < 4000 &&
    snapshot.ts_ms - decision.input_rx_ms + age < 5000;
  const verdict = decisionFresh
    ? decision.level
    : decision
      ? "stale"
      : "waiting";
  const [title, tone] = verdicts[verdict] ?? verdicts.unknown;
  const stop = robot.stop;
  const lock = robot.interlock ?? {
    phase: "unavailable",
    request_id: null,
    position_hold: false,
  };
  const rosOnly = robot.interlock_scope === "ros_cmd_vel";
  const capabilities = robot.motion_capabilities;
  const positionHold = capabilities?.position_hold;
  const motion = robot.motion_feedback;
  const piperRecovering =
    positionHold &&
    ["connecting", "reconnecting"].includes(motion?.can_state ?? "");
  const controllerUnknown = (positionHold || rosOnly) && !motion;
  const routeUnavailable = rosOnly && motion?.route_ready === false;
  const feedbackUnavailable =
    controllerUnknown ||
    piperRecovering ||
    routeUnavailable ||
    (robot.hardware_state !== undefined && robot.hardware_state !== "matched");

  const mixed = !demo && robot.stop_simulated;
  const needsRecheck =
    positionHold && lock.phase === "locked" && motion?.hold_confirmed === false;
  const canRecheck =
    capabilities?.recheck &&
    (needsRecheck || ["unconfirmed", "release_unknown"].includes(lock.phase)) &&
    (!positionHold || motion?.hold_reference_known !== false);
  const limitState = motion?.linear_limit_prepared
    ? "本次前移限速已准备"
    : motion?.linear_limit_restore_pending
      ? "原限速待恢复，普通审核放行仍可用"
      : "";
  const motionHint = piperRecovering
    ? "PiPER CAN 反馈中断，系统正在自动重连。运动许可已关闭。"
    : positionHold &&
        ["locked", "unconfirmed", "release_unknown"].includes(lock.phase) &&
        motion?.hold_reference_known === false
      ? "此记录缺少原保持姿势。请点「保持姿势并锁定」，按当前姿势建立新记录。"
      : needsRecheck && motion?.control_mode === 1
        ? "请点「复核保持状态」核对本次记录的原姿势。"
        : positionHold &&
            lock.phase === "locked" &&
            motion?.holding === false &&
            motion?.control_mode === 1
          ? "当前未核验姿势保持。检查现场后可重新执行「保持姿势并锁定」。"
          : positionHold && motion?.arm_status === 4
            ? "PiPER 主控拒绝了目标姿态（0x04）。请按原厂流程检查目标和限位。"
            : positionHold &&
                lock.phase === "ready" &&
                motion?.control_mode === 2
              ? "当前是示教模式。切到可控模式、六轴反馈就绪后会自动放行。"
              : positionHold &&
                  motion?.control_mode === 2 &&
                  motion?.teach_status !== 2
                ? "请先在腕部结束示教，再使用「保持姿势并锁定」。"
                : positionHold && motion?.control_mode === 2
                  ? "示教已结束。「保持姿势并锁定」会请你确认切换到 CAN 控制。"
                  : "";
  const lockLabel = controllerUnknown
    ? "联锁控制器反馈中断"
    : routeUnavailable
      ? "ROS 运动指令通道未就绪"
      : piperRecovering
        ? "CAN 正在重连 · 运动许可关闭"
        : rosOnly && lock.phase === "ready" && motion?.awaiting_neutral
          ? "已审核 · 等待新零速指令"
          : rosOnly && lock.phase === "ready" && motion?.armed === false
            ? "ROS 运动许可已关闭"
            : rosOnly && lock.phase === "ready" && motion?.armed === true
              ? "ROS 运动许可已开启"
              : rosOnly && lock.phase === "locked"
                ? "ROS cmd_vel 已锁定 · 待人工审核"
                : positionHold && lock.phase === "engaging"
                  ? "正在锁定运动指令并确认姿势保持"
                  : positionHold &&
                      lock.phase === "ready" &&
                      motion?.armed === true
                    ? "已放行 · 可接收新指令"
                    : positionHold &&
                        lock.phase === "ready" &&
                        motion?.armed === false
                      ? "无急停锁定 · 等待运动条件就绪"
                      : lockStates[lock.phase];
  const stopText = piperRecovering
    ? "CAN 反馈未确认"
    : stop?.state === "interlock_ack" && rosOnly
      ? "ROS 停机已锁定"
      : stop?.state === "interlock_ack" && positionHold
        ? lock.position_hold &&
          lock.phase === "locked" &&
          motion?.holding === false
          ? "PiPER 当前保持未确认"
          : lock.position_hold
            ? "PiPER 姿势保持已确认"
            : "PiPER 旧版停机记录"
        : states[stop?.state ?? ""];
  const stopped = connected && lock.phase === "locked" && !rosOnly;
  const topologyModes = {
    camera:
      camera && control && links.perception
        ? "live"
        : camera
          ? "warning"
          : "idle",
    control: control
      ? verdict === "stop"
        ? "alarm"
        : verdict === "warn"
          ? "warning"
          : "live"
      : "idle",
    robot:
      !connected || feedbackUnavailable
        ? "idle"
        : stopped
          ? "alarm"
          : stop?.state === "pending"
            ? "pending"
            : stop
              ? "warning"
              : "ready",
  };

  return {
    cameras,
    primary,
    frame,
    camera,
    control,
    decisionFresh,
    verdict,
    title,
    tone,
    lock,
    rosOnly,
    positionHold,
    motion,
    mixed,
    feedbackUnavailable,
    needsRecheck,
    canRecheck,
    limitState,
    motionHint,
    lockLabel,
    stopText: stopText ?? "无停机记录",
    topologyModes,
  };
}
export type DeviceStatus = ReturnType<typeof deviceStatus>;
