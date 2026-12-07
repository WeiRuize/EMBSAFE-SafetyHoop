"""Match an enrolled local transport before starting its robot's control process."""
import argparse
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from safetyhoop.protocol import ident
from safetyhoop.security import HoopIdentity


def binding(config, serial=None, address=None, mac=None):
    robot = config["robot"]
    peer = HoopIdentity.from_config(config)
    record = dict(robot_id=robot["id"], model=robot["model"], peer_id=peer.peer_id,
                  certificate_sha256=peer.certificate_sha256.hex())
    if robot["model"] == "piper" and serial and not (mac or address):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", serial):
            raise ValueError("USB 序列号格式无效")
        return dict(record, serial=serial)
    if robot["model"] == "go2" and address and mac and not serial:
        if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac.lower()):
            raise ValueError("Go2 MAC 地址格式无效")
        return dict(record, interface=ident(robot, "interface"),
                    address=str(ipaddress.IPv4Address(address)), mac=mac.lower())
    raise ValueError("PiPER 需要 USB-CAN 序列号，Go2 需要直连网口对端的 IPv4 和 MAC")


def enrollment(profile, config):
    path = profile / "hardware.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    expected = binding(config, data.get("serial"), data.get("address"), data.get("mac"))
    if data != expected or profile.name != data["robot_id"]:
        raise ValueError("硬件登记与当前机型、目标或安全箍证书不符")
    return data


def register(profile, record):
    if profile.name != record["robot_id"]:
        raise ValueError("登记目录与目标不符")
    with (profile.parent / ".hardware-enrollment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for path in profile.parent.glob("*/hardware.json"):
            old = json.loads(path.read_text())
            if path.parent == profile:
                if old == record:
                    return
                raise ValueError("已有不同绑定，须显式退役旧登记")
            for key in ("serial", "mac", "certificate_sha256"):
                if key in record and old.get(key) == record[key]:
                    raise ValueError("此硬件或证书已绑定到其他机器人")
        write_json(profile / "hardware.json", record, 0o644)


def write_json(path, data, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as tmp:
        try:
            json.dump(data, tmp)
            tmp.flush()
            os.fchmod(tmp.fileno(), mode)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def detect(record, sys=Path("/sys"), run=subprocess.run):
    if record["model"] == "piper":
        devices = []
        for dev in (sys / "bus/usb/devices").glob("*"):
            try:
                if ((dev / "idVendor").read_text().strip() == "1d50"
                        and (dev / "idProduct").read_text().strip() == "606f"
                        and (dev / "serial").read_text().strip() == record["serial"]):
                    devices.append((int((dev / "busnum").read_text()), int((dev / "devnum").read_text())))
            except FileNotFoundError:
                continue
        if len(devices) > 1:
            return "ambiguous", None
        return ("matched", "%d:%d" % devices[0]) if devices else ("absent", None)
    port = sys / "class/net" / record["interface"]
    if not port.exists() or (port / "carrier").read_text().strip() != "1":
        return "absent", None
    generation = (port / "carrier_changes").read_text().strip()
    probe = run(["arping", "-b", "-I", record["interface"], "-c", "2", "-w", "1", record["address"]],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2, env={**os.environ,"LC_ALL":"C"})
    if probe.returncode not in (0, 1) or (probe.returncode and probe.stderr.strip()):
        return "probe_error", None
    replies = {mac.lower() for mac in re.findall(r"\[([a-fA-F0-9:]{17})\]", probe.stdout)}
    if not replies:
        return "absent", None
    if replies != {record["mac"]}:
        return "mismatch", None
    if (port / "carrier_changes").read_text().strip() != generation:
        return "absent", None
    return "matched", generation


def supervise(record, argv, status_file, *, probe=detect, spawn=subprocess.Popen, sleep=time.sleep):
    process = token = None
    try:
        while True:
            try:
                status, current = probe(record)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                status, current = "probe_error", None
            if process is not None and (token != current or process.poll() is not None):
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)
                process = None
            if current is not None and process is None:
                args = argv.copy()
                if record["model"] == "piper":
                    args[args.index("--interface") + 1] = "usb:" + current + "@" + record["serial"]
                else:
                    args += ["--bound-interface", record["interface"], "--carrier-generation", current]
                process = spawn(args)
            token = current
            write_json(status_file, dict(state=status, robot_id=record["robot_id"], ts=time.monotonic()), 0o600)
            sleep(1)
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            process.wait(timeout=5)


if __name__ == "__main__":
    from safetyhoop.__main__ import load_config
    parser = argparse.ArgumentParser(description="将硬件传输身份绑定到已登记的机器人和客户端证书")
    parser.add_argument("profile", type=Path)
    parser.add_argument("--usb-serial")
    parser.add_argument("--address")
    parser.add_argument("--mac")
    args = parser.parse_args()
    cfg = load_config(args.profile / "gateway.json")
    register(args.profile, binding(cfg, args.usb_serial, args.address, args.mac))
