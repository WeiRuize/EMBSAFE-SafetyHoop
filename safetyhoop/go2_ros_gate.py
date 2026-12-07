"""Latch the Go2 ROS velocity path while leaving the input subscribed."""

import argparse
import asyncio
from contextlib import closing
import math
import os
import sqlite3
import time
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from .adapters import GO2_CONTROL
from .protocol import ident

COMMAND_AGE_NS = 250_000_000


class VelocityGate:
    def __init__(self, database):
        self.db = sqlite3.connect(database)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS latch (
                slot INTEGER PRIMARY KEY, generation INTEGER, request_id TEXT, locked INTEGER
            )
        """)
        self.ticket = self.db.execute("SELECT generation, request_id, locked FROM latch WHERE slot=1").fetchone()
        self.confirmed = None
        self.disarm()
        self.forwarded = self.dropped = 0

    def disarm(self):
        self.cutoff_ns = None
        self.neutral_seen = False

    def lock(self, ticket):
        if self.ticket and (self.ticket[0] > ticket[0] or (
            self.ticket[0] == ticket[0] and self.ticket != (*ticket, 1)
        )):
            return False
        self.disarm()
        self.confirmed = None
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO latch VALUES(1,?,?,1)", ticket)
        self.ticket = (*ticket, 1)
        return True

    def release(self, ticket, now_ns):
        if self.ticket != (*ticket, 1) or self.confirmed != ticket:
            return False
        with self.db:
            self.db.execute("UPDATE latch SET locked=0 WHERE slot=1")
        self.ticket = (*ticket, 0)
        self.cutoff_ns = now_ns
        self.neutral_seen = False
        return True

    def resume_reviewed(self, database, robot_id, now_ns):
        if self.cutoff_ns is not None or not self.ticket or self.ticket[2] != 0:
            return
        generation, request_id, _ = self.ticket
        try:
            uri = Path(database).resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=0)) as audit:
                reviewed = audit.execute(
                    "SELECT 1 FROM stops WHERE rowid=? AND request_id=? AND robot_id=? AND active=0 "
                    "AND NOT EXISTS (SELECT 1 FROM interlocks WHERE robot_id=?) "
                    "AND EXISTS (SELECT 1 FROM events WHERE kind='interlock.released' AND robot_id=? AND request_id=?)",
                    (generation, request_id, robot_id, robot_id, robot_id, request_id)).fetchone()
        except sqlite3.Error:
            return
        if reviewed:
            self.cutoff_ns = now_ns
            self.neutral_seen = False

    def forward(self, axes, source_ns, now_ns):
        if (
            self.cutoff_ns is None or type(source_ns) is not int or source_ns <= self.cutoff_ns
            or not 0 <= now_ns - source_ns <= COMMAND_AGE_NS or not all(map(math.isfinite, axes))
        ):
            self.dropped += 1
            return False
        self.cutoff_ns = source_ns
        if not self.neutral_seen:
            self.neutral_seen = all(abs(axis) <= 1e-6 for axis in axes)
            self.dropped += 1
            return False
        self.forwarded += 1
        return True


def create_app(gate, robot_id, route_ready, stop, settled):
    async def status(_request):
        return web.json_response({
            "robot_id": robot_id, "awaiting_neutral": gate.cutoff_ns is not None and not gate.neutral_seen,
            "ticket": gate.ticket, "armed": gate.cutoff_ns is not None and gate.neutral_seen,
            "route_ready": route_ready(), "forwarded": gate.forwarded, "dropped": gate.dropped,
        })

    async def command(request):
        try:
            data = await request.json()
            if not isinstance(data, dict) or ident(data, "robot_id") != robot_id:
                raise ValueError("wrong robot")
            generation = data.get("generation")
            if type(generation) is not int or not 0 < generation <= 2**63 - 1:
                raise ValueError("invalid generation")
            ticket = (generation, ident(data, "request_id"))
        except ValueError:
            raise web.HTTPBadRequest()

        action = request.match_info["action"]
        if action == "lock":
            if not gate.lock(ticket):
                raise web.HTTPConflict()
            if not await stop():
                raise web.HTTPConflict(text="原厂停走回执未确认")
        if action in ("lock", "recheck"):
            if gate.ticket != (*ticket, 1) or not await settled() or not route_ready() or gate.ticket != (*ticket, 1):
                raise web.HTTPConflict(text="无法确认 ROS 路由及停稳")
            gate.confirmed = ticket
            result = "locked"
        else:
            if gate.confirmed != ticket or not await GO2_CONTROL.ready_for_release(settled=settled, route_ready=route_ready):
                raise web.HTTPConflict(text="无法确认当前锁定或停稳")
            if not gate.release(ticket, time.time_ns()):
                raise web.HTTPConflict()
            result = "released"
        return web.json_response({"robot_id": robot_id, "request_id": ticket[1],
                                  "generation": generation, "state": result})

    app = web.Application(client_max_size=4096)
    app.router.add_get("/interlock/status", status)
    app.router.add_post("/interlock/{action:lock|recheck|release}", command)
    return app


async def wait_for_rest(sample, timeout=2.2, interval=.09):
    deadline = time.monotonic() + timeout
    stable = 0
    while time.monotonic() < deadline:
        stable = stable + 1 if await sample() else 0
        if stable == 4:
            return True
        await asyncio.sleep(interval)
    return False


async def run(args):
    import rclpy
    from geometry_msgs.msg import Twist
    from rclpy.duration import Duration
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.qos import QoSProfile
    from std_srvs.srv import Trigger

    gate = VelocityGate(args.database)
    rclpy.init(args=[])
    node = rclpy.create_node("safetyhoop_go2_ros_gate", start_parameter_services=False)
    source_node = rclpy.create_node("safetyhoop_go2_ros_input", start_parameter_services=False)
    executor = SingleThreadedExecutor(context=node.context)
    executor.add_node(node)
    output = node.create_publisher(Twist, args.output, QoSProfile(depth=1, lifespan=Duration(seconds=.25)))
    stop_client = node.create_client(Trigger, "/adapter_go2/safe_stop")

    def bound_port():
        if not args.bound_interface:
            return True
        port = Path("/sys/class/net") / args.bound_interface
        try:
            return ((port / "carrier").read_text().strip() == "1"
                    and (port / "carrier_changes").read_text().strip() == args.carrier_generation)
        except OSError:
            return False

    def route_ready():
        if not bound_port():
            return False
        before = node.get_subscriptions_info_by_topic(args.input)
        after = node.get_subscriptions_info_by_topic(args.output)
        return (
            not any(info.node_name in ("adapter_go2", "_NODE_NAME_UNKNOWN_") for info in before)
            and len(after) == 1 and after[0].node_name == "adapter_go2"
            and node.count_publishers(args.output) == 1
        )

    def receive(twist, info):
        if gate.cutoff_ns is not None and not route_ready():
            gate.disarm()
        axes = (twist.linear.x, twist.linear.y, twist.linear.z,
                twist.angular.x, twist.angular.y, twist.angular.z)
        if gate.forward(axes, info["source_timestamp"], time.time_ns()):
            output.publish(twist)

    # Humble's executor on the RK3588 drops MessageInfo before invoking callbacks.
    # Read from a separate node so this path can reject messages by DDS publication time.
    subscription = source_node.create_subscription(Twist, args.input, lambda _message: None, QoSProfile(depth=1))
    node.create_timer(.1, lambda: gate.disarm() if gate.cutoff_ns is not None and not route_ready() else None)

    async def spin():
        while rclpy.ok():
            with subscription.handle:
                sample = subscription.handle.take_message(Twist, False)
            if sample is not None:
                receive(*sample)
            executor.spin_once(timeout_sec=0)
            await asyncio.sleep(.004)

    async def stop():
        if not bound_port() or not stop_client.service_is_ready():
            return False
        result = stop_client.call_async(Trigger.Request())
        async def wait_response():
            while not result.done():
                await asyncio.sleep(.01)

        try:
            await asyncio.wait_for(wait_response(), .65)
        except asyncio.TimeoutError:
            stop_client.remove_pending_request(result)
            return False
        response = result.result()
        return response.success and response.message == "safe_stop success (action=stop_move)"

    async with ClientSession(timeout=ClientTimeout(total=.18)) as session:
        async def stationary():
            try:
                async with session.get("http://127.0.0.1:9098/system_info") as response:
                    response.raise_for_status()
                    data = (await response.json())["data"]
                info = data["system_info"]
                speed = info["motion"]
                return (
                    data["state"] == "CONNECTED" and data["active_adapter"] == "go2"
                    and info["details"]["sport_fresh"]
                    and 0 <= info["details"]["sport_stale_ms"] <= 150
                    and math.hypot(speed["x"], speed["y"]) <= .07
                    and abs(speed["yaw"]) <= .12
                )
            except (ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError):
                return False

        async def settled():
            return await wait_for_rest(stationary)

        async def restore_attachment():
            while True:
                if (gate.cutoff_ns is None and gate.ticket and gate.ticket[2] == 0
                        and route_ready() and await stationary() and route_ready()):
                    gate.resume_reviewed(args.gateway_database, args.robot_id, time.time_ns())
                await asyncio.sleep(1)

        recovery = asyncio.create_task(restore_attachment()) if args.bound_interface and args.gateway_database else None
        runner = web.AppRunner(create_app(gate, args.robot_id, route_ready, stop, settled))
        task = asyncio.create_task(spin())
        try:
            await runner.setup()
            await web.UnixSite(runner, args.socket).start()
            await task
        finally:
            await runner.cleanup()
            task.cancel()
            if recovery:
                recovery.cancel()
            await asyncio.gather(task, *([recovery] if recovery else []), return_exceptions=True)
            executor.shutdown()
            source_node.destroy_node()
            node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()
            gate.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("socket", "database", "robot-id", "input", "output"):
        parser.add_argument(f"--{field}", required=True)
    parser.add_argument("--gateway-database")
    parser.add_argument("--bound-interface")
    parser.add_argument("--carrier-generation")
    args = parser.parse_args()
    try:
        ident(vars(args), "robot_id")
        if args.input == args.output or not all(t.startswith("/") for t in (args.input, args.output)):
            raise ValueError("input and output must be distinct absolute ROS topics")
        if not Path(args.socket).is_absolute() or not Path(args.database).is_absolute():
            raise ValueError("socket and database need absolute paths")
    except ValueError as exc:
        parser.error(str(exc))
    os.umask(0o077)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
