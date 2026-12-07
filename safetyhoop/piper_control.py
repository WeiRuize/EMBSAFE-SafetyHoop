"""Gateway-facing contract for the independent PiPER CAN service."""

import time

from .interlock import ControlProfile, StopOutcome, Takeover


PIPER_CONTROL = ControlProfile(
    scope="piper_joint_can",
    release_guards=("confirm_hold",),
    linear_limit_mm_s=10,
    timeout=3.5,
    transport="PiPER 关节控制器 · CAN",
    requires_scope=True,
    position_hold=True,
    feedback_fields=("control_mode", "arm_status", "teach_status", "armed", "can_state", "holding",
                     "hold_confirmed", "hold_reference_known", "linear_limit_prepared", "linear_limit_restore_pending"),
    takeover=Takeover(
        reason="操作员确认接管 PiPER CAN",
        unconfirmed="CAN 接管未确认。请核对示教已结束、六轴使能和停稳",
    ),
    lock_detail="PiPER 六轴保持使能和当前姿势，运动指令已锁定",
    lock_failure="未确认 PiPER 姿势保持，请现场核验",
    recheck_failure="未确认六轴使能并保持原姿势。确认现场安全后，可重新发起姿势保持",
    release_failure="未确认姿势保持，运动权限仍未开放。请复核保持状态",
)


class PiperWithoutGate:
    def __init__(self, _config):
        pass

    async def stop(self):
        return StopOutcome("failed", "PiPER 尚未接入姿势保持控制器")


def stop_piper(config):
    from .piper import connect, wait_for_feedback

    with connect(config["interface"]) as arm:
        sent = time.time()
        arm.EmergencyStop(0x01)
        if wait_for_feedback(arm, sent, 0.8, emergency=True):
            return StopOutcome("device_ack", "PiPER 连续新鲜反馈处于急停模式；实际停稳待核验")
        return StopOutcome("unknown", "PiPER 停机命令已调用，设备急停模式未确认")
