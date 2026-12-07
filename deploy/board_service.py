"""Launch a registered robot service from its persistent RK3588 profile."""
import argparse
import json
import os
from pathlib import Path
import sys

from deploy.hardware import enrollment, supervise
from safetyhoop.__main__ import load_config
from safetyhoop.protocol import ident


def command(role, root, robot_id, state):
    ident({"id": robot_id}, "id")
    profile = root / robot_id
    config_path = profile / "gateway.json"
    config = load_config(config_path)
    robot = config["robot"]
    if robot["id"] != robot_id or robot.get("simulate_stop") or not robot.get("interlock_socket"):
        raise ValueError("设备配置须匹配已登记真机及其联锁 Socket")
    board = json.loads((profile / "board.json").read_text())
    py = [sys.executable, "-u", "-m"]
    socket = robot["interlock_socket"]
    runtime = state / robot_id
    if role == "gateway":
        if (profile / "hardware.json").exists() or os.getenv("SAFETYHOOP_REQUIRE_BINDING") == "1":
            os.environ["SAFETYHOOP_BINDING_STATUS"] = str(Path("/run") / ("safetyhoop-bind-" + robot_id) / "status.json")
        os.environ["SAFETYHOOP_OPERATOR_PASSWORD"] = (profile / "operator.password").read_text().strip()
        return py + ["safetyhoop", "--config", str(config_path), "--database", str(runtime/"gateway.sqlite3"),
                     "--host", board["listen"], "--port", str(board["dashboard_port"]),
                     "--hoop-port", str(board["peer_port"]), "--cert", str(profile/"gateway.pem"),
                     "--key", str(profile/"gateway.key"), "--client-ca", str(profile/"client-ca.pem")]
    if role == "gate":
        if robot["model"] == "go2":
            return py + ["safetyhoop.go2_ros_gate", "--robot-id", robot_id, "--database", str(runtime/"latch.sqlite3"),
                         "--gateway-database", str(runtime/"gateway.sqlite3"),
                         "--socket", socket, "--input", board["cmd_vel"], "--output", board["gated_cmd_vel"]]
        if robot["model"] == "piper":
            return py + ["safetyhoop.piper_gate", "--robot-id", robot_id, "--interface", robot["interface"],
                         "--database", str(runtime/"latch.sqlite3"), "--gateway-database", str(runtime/"gateway.sqlite3"),
                         "--socket", socket, "--motion-socket", str(runtime/"motion.sock")]
    if role == "camera" and robot["model"] == "piper":
        camera = next(c for c in config["cameras"] if c["id"] == board["sensor_id"])
        return py + ["examples.piper_d405_publisher", "--device", board["video_device"], "--topic", camera["topic"]]
    if role == "advertise":
        return ["avahi-publish-service", f"SafetyHoop {robot_id}", "_https._tcp", str(board["dashboard_port"]),
                "path=/", "robot=" + robot_id]
    raise ValueError("机型不支持此服务")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("gateway","gate","camera","advertise"))
    parser.add_argument("robot_id")
    args = parser.parse_args()
    argv = command(args.role, Path("/etc/safetyhoop/robots"), args.robot_id, Path("/var/lib/safetyhoop"))
    if args.role == "gate":
        profile = Path("/etc/safetyhoop/robots") / args.robot_id
        record = enrollment(profile, load_config(profile / "gateway.json"))
        if record is not None:
            supervise(record, argv, Path("/run") / ("safetyhoop-bind-" + args.robot_id) / "status.json")
            sys.exit(0)
        if os.getenv("SAFETYHOOP_REQUIRE_BINDING") == "1":
            sys.exit("此联锁实例尚未登记硬件")
    os.execvp(argv[0], argv)
