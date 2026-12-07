"""Transport for teleop.piper_driver. One SSH session owns one non-renewable motion permit."""
import json
import os
import socket
import subprocess
import threading
import time
from types import SimpleNamespace


class C_PiperInterface_V2:
    def __init__(self, _can_port, _judge_flag):
        self.lock = threading.Lock()
        self.process = self.sock = self.reader = None
        self.epoch = None
        self.speed = self.installation = None
        self.offset = 0

    def ConnectPort(self, **kwargs):
        local, child = socket.socketpair()
        self.sock = local
        local.settimeout(4)
        try:
            with child:
                self.process = subprocess.Popen(["ssh", "-F", os.path.expanduser("~/.ssh/safetyhoop-motion.conf"), "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                                                 "-o", "ConnectTimeout=3", "safetyhoop-piper-motion"], stdin=child, stdout=child)
            self.reader = local.makefile("rb")
            permit = self.call("epoch")
            self.epoch = permit["epoch"]
        except BaseException:
            self.DisconnectPort()
            raise

    def call(self, action, **fields):
        issued = time.monotonic_ns()
        with self.lock:
            if action not in ("epoch", "feedback"):
                if self.epoch is None:
                    raise RuntimeError("遥操许可已终止，请重新开始一次遥操")
                fields.update(epoch=self.epoch, issued_ns=issued + self.offset)
            try:
                self.sock.sendall(json.dumps(dict(action=action, **fields)).encode() + b"\n")
                line = self.reader.readline(4097)
                if not line or len(line) > 4096:
                    raise ConnectionError("联锁服务已断开")
                response = json.loads(line)
                if "error" in response:
                    raise RuntimeError(response["error"])
                result = response["result"]
                if "clock_ns" in result:
                    # Use the receive instant. Network delay only makes a command look older.
                    self.offset = result["clock_ns"] - time.monotonic_ns()
                return result
            except Exception:
                self.epoch = None
                raise

    def GetArmJointMsgs(self):
        values = self.call("feedback")["joints_mdeg"]
        return SimpleNamespace(time_stamp=time.monotonic(), joint_state=SimpleNamespace(**{
            f"joint_{i}": v for i, v in enumerate(values, 1)}))

    def GetArmGripperMsgs(self):
        opening = self.call("feedback")["opening_um"]
        if opening is None:
            raise RuntimeError("夹爪反馈未就绪")
        return SimpleNamespace(gripper_state=SimpleNamespace(grippers_angle=opening))

    def GetArmEnableStatus(self):
        return [self.call("feedback")["drives_enabled"]] * 6

    def MotionCtrl_2(self, mode, movement, speed, mit, dwell, installation):
        if (mode, movement, mit, dwell) != (1, 1, 0, 0):
            raise ValueError("此入口仅支持 Move J 遥操")
        self.speed, self.installation = speed, installation

    def JointCtrl(self, *joints):
        self.call("joint", joints_mdeg=joints, speed_pct=self.speed, installation=self.installation)

    def GripperCtrl(self, opening, effort, code, zero):
        if code not in (0, 1) or zero != 0:
            raise ValueError("此入口仅支持夹爪开合和原遥操的失能操作")
        self.call("gripper", opening_um=opening, effort_mnm=effort, enabled=bool(code))

    def EnableArm(self, motors):
        if motors != 7 or not all(self.GetArmEnableStatus()):
            raise RuntimeError("需要机械臂已使能，再启动受控遥操")

    def DisableArm(self, motors):
        if motors != 7:
            raise ValueError("未知电机组")
        self.call("disable-supported")

    def get_connect_status(self):
        return self.process is not None and self.process.poll() is None and self.epoch is not None

    def DisconnectPort(self):
        self.epoch = None
        if self.reader:
            self.reader.close()
        if self.sock:
            self.sock.close()
        if self.process:
            self.process.terminate()
            self.process.wait(timeout=4)
