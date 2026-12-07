import asyncio
import json
import os
import sys

from .interlock import ControlProfile, StopOutcome
from .piper_control import PIPER_CONTROL, PiperWithoutGate

MODELS = {
    "go2": ("Unitree Go2", "四足机器人", "Unitree SDK2 · DDS"),
    "g1d": ("Unitree G1-D", "双臂机器人", "Unitree RobotSkills · 本地控制器"),
    "piper": ("AgileX PiPER", "六轴机械臂", "PiPER SDK V2 · SocketCAN"),
    "ranger-mini": ("RANGER MINI V3", "四轮独立转向底盘", "ugv_sdk · SocketCAN"),
}


GO2_CONTROL = ControlProfile(
    scope="ros_cmd_vel",
    backend="vendor-ros",
    release_guards=("settled", "route_ready"),
    timeout=3.5,
    feedback_fields=("route_ready", "armed", "awaiting_neutral"),
    lock_detail="已确认停稳并锁定 ROS cmd_vel",
    recheck_failure="仍无法确认停稳与运动联锁，现场确认设备状态后重试",
)
CONTROL_PROFILES = {"go2": GO2_CONTROL, "piper": PIPER_CONTROL}


def configured_control(config):
    profile = CONTROL_PROFILES.get(config["model"])
    if profile is None or config.get("interlock_scope") != profile.scope:
        return None
    if profile.backend and config.get("stop_backend") != profile.backend:
        return None
    return profile


class SimulatedRobot:
    async def stop(self):
        await asyncio.sleep(0.12)
        return StopOutcome("simulated", "模拟执行器已进入停机状态")


def init_dds(interface, domain):
    from unitree_sdk2py.core.channel import ChannelFactoryInitialize

    ChannelFactoryInitialize(domain, interface)


class SdkWorker:
    def __init__(self, config):
        self.config = config

    async def stop(self):
        # A stalled native SDK must neither block the gateway nor leave an unbounded retry.
        argv = [sys.executable, "-m", "safetyhoop.sdk_worker", json.dumps(self.config)]
        code, stdout = await run_stop_command(argv, timeout=4.0, capture_output=True)
        for line in reversed(stdout.splitlines()):
            if line.startswith(b"STOP_OUTCOME "):
                return StopOutcome(**json.loads(line.removeprefix(b"STOP_OUTCOME ")))
        return StopOutcome("unknown", f"SDK 进程未返回结果（退出码 {code}）")


def stop_go2(config):
    if config.get("stop_backend") == "vendor-ros":
        profile = config.get("ros_fastdds_profile")
        if profile:
            # Use the profile's loopback-only UDP transport instead of ROS local-only.
            os.environ.update(FASTRTPS_DEFAULT_PROFILES_FILE=profile, ROS_LOCALHOST_ONLY="0")
        return stop_go2_vendor()

    from unitree_sdk2py.go2.sport.sport_client import SportClient

    init_dds(config["interface"], config.get("domain", 0))
    client = SportClient()
    client.SetTimeout(1.0)
    client.Init()
    code = client.StopMove()
    if code == 0:
        return StopOutcome("sdk_ack", "Go2 SportClient.StopMove 返回 0；物理停稳待核验")
    return StopOutcome("unknown", f"Go2 SportClient.StopMove 返回 {code}；执行结果待核验")


def stop_go2_vendor():
    import rclpy
    from std_srvs.srv import Trigger

    rclpy.init()
    try:
        node = rclpy.create_node("safetyhoop_go2_stop", enable_rosout=False, start_parameter_services=False)
        try:
            client = node.create_client(Trigger, "/adapter_go2/safe_stop")
            if not client.wait_for_service(timeout_sec=0.8):
                return StopOutcome("failed", "Go2 原厂停机服务不可用，未发送停机请求")
            future = client.call_async(Trigger.Request())
            rclpy.spin_until_future_complete(node, future, timeout_sec=2.0)
            if not future.done():
                return StopOutcome("unknown", "Go2 原厂停机服务回执超时")
            response = future.result()
            if response.success and response.message == "safe_stop success (action=stop_move)":
                return StopOutcome("adapter_ack", "Go2 原厂适配器确认 StopMove 成功；物理停稳待核验")
            detail = response.message[:160]
            if detail == "not connected; safe_stop is a no-op":
                return StopOutcome("failed", f"Go2 原厂停机未执行 · {detail}")
            return StopOutcome("unknown", f"Go2 原厂适配器返回非预期回执 · {detail}")
        finally:
            node.destroy_node()
    finally:
        rclpy.shutdown()


async def run_stop_command(argv, timeout=2.0, capture_output=False):
    process = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if capture_output else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout)
        return (process.returncode, stdout) if capture_output else process.returncode
    except (TimeoutError, asyncio.TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        await process.communicate()
        raise


class G1D:
    def __init__(self, config):
        self.arm = config["arm_stop_argv"]
        self.base = config.get("base_stop_argv")

    async def stop(self):
        paths = {"双臂任务控制器": self.arm}
        if self.base is not None:
            paths["底盘任务控制器"] = self.base
        results = await asyncio.gather(
            *(run_stop_command(argv) for argv in paths.values()), return_exceptions=True,
        )
        descriptions = []
        state = "dispatched"
        for path, result in zip(paths, results):
            if isinstance(result, (TimeoutError, asyncio.TimeoutError)):
                state = "unknown"
                descriptions.append(f"{path}超时")
            elif isinstance(result, Exception) or result != 0:
                if state != "unknown":
                    state = "failed"
                detail = type(result).__name__ if isinstance(result, Exception) else f"退出码 {result}"
                descriptions.append(f"{path}异常（{detail}）")
            else:
                descriptions.append(f"{path}停机请求已提交")
        return StopOutcome(state, "；".join(descriptions))


class RangerMiniV3:
    def __init__(self, config):
        self.helper = config["helper"]
        self.interface = config.get("interface")

    async def feedback(self):
        if not self.interface:
            return {"status": "unconfigured"}
        code, data = await run_stop_command([self.helper, "feedback", self.interface], capture_output=True)
        if code:
            return {"status": "offline"}
        return {"status": "online", **json.loads(data)}

    async def stop(self):
        if not self.interface:
            return StopOutcome("failed", "RANGER MINI V3 尚未登记 CAN 接口")
        code = await run_stop_command([self.helper, "stop", self.interface])
        if code == 0:
            return StopOutcome("dispatched", "V3 底盘零速命令已写入 CAN，物理停稳待核验")
        reason = {3: "CAN 接口不可用", 4: "未收到系统状态反馈", 5: "底盘未处于 CAN 控制模式"}
        if code in reason:
            return StopOutcome("failed", reason[code])
        return StopOutcome("unknown", f"零速写入结果待确认（退出码 {code}）")


DRIVERS = {"go2": SdkWorker, "piper": PiperWithoutGate, "g1d": G1D, "ranger-mini": RangerMiniV3}
