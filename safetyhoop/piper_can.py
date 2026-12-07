"""PiPER V2 CAN feedback and the frames used by its joint interlock."""

import asyncio
import os
import re
import struct
import time
from contextlib import contextmanager
from pathlib import Path

STATUS = 0x2A1
POSE = (0x2A2, 0x2A3, 0x2A4)
JOINTS = (0x2A5, 0x2A6, 0x2A7)
GRIPPER = 0x2A8
MOTORS = tuple(range(0x251, 0x257))
DRIVES = tuple(range(0x261, 0x267))
FIRMWARE = 0x4AF
END_LIMITS_QUERY = 0x477
END_LIMITS_FEEDBACK = 0x478
END_LIMITS_SET = 0x479
UNCHANGED_PARAMETER = 0x7FFF
TEST_LINEAR_LIMIT_MM_S = 10
TAKEOVER_FIRMWARE = "S-V1.9-0"
FEEDBACK_AGE = .25
HOLD_TOLERANCE_MDEG = 250
DEFAULT_FORWARD_SPEED_PCT = 3
MAX_FORWARD_SPEED_PCT = 6
FEEDBACK_IDS = frozenset((*POSE, *JOINTS, GRIPPER, *MOTORS, *DRIVES, STATUS, FIRMWARE, END_LIMITS_FEEDBACK))
JOINT_LIMITS = ((-150000, 150000), (0, 180000), (-170000, 0),
                (-100000, 100000), (-70000, 70000), (-120000, 120000))


def usb_bus_address(selector, dev_root=Path("/dev")):
    if re.fullmatch(r"[0-9]+:[0-9]+", selector):
        return tuple(map(int, selector.split(":")))
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", selector):
        raise ValueError("USB-CAN 接口需要 BUS:ADDRESS 或 udev 设备别名")
    root = dev_root.resolve()
    node = (root / selector).resolve(strict=True)
    target = node.relative_to(root).as_posix() if node.is_relative_to(root) else ""
    address = re.fullmatch(r"bus/usb/([0-9]{3})/([0-9]{3})", target)
    if address is None:
        raise ValueError("USB-CAN 别名需要指向 USB 设备节点")
    return tuple(map(int, address.groups()))


def kernel_can_channel(device):
    channels = []
    for interface in device.glob("*:*"):
        if (interface / "driver").resolve().name == "gs_usb":
            ports = list((interface / "net").iterdir())
            if not ports:
                raise OSError("PiPER gs_usb 已绑定，等待 SocketCAN 接口")
            channels.extend(port.name for port in ports)
    if len(channels) > 1:
        raise OSError("PiPER 转接器有多个 CAN 通道，需要明确指定接口")
    return channels[0] if channels else None


