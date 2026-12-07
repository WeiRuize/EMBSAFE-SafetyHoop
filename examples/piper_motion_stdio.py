"""Restricted SSH forced command for a registered PiPER teleoperation client."""
import argparse
import http.client
import json
import socket
import sys

PATHS = {"epoch", "feedback", "joint", "gripper", "disable-supported"}


def serve(path, robot, source, destination):
    conn = http.client.HTTPConnection("localhost", timeout=2)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        sock.connect(path)
        conn.sock = sock
        while line := source.readline(4097):
            if len(line) > 4096 or not line.endswith(b"\n"):
                return
            command = json.loads(line)
            action = command.pop("action")
            if action not in PATHS:
                return
            command["robot_id"] = robot
            conn.request("POST", "/motion/" + action, json.dumps(command), {"Content-Type": "application/json"})
            reply = conn.getresponse()
            data = reply.read()
            message = {"result": json.loads(data)} if reply.status == 200 else {"error": data.decode()[:300]}
            destination.write(json.dumps(message).encode() + b"\n")
            destination.flush()
            if reply.will_close:
                return


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--socket", required=True)
    args.add_argument("--robot-id", required=True)
    config = args.parse_args()
    serve(config.socket, config.robot_id, sys.stdin.buffer, sys.stdout.buffer)
