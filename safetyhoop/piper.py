"""PiPER SDK V2 feedback and connection without automatic arm initialization."""

import math
import time
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class ArmFeedback:
    stamp: float
    control_mode: int
    arm_status: int
    motion_status: int


@contextmanager
def connect(interface):
    from piper_sdk import C_PiperInterface_V2

    # SocketCAN may be the RK3588's controller or a USB adapter. It is configured beforehand.
    arm = C_PiperInterface_V2(interface, judge_flag=False)
    try:
        arm.ConnectPort(piper_init=False)
        yield arm
    finally:
        arm.DisconnectPort()


def read_feedback(arm):
    feedback = arm.GetArmStatus()
    stamp = feedback.time_stamp
    if not math.isfinite(stamp) or stamp <= 0:
        return None
    status = feedback.arm_status
    sample = ArmFeedback(stamp, int(status.ctrl_mode), int(status.arm_status), int(status.motion_status))
    # The SDK may reuse and update its feedback object on the CAN receive thread.
    return sample if stamp == feedback.time_stamp else None


def wait_for_feedback(arm, after, timeout, *, emergency=False):
    deadline = time.monotonic() + timeout
    last = after
    consecutive = 0
    while time.monotonic() < deadline:
        sample = read_feedback(arm)
        if sample and last < sample.stamp <= time.time() + .05:
            last = sample.stamp
            if not emergency:
                return sample
            consecutive = consecutive + 1 if sample.arm_status == 0x01 else 0
            if consecutive == 2:
                return sample
        time.sleep(.015)
    return None