class PiperCan:
    def __init__(self, bus):
        self.bus = bus
        self.frames = {}
        self.version = b""

    def receive(self, frame):
        if (frame.is_rx and not (frame.is_extended_id or frame.is_remote_frame or frame.is_error_frame or frame.is_fd)
                and len(frame.data) == 8 and frame.arbitration_id in FEEDBACK_IDS):
            self.frames[frame.arbitration_id] = (time.monotonic(), bytes(frame.data))
            if frame.arbitration_id == FIRMWARE:
                self.version = (self.version + frame.data)[-64:]

    def feedback(self, frame_id, age=FEEDBACK_AGE):
        sample = self.frames.get(frame_id)
        return sample if sample and time.monotonic() - sample[0] <= age else None

    def healthy(self, *, takeover=False):
        return self.health_issue(takeover=takeover) is None

    def health_issue(self, *, takeover=False):
        status = self.feedback(STATUS)
        if not status:
            return "主控状态 0x2A1 超过 250 ms 未更新"
        mode, arm_status, _, teach_status, motion_status = status[1][:5]
        # Target completion can stay false after an unfinished trajectory, even at rest.
        mode_ready = (mode == 2 and teach_status == 2 and motion_status in (0, 1) and self.rest()
                      if takeover else mode in (0, 1))
        if not mode_ready:
            return f"主控模式不满足当前操作条件（模式 0x{mode:02X}）"
        if arm_status:
            return f"主控报故障 0x{arm_status:02X}"
        if status[1][6:] != b"\x00\x00":
            return f"主控关节故障位 0x{status[1][6:].hex().upper()}"
        for index, (motor, drive) in enumerate(zip(MOTORS, DRIVES), 1):
            if not self.feedback(motor):
                return f"J{index} 速度反馈 0x{motor:03X} 超过 250 ms 未更新"
            sample = self.feedback(drive)
            if not sample:
                return f"J{index} 驱动反馈 0x{drive:03X} 超过 250 ms 未更新"
            if sample[1][5] != 0x40:
                return f"J{index} 驱动状态 0x{sample[1][5]:02X}（期望 0x40）"
        return None

    def drives_enabled(self):
        return all(sample and sample[1][5] == 0x40
                   for sample in (self.feedback(drive) for drive in DRIVES))

    def rest(self):
        return all(sample and abs(struct.unpack_from(">h", sample[1])[0]) <= 10
                   for sample in (self.feedback(motor) for motor in MOTORS))

    def motion_finished(self):
        status = self.feedback(STATUS)
        return bool(status and status[1][0] == 1 and status[1][4] == 0 and self.healthy() and self.rest())

    async def end_limits(self):
        started = time.monotonic()
        await asyncio.to_thread(self.send, END_LIMITS_QUERY, b"\x01" + bytes(7))
        while time.monotonic() - started < .6:
            sample = self.feedback(END_LIMITS_FEEDBACK)
            if sample and sample[0] > started:
                return struct.unpack(">4H", sample[1])
            await asyncio.sleep(.02)
        raise OSError("未收到 PiPER 末端限速参数回读")

    async def set_linear_limit(self, value, current):
        data = struct.pack(">4H", value, *([UNCHANGED_PARAMETER] * 3))
        await asyncio.to_thread(self.send, END_LIMITS_SET, data)
        if await self.end_limits() != (value, *current[1:]):
            raise OSError("PiPER 末端线速度上限读回与写入不符")

    def positions(self, frame_ids, after=0):
        samples = [self.feedback(frame_id, .1) for frame_id in frame_ids]
        if (not all(samples) or min(s[0] for s in samples) <= after
                or max(s[0] for s in samples) - min(s[0] for s in samples) > .05):
            return None
        return tuple(value for _, data in samples for value in struct.unpack(">ii", data))

    def end_pose(self):
        return self.positions(POSE)

    async def takeover_stable(self):
        initial = self.positions(JOINTS)
        if initial is None:
            return False
        deadline = time.monotonic() + .25
        while self.healthy(takeover=True):
            joints = self.positions(JOINTS)
            if joints is None or any(abs(actual - start) > HOLD_TOLERANCE_MDEG
                                     for actual, start in zip(joints, initial)):
                return False
            if time.monotonic() >= deadline:
                return True
            await asyncio.sleep(.02)
        return False

    def holding(self, target, after=0):
        status = self.feedback(STATUS)
        joints = self.positions(JOINTS, after)
        return bool(status and status[0] > after and status[1][0:3] == b"\x01\x00\x01"
                    and status[1][4] == 0 and self.healthy() and self.rest() and joints
                    and all(abs(actual - expected) <= HOLD_TOLERANCE_MDEG for actual, expected in zip(joints, target)))

    async def confirm_hold(self, target, after):
        deadline = time.monotonic() + 1.4
        stable_since = None
        while time.monotonic() < deadline:
            if (self.holding(target, after) and all(self.frames[i][0] > after for i in (*MOTORS, *DRIVES))):
                now = time.monotonic()
                stable_since = now if stable_since is None else stable_since
                if now - stable_since >= .25:
                    return True
            else:
                stable_since = None
            await asyncio.sleep(.02)
        return False

    def send(self, frame_id, data):
        from can import CanError, Message

        try:
            self.bus.send(Message(arbitration_id=frame_id, data=data, is_extended_id=False), timeout=.05)
        except CanError as exc:
            raise OSError(f"CAN 发送失败 · 0x{frame_id:X}") from exc

    def hold_position(self, *, takeover=False):
        # The vendor's seamless-switch controller uses Move J with the measured angles.
        joints = self.positions(JOINTS)
        if not joints or not self.healthy(takeover=takeover):
            raise ValueError("无法确认控制模式、驱动使能或完整的关节反馈")
        self.move_joints(joints, speed=3)
        return joints

    def move_joints(self, joints, speed, installation=0):
        # Follow the vendor's Move J example without auto-enabling motors.
        self.send(0x151, bytes((1, 1, speed, 0, 0, installation, 0, 0)))
        self.send_joint_targets(joints)

    def move_gripper(self, opening_um, effort_mnm, enabled):
        self.send(0x159, struct.pack(">iHBB", opening_um, effort_mnm, int(enabled), 0))

    def send_joint_targets(self, joints):
        for offset in range(0, 6, 2):
            self.send(0x155 + offset // 2, struct.pack(">ii", *joints[offset:offset + 2]))

    def move_forward(self, step_mm, speed_pct=DEFAULT_FORWARD_SPEED_PCT):
        from can import Message
        from piper_sdk import (ArmMsgMotionCtrl_2, ArmMsgMotionCtrlCartesian, ArmMsgType,
                               C_PiperParserV2, PiperMessage)

        pose = self.end_pose()
        if not pose or not self.rest():
            raise ValueError("缺少新鲜的末端位姿或机械臂尚未停稳")
        x, *unchanged = pose
        target = ArmMsgMotionCtrlCartesian(x + step_mm * 1000, *unchanged)
        parser = C_PiperParserV2()
        commands = [PiperMessage(type_=ArmMsgType.PiperMsgMotionCtrl_2,
                                 arm_motion_ctrl_2=ArmMsgMotionCtrl_2(0x01, 0x02, speed_pct))]
        for kind in (ArmMsgType.PiperMsgMotionCtrlCartesian_1, ArmMsgType.PiperMsgMotionCtrlCartesian_2,
                     ArmMsgType.PiperMsgMotionCtrlCartesian_3):
            commands.append(PiperMessage(type_=kind, arm_motion_ctrl_cartesian=target))
        for command in commands:
            frame = Message()
            parser.EncodeMessage(command, frame)
            self.send(frame.arbitration_id, frame.data)
        return x + step_mm * 1000

    async def probe(self):
        for _ in range(100):
            if self.feedback(STATUS):
                break
            await asyncio.sleep(.02)
        status = self.feedback(STATUS)
        if not status:
            raise ConnectionError("未收到新鲜的 PiPER CAN 状态")
        firmware = await self.read_firmware()
        return {"firmware": firmware, "control_mode": status[1][0], "arm_status": status[1][1],
                "joint_feedback": sum(self.feedback(motor) is not None for motor in MOTORS)}

    async def read_firmware(self):
        self.version = b""
        await asyncio.to_thread(self.send, FIRMWARE, bytes((1, 0, 0, 0, 0, 0, 0, 0)))
        for _ in range(50):
            match = re.search(rb"S-V[0-9.\-]{5}", self.version)
            if match:
                return match[0].decode("ascii")
            await asyncio.sleep(.02)
        return None


@contextmanager
def open_can(interface):
    from can import Bus, CanError, Notifier

    usb = interface.startswith("usb:")
    try:
        if usb:
            selector, _, serial = interface.removeprefix("usb:").partition("@")
            bus_number, address = usb_bus_address(selector)
            channel = None
            if Path("/sys/dev/char").is_dir():
                node = Path(f"/dev/bus/usb/{bus_number:03}/{address:03}")
                dev = node.stat().st_rdev
                syspath = Path(f"/sys/dev/char/{os.major(dev)}:{os.minor(dev)}")
                device = syspath.resolve(strict=True)
                if serial and (device / "serial").read_text().strip() != serial:
                    raise OSError("USB-CAN 序列号与登记不符")
                channel = kernel_can_channel(device)
            elif serial:
                raise OSError("缺少 sysfs，无法核验已登记的 USB-CAN")
            if channel:
                usb = False
                bus = Bus(interface="socketcan", channel=channel, ignore_config=True)
            else:
                from usb.util import dispose_resources

                bus = Bus(interface="gs_usb", channel=interface, bus=bus_number, address=address,
                          bitrate=1000000, ignore_config=True)
        else:
            bus = Bus(interface="socketcan", channel=interface, ignore_config=True)
    except CanError as exc:
        raise OSError(f"无法打开 CAN 接口 {interface} · {exc}") from exc
    try:
        with bus:
            arm = PiperCan(bus)
            notifier = Notifier(bus, [arm.receive], timeout=.05)
            try:
                yield arm
            finally:
                notifier.stop(timeout=.2)
    finally:
        if usb:
            # Shutdown stops CAN; the PyUSB interface must also be released before reopening.
            dispose_resources(bus.gs_usb.gs_usb)
