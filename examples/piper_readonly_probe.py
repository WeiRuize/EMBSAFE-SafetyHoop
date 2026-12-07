"""Check PiPER status and firmware over an existing SocketCAN interface."""

import argparse
import asyncio
import json
import time
from dataclasses import asdict

from safetyhoop.piper import connect, wait_for_feedback
from safetyhoop.piper_can import open_can


def inspect(interface):
    if interface.startswith("usb:"):
        with open_can(interface) as arm:
            return {"interface": interface, **asyncio.run(arm.probe())}
    with connect(interface) as arm:
        sample = wait_for_feedback(arm, time.time(), 2)
        if sample is None:
            raise ConnectionError(f"{interface} 未收到新鲜的 PiPER CAN 状态")
        arm.SearchPiperFirmwareVersion()
        deadline = time.monotonic() + 1
        firmware = None
        while time.monotonic() < deadline:
            value = arm.GetPiperFirmwareVersion()
            firmware = value.strip("\x00 ") if isinstance(value, str) else None
            if firmware:
                break
            time.sleep(.05)
        return {**asdict(sample), "interface": interface, "firmware": firmware or None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", required=True, help="SocketCAN interface, usb:BUS:ADDRESS or usb:udev-alias")
    args = parser.parse_args()
    try:
        result = inspect(args.interface)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"PiPER 检查失败 · {exc}\n")
    print(json.dumps(result, ensure_ascii=False))
    if result["firmware"] is None:
        parser.exit(2, "收到了 PiPER 状态，固件版本待核对\n")


if __name__ == "__main__":
    main()
