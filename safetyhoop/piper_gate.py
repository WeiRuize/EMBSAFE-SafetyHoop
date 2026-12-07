"""Hold PiPER's measured pose and lock its CAN command path until operator review."""

import argparse
import asyncio
import fcntl
import json
import logging
import os
import secrets
import sqlite3
import time
from contextlib import ExitStack
from pathlib import Path

from aiohttp import web

from .piper_can import (DEFAULT_FORWARD_SPEED_PCT, DRIVES, GRIPPER, JOINTS, JOINT_LIMITS, MAX_FORWARD_SPEED_PCT, MOTORS,
                        STATUS, PiperCan,
                        TAKEOVER_FIRMWARE, TEST_LINEAR_LIMIT_MM_S, UNCHANGED_PARAMETER, open_can)
from .piper_control import PIPER_CONTROL
from .piper_eef import EefForward
from .protocol import ident

COMMAND_AGE_NS = 250_000_000
LINEAR_TEST_IDLE_SECONDS = 65
CAN_SILENCE_SECONDS = 1
LOG = logging.getLogger(__name__)


class JointGate:
    def __init__(self, database, arm, *, gateway_database=None, robot_id=None):
        self.db = sqlite3.connect(database)
        self.db.execute("CREATE TABLE IF NOT EXISTS latch (id INTEGER PRIMARY KEY, generation INTEGER, request_id TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS linear_test_backup (id INTEGER PRIMARY KEY, previous INTEGER)")
        saved = self.db.execute("SELECT previous FROM linear_test_backup WHERE id=1").fetchone()
        self.previous_linear_limit = saved[0] if saved else None
        self.linear_test = None
        self.prepared_until = 0.0
        self.restore_after = time.monotonic() + .5
        self.ticket = self.db.execute("SELECT generation, request_id FROM latch WHERE id=1").fetchone()
        self.db.execute("CREATE TABLE IF NOT EXISTS held_pose (generation INTEGER, request_id TEXT, target TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS release_receipt (id INTEGER PRIMARY KEY, generation INTEGER, request_id TEXT)")
        receipt = self.db.execute("SELECT generation, request_id FROM release_receipt WHERE id=1").fetchone()
        self.locked = self.ticket is not None and receipt != self.ticket
        self.robot_id = robot_id
        self.gateway_database = gateway_database
        self.audit = None
        self.db.execute("CREATE TABLE IF NOT EXISTS gripper_command (id INTEGER PRIMARY KEY, effort INTEGER)")
        self.db.execute("CREATE TABLE IF NOT EXISTS gripper_hold (id INTEGER PRIMARY KEY, target INTEGER)")
        self.arm = arm
        self.can_state = "connecting"
        self.writes = asyncio.Lock()
        self.confirmed = None
        self.hold_target = None
        self.epoch = None
        self.permit_revoked_reason = None
        self.last_ns = 0
        self.forwarded = 0
        self.dropped = 0

    def saved_target(self, ticket):
        row = self.db.execute("SELECT target FROM held_pose WHERE generation=? AND request_id=?", ticket).fetchone()
        return tuple(json.loads(row[0])) if row else None

    def grip_target(self):
        row = self.db.execute("SELECT target FROM gripper_hold WHERE id=1").fetchone()
        return row[0] if row else None

    async def confirm_pose(self, arm, target, after):
        if not await arm.confirm_hold(target, after):
            return False
        grip = self.grip_target()
        if grip is None:
            return True
        # Confirm the actively controlled jaw stayed near the held opening across fresh feedback.
        for _ in range(3):
            sample = arm.feedback(GRIPPER)
            if (not sample or sample[0] <= after or abs(int.from_bytes(sample[1][:4], "big", signed=True)-grip) > 500):
                return False
            after = sample[0]
            await asyncio.sleep(.04)
        return True

    async def lock(self, ticket, *, takeover=False):
        if self.ticket and ticket[0] <= self.ticket[0]:
            return False
        self.prepared_until = 0.0
        self.linear_test = None
        self.revoke_permit("收到新的联锁停机请求")
        self.confirmed = self.hold_target = None
        with self.db:
            self.db.execute("DELETE FROM held_pose")
            self.db.execute("DELETE FROM release_receipt")
            self.db.execute("DELETE FROM gripper_hold")
            self.db.execute("INSERT OR REPLACE INTO latch VALUES(1,?,?)", ticket)
        self.ticket = ticket
        self.locked = True
        async with self.writes:
            arm = self.arm
            try:
                if takeover and arm.healthy():
                    takeover = False
                if takeover and (not arm.healthy(takeover=True)
                                 or await arm.read_firmware() != TAKEOVER_FIRMWARE
                                 or not await arm.takeover_stable()):
                    return False
                if self.ticket != ticket:
                    return False
                sent = time.monotonic()
                target = await asyncio.to_thread(arm.hold_position, takeover=takeover)
                if self.ticket != ticket:
                    return False
                grip = self.db.execute("SELECT effort FROM gripper_command WHERE id=1").fetchone()
                if grip:
                    sample = arm.feedback(GRIPPER)
                    if sample is None:
                        return False
                    opening = int.from_bytes(sample[1][:4], "big", signed=True)
                    await asyncio.to_thread(arm.move_gripper, opening, grip[0], True)
                    with self.db:
                        self.db.execute("INSERT OR REPLACE INTO gripper_hold VALUES(1,?)", (opening,))
            except (OSError, ValueError):
                return False
            if self.ticket != ticket:
                return False
            with self.db:
                self.db.execute("INSERT INTO held_pose VALUES(?,?,?)", (*ticket, json.dumps(target)))
            self.hold_target = target
        if not await self.confirm_pose(arm, target, sent) or self.ticket != ticket or self.arm is not arm:
            return False
        self.confirmed = ticket
        return True

    async def recheck(self, ticket):
        async with self.writes:
            if self.ticket != ticket or self.epoch:
                return False
            target = self.saved_target(ticket)
            if target is None:
                return False
            self.confirmed = None
            if not await self.confirm_pose(self.arm, target, time.monotonic()) or self.ticket != ticket:
                return False
            self.hold_target = target
            self.confirmed = ticket
            return True

    async def release(self, ticket, *, limited=None):
        async with self.writes:
            if self.confirmed != ticket or self.epoch or self.hold_target is None:
                return False
            if not await PIPER_CONTROL.ready_for_release(
                    confirm_hold=lambda: self.confirm_pose(self.arm, self.hold_target, time.monotonic())):
                return False
            if self.confirmed != ticket or self.ticket != ticket:
                return False
            if limited and time.monotonic() >= self.prepared_until:
                return False
            if limited is False or time.monotonic() >= self.prepared_until:
                self.prepared_until = 0.0
            with self.db:
                self.db.execute("DELETE FROM held_pose")
                self.db.execute("INSERT OR REPLACE INTO release_receipt VALUES(1,?,?)", ticket)
            self.locked = False
            if self.prepared_until:
                self.prepared_until = time.monotonic() + LINEAR_TEST_IDLE_SECONDS
            self.last_ns = time.monotonic_ns()
            self.epoch = secrets.token_hex(24)
            self.permit_revoked_reason = None
            self.hold_target = None
            return True

    def revoke_permit(self, reason):
        if self.epoch is not None:
            self.prepared_until = 0.0
            self.permit_revoked_reason = reason
            LOG.warning("PiPER 运动许可撤销 · %s", reason)
        self.epoch = None

    def gateway_allows_motion(self):
        # A stop may have been recorded while the USB adapter was unplugged.
        if self.gateway_database is None:
            return True
        try:
            if self.audit is None:
                uri = Path(self.gateway_database).resolve().as_uri() + "?mode=ro"
                self.audit = sqlite3.connect(uri, uri=True, timeout=0)
            active = self.audit.execute("SELECT generation, request_id, phase FROM interlocks WHERE robot_id=?",
                                       (self.robot_id,)).fetchone()
            if active:
                if active[:2] != self.ticket or active[2] != "releasing":
                    self.revoke_permit("网关有未解除的停机记录")
                return False
            if self.locked:
                # Legacy gates recorded the ticket but did not persist successful release.
                generation, request_id = self.ticket
                receipt = self.audit.execute(
                    "SELECT 1 FROM stops WHERE rowid=? AND robot_id=? AND request_id=? AND active=0 "
                    "AND EXISTS (SELECT 1 FROM events WHERE kind='interlock.released' AND robot_id=? AND request_id=?)",
                    (generation, self.robot_id, request_id, self.robot_id, request_id)).fetchone()
                if receipt:
                    with self.db:
                        self.db.execute("INSERT OR REPLACE INTO release_receipt VALUES(1,?,?)", self.ticket)
                    self.locked = False
            return True
        except sqlite3.Error:
            return False

    def permit(self):
        if not self.gateway_allows_motion():
            # Allow the gateway to finish committing an approved release, but never forward before it does.
            return None
        reason = self.arm.health_issue()
        if reason is not None:
            self.revoke_permit(reason)
        elif (self.epoch is None and not self.locked and self.previous_linear_limit is None
              and self.can_state == "receiving"):
            self.epoch = secrets.token_hex(24)
            self.last_ns = time.monotonic_ns()
            self.permit_revoked_reason = None
        return self.epoch

    async def prepare_linear_test(self, ticket):
        async with self.writes:
            if (self.epoch or self.ticket != ticket or self.confirmed != ticket or self.hold_target is None
                    or not await self.arm.confirm_hold(self.hold_target, time.monotonic())):
                raise web.HTTPConflict(text="请先在 Dashboard 保持姿势并锁定")
            if self.previous_linear_limit is not None:
                if self.ticket == ticket and self.prepared_until > time.monotonic():
                    return min(self.previous_linear_limit, TEST_LINEAR_LIMIT_MM_S)
                raise web.HTTPConflict(text="上次测试的原限速尚待恢复。可先普通放行，或保持锁定后再准备限速。")
            try:
                current = await self.arm.end_limits()
                previous = current[0]
                if not 0 < previous < UNCHANGED_PARAMETER:
                    raise OSError("无法确认原线速度上限")
                if self.ticket != ticket or self.confirmed != ticket:
                    raise web.HTTPConflict(text="锁定记录已变化")
                with self.db:
                    self.db.execute("INSERT INTO linear_test_backup VALUES(1,?)", (previous,))
                self.previous_linear_limit = previous
                cap = min(previous, TEST_LINEAR_LIMIT_MM_S)
                if cap != previous:
                    await self.arm.set_linear_limit(cap, current)
                if (self.ticket != ticket or self.confirmed != ticket
                        or not await self.arm.confirm_hold(self.hold_target, time.monotonic())
                        or self.ticket != ticket):
                    raise web.HTTPConflict(text="写入限速后未确认姿势保持，等待恢复原限速")
            except OSError as exc:
                raise web.HTTPServiceUnavailable(text=str(exc)) from exc
            self.prepared_until = time.monotonic() + 300
            return cap

    async def start_linear_test(self, epoch):
        async with self.writes:
            if not epoch or self.permit() != epoch:
                raise web.HTTPConflict(text="速度测试需要有效人工放行")
            if time.monotonic() >= self.prepared_until or self.previous_linear_limit is None:
                raise web.HTTPConflict(text="请在 Dashboard 锁定机械臂，并在人工审核窗口勾选「本次前移上限 10 mm/s」")
            cap = min(self.previous_linear_limit, TEST_LINEAR_LIMIT_MM_S)
            try:
                current = await self.arm.end_limits()
            except OSError as exc:
                raise web.HTTPServiceUnavailable(text=str(exc)) from exc
            # A limit readback and the six drive speeds arrive on independent CAN frames.
            # Wait for a settled interval, without retrying a parameter write or a move.
            deadline = time.monotonic() + 1.4
            stable_since = None
            while True:
                now = time.monotonic()
                if self.permit() != epoch:
                    reason = self.permit_revoked_reason or "放行记录已变化"
                elif now >= self.prepared_until:
                    reason = "本次限速准备已过期"
                elif current[0] != cap:
                    reason = f"末端限速回读为 {current[0]} mm/s，预期 {cap} mm/s"
                else:
                    if self.arm.motion_finished():
                        stable_since = now if stable_since is None else stable_since
                        if now - stable_since >= .2:
                            break
                    else:
                        stable_since = None
                    if now < deadline:
                        await asyncio.sleep(.02)
                        continue
                    status = self.arm.feedback(STATUS)
                    LOG.warning("PiPER 停稳核验 · 状态帧=%s 六轴停稳=%s", status, self.arm.rest())
                    reason = "机械臂尚未确认停稳，请检查现场和控制模式" if status else "主控状态反馈中断"
                LOG.warning("PiPER 前移启动被拒 · %s", reason)
                raise web.HTTPConflict(text=reason)
            self.prepared_until = 0.0
            test_id = secrets.token_hex(24)
            self.linear_test = (test_id, epoch, time.monotonic() + LINEAR_TEST_IDLE_SECONDS)
            return test_id, cap

    async def restore_linear_limit(self):
        async with self.writes:
            previous = self.previous_linear_limit
            if previous is None:
                return True
            if (self.epoch or self.linear_test or self.prepared_until or time.monotonic() < self.restore_after
                    or not self.arm.motion_finished()):
                return False
            try:
                current = await self.arm.end_limits()
                if current[0] != previous:
                    if current[0] != TEST_LINEAR_LIMIT_MM_S or not self.arm.motion_finished():
                        return False
                    await self.arm.set_linear_limit(previous, current)
            except OSError:
                return False
            with self.db:
                self.db.execute("DELETE FROM linear_test_backup WHERE id=1")
            self.previous_linear_limit = None
            return True

    async def finish_linear_test(self, test_id):
        if self.linear_test:
            if not secrets.compare_digest(self.linear_test[0], test_id):
                raise web.HTTPConflict(text="速度测试标识不匹配")
            self.revoke_permit("限速测试结束，恢复原限速")
            self.linear_test = None
            await asyncio.sleep(max(0, self.restore_after - time.monotonic()))
        return await self.restore_linear_limit()

    async def expire_linear_test(self):
        if self.prepared_until and time.monotonic() >= self.prepared_until:
            self.prepared_until = 0.0
            self.revoke_permit("限速准备已过期")
        if self.linear_test:
            _, epoch, deadline = self.linear_test
            if self.permit() == epoch and time.monotonic() < deadline:
                return
            self.linear_test = None
            self.revoke_permit("临时限速测试已超时")
        if self.previous_linear_limit is not None:
            await self.restore_linear_limit()

    async def forward(self, epoch, issued_ns, send, *args, test_id=None, grip_effort=None):
        async with self.writes:
            permit = self.permit()
            if (not permit or not secrets.compare_digest(epoch, permit) or issued_ns <= self.last_ns
                    or not 0 <= time.monotonic_ns() - issued_ns <= COMMAND_AGE_NS):
                self.dropped += 1
                raise web.HTTPConflict(text="运动锁定或指令已过期")
            if self.prepared_until or self.linear_test or test_id is not None:
                trial = self.linear_test
                if (not trial or not isinstance(test_id, str) or not secrets.compare_digest(test_id, trial[0])
                        or epoch != trial[1] or time.monotonic() >= trial[2]):
                    self.dropped += 1
                    raise web.HTTPConflict(text="需要有效的速度测试标识，或等待线速度上限恢复")
                self.linear_test = (trial[0], epoch, time.monotonic() + LINEAR_TEST_IDLE_SECONDS)
            self.last_ns = issued_ns
            if grip_effort is not None and grip_effort >= 0:
                with self.db:
                    self.db.execute("INSERT INTO gripper_command VALUES(1,?) ON CONFLICT(id) DO UPDATE "
                                    "SET effort=excluded.effort WHERE effort != excluded.effort", (grip_effort,))
            try:
                result = await asyncio.to_thread(send, *args)
            except ValueError as exc:
                raise web.HTTPConflict(text=str(exc)) from exc
            except (ImportError, OSError):
                self.revoke_permit("CAN 指令发送中断")
                raise web.HTTPServiceUnavailable(text="CAN 指令发送中断，运动许可已撤销")
            finally:
                if test_id is not None:
                    self.restore_after = time.monotonic() + .25
            if grip_effort == -1:
                with self.db:
                    self.db.execute("DELETE FROM gripper_command")
            self.forwarded += 1
            return result


async def watch_can(gate, interface):
    retry = 1
    while True:
        connection = ExitStack()
        try:
            opening = asyncio.create_task(asyncio.to_thread(connection.enter_context, open_can(interface)))
            try:
                arm = await asyncio.shield(opening)
            except asyncio.CancelledError:
                await asyncio.gather(opening, return_exceptions=True)
                raise
            async with gate.writes:
                gate.arm = arm
            deadline = time.monotonic() + CAN_SILENCE_SECONDS
            while time.monotonic() < deadline:
                gate.permit()
                if any(arm.feedback(frame) for frame in (STATUS, *MOTORS, *DRIVES)):
                    if gate.can_state != "receiving":
                        LOG.info("PiPER CAN 收到反馈 · %s", interface)
                    gate.can_state = "receiving"
                    deadline = time.monotonic() + CAN_SILENCE_SECONDS
                    retry = 1
                await asyncio.sleep(.05)
            LOG.warning("PiPER CAN 主控和六轴反馈均中断 · %s", interface)
        except OSError as exc:
            LOG.warning("无法连接 PiPER CAN · %s", exc)
        finally:
            async with gate.writes:
                gate.prepared_until = 0.0
                gate.revoke_permit("PiPER CAN 链路中断")
                gate.confirmed = gate.hold_target = None
                gate.arm = PiperCan(None)
                gate.can_state = "reconnecting"
            try:
                await asyncio.to_thread(connection.close)
            except OSError as exc:
                LOG.warning("关闭 PiPER CAN 连接失败 · %s", exc)
        await asyncio.sleep(retry)
        retry = min(retry * 2, 8)


def create_apps(gate, robot_id):
    eef = EefForward(gate)
    async def body(request):
        try:
            data = await request.json()
            if not isinstance(data, dict) or ident(data, "robot_id") != robot_id:
                raise ValueError("invalid robot_id")
            return data
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

    async def status(_request):
        sample = gate.arm.feedback(STATUS)
        return web.json_response({"robot_id": robot_id, "ticket": gate.ticket, "armed": bool(gate.permit()),
                                  "can_state": gate.can_state, "stop_latched": gate.locked,
                                  "hold_reference_known": bool(gate.ticket and gate.saved_target(gate.ticket) is not None),
                                  "hold_confirmed": gate.confirmed is not None and gate.confirmed == gate.ticket and gate.hold_target is not None,
                                  "permit_revoked_reason": gate.permit_revoked_reason,
                                  "max_forward_speed_pct": MAX_FORWARD_SPEED_PCT,
                                  "linear_test_capable": True,
                                  "linear_limit_restore_pending": gate.previous_linear_limit is not None and not gate.linear_test and not gate.prepared_until,
                                  "linear_limit_prepared": bool(gate.prepared_until),
                                  "control_mode": sample[1][0] if sample else None,
                                  "arm_status": sample[1][1] if sample else None,
                                  "teach_status": sample[1][3] if sample else None,
                                  "motion_status": sample[1][4] if sample else None,
                                  "joint_feedback": sum(gate.arm.feedback(motor) is not None for motor in MOTORS),
                                  "drives_enabled": gate.arm.drives_enabled(),
                                  "holding": gate.hold_target is not None and gate.arm.holding(gate.hold_target),
                                  "stationary": gate.arm.rest(), "pose": gate.arm.end_pose(), "forwarded": gate.forwarded,
                                  "dropped": gate.dropped}, headers={"Cache-Control": "no-store"})

    async def control(request):
        data = await body(request)
        try:
            request_id = ident(data, "request_id")
            generation = data.get("generation")
            if type(generation) is not int or not 0 < generation < 2**63:
                raise ValueError("invalid generation")
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        action = request.match_info["action"]
        ticket = (generation, request_id)
        if action == "prepare-limit":
            await gate.prepare_linear_test(ticket)
            return web.json_response({"robot_id": robot_id, "request_id": request_id, "generation": generation, "state": "prepared"})
        if action in ("lock", "takeover"):
            confirmed = await gate.lock(ticket, takeover=action == "takeover")
        elif action.startswith("release"):
            confirmed = await gate.release(ticket, limited={"release-limited": True, "release-ordinary": False}.get(action))
        else:
            confirmed = await gate.recheck(ticket)
        if not confirmed:
            if gate.ticket != ticket:
                raise web.HTTPConflict(text="锁定记录已变化，请刷新 Dashboard")
            status = gate.arm.feedback(STATUS)
            if not status:
                raise web.HTTPConflict(text="主控反馈中断，请等待 CAN 恢复")
            if status[1][0] == 2:
                raise web.HTTPConflict(text="主控仍在示教模式。结束示教后，点「保持姿势并锁定」并确认接管 CAN")
            if action == "release-limited" and time.monotonic() >= gate.prepared_until:
                raise web.HTTPConflict(text="本次限速尚未准备，请复核后在审核窗口重新勾选限速")
            if not gate.arm.drives_enabled():
                raise web.HTTPConflict(text="六轴驱动未全部确认使能，请核对设备反馈")
            raise web.HTTPConflict(text="原保持姿势未经确认，请复核现场姿势")
        return web.json_response({"robot_id": robot_id, "request_id": request_id, "generation": generation,
                                  "state": "released" if action.startswith("release") else "locked"})

    async def epoch(request):
        await body(request)
        permit = gate.permit()
        if not permit:
            raise web.HTTPConflict(text="运动锁定")
        return web.json_response({"epoch": permit, "clock_ns": time.monotonic_ns()}, headers={"Cache-Control": "no-store"})

    def command_stamp(data):
        token, stamp = data.get("epoch"), data.get("issued_ns")
        if not isinstance(token, str) or len(token) != 48 or not token.isascii() or type(stamp) is not int:
            raise web.HTTPBadRequest(text="无效的运动许可或时间戳")
        return token, stamp

    async def joint(request):
        data = await body(request)
        token, stamp = command_stamp(data)
        joints, speed = data.get("joints_mdeg"), data.get("speed_pct")
        if (type(speed) is not int or not 1 <= speed <= 100
                or not isinstance(joints, list) or len(joints) != 6 or not all(
                    type(q) is int and lo <= q <= hi for q, (lo, hi) in zip(joints, JOINT_LIMITS))):
            raise web.HTTPBadRequest(text="无效的关节指令")
        installation = data.get("installation", 0)
        if type(installation) is not int or installation not in range(5):
            raise web.HTTPBadRequest(text="无效的安装方向")
        await gate.forward(token, stamp, gate.arm.move_joints, joints, speed, installation)
        return web.json_response({"state": "dispatched"})

    async def feedback(request):
        await body(request)
        gripper = gate.arm.feedback(GRIPPER)
        joints = gate.arm.positions(JOINTS)
        if joints is None:
            raise web.HTTPServiceUnavailable(text="六轴关节位置反馈未就绪")
        return web.json_response({"joints_mdeg": joints, "drives_enabled": gate.arm.drives_enabled(),
                                  "opening_um": int.from_bytes(gripper[1][:4], "big", signed=True) if gripper else None,
                                  "clock_ns": time.monotonic_ns()})

    async def gripper(request):
        data = await body(request)
        token, stamp = command_stamp(data)
        opening, effort, enabled = data.get("opening_um"), data.get("effort_mnm"), data.get("enabled", True)
        if (type(opening) is not int or not 0 <= opening <= 100000 or type(effort) is not int
                or not 0 <= effort <= 5000 or type(enabled) is not bool or (not enabled and effort)):
            raise web.HTTPBadRequest(text="无效的夹爪指令")
        await gate.forward(token, stamp, gate.arm.move_gripper, opening, effort, enabled,
                           grip_effort=effort if enabled else -1)
        return web.json_response({"state": "dispatched"})

    async def disable_supported(request):
        data = await body(request)
        token, stamp = command_stamp(data)
        def disable_at_rest():
            if not gate.arm.rest():
                raise ValueError("机械臂尚未停稳")
            gate.arm.send(0x471, bytes((7, 1, 0, 0, 0, 0, 0, 0)))
        await gate.forward(token, stamp, disable_at_rest)
        return web.json_response({"state": "dispatched"})

    async def forward(request):
        data = await body(request)
        token, stamp = command_stamp(data)
        step = data.get("step_mm")
        if type(step) is not int or not 1 <= step <= 5:
            raise web.HTTPBadRequest(text="前移范围为 1–5 mm")
        speed = data.get("speed_pct", DEFAULT_FORWARD_SPEED_PCT)
        if type(speed) is not int or not 1 <= speed <= MAX_FORWARD_SPEED_PCT:
            raise web.HTTPBadRequest(text=f"前移速度需要为 1–{MAX_FORWARD_SPEED_PCT}% 的整数")
        target = await gate.forward(token, stamp, gate.arm.move_forward, step, speed, test_id=data.get("test_id"))
        return web.json_response({"state": "dispatched", "target_x_um": target})

    async def eef_forward(request):
        data = await body(request)
        token, stamp = command_stamp(data)
        if request.match_info["action"] == "plan":
            result = await eef.prepare(token, data.get("test_id"))
        else:
            result = await eef.step(data, token, stamp)
        return web.json_response(result)

    async def prepare_linear_test(request):
        data = await body(request)
        try:
            ticket = (data.get("generation"), ident(data, "request_id"))
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        if type(ticket[0]) is not int:
            raise web.HTTPBadRequest(text="需要锁定记录")
        cap = await gate.prepare_linear_test(ticket)
        return web.json_response({"linear_limit_mm_s": cap})

    async def start_linear_test(request):
        data = await body(request)
        test_id, cap = await gate.start_linear_test(ident(data, "epoch"))
        return web.json_response({"test_id": test_id, "linear_limit_mm_s": cap})

    async def finish_linear_test(request):
        data = await body(request)
        restored = await gate.finish_linear_test(ident(data, "test_id"))
        return web.json_response({"restored": restored})

    control_app = web.Application(client_max_size=4096)
    control_app.router.add_get("/interlock/status", status)
    control_app.router.add_post("/interlock/{action:lock|takeover|release|release-limited|release-ordinary|recheck|prepare-limit}", control)
    control_app.router.add_post("/interlock/hold/{action:lock|takeover|release|recheck}", control)
    motion_app = web.Application(client_max_size=4096)
    motion_app.router.add_post("/motion/linear-test/prepare", prepare_linear_test)
    motion_app.router.add_post("/motion/epoch", epoch)
    motion_app.router.add_post("/motion/joint", joint)
    motion_app.router.add_post("/motion/feedback", feedback)
    motion_app.router.add_post("/motion/gripper", gripper)
    motion_app.router.add_post("/motion/disable-supported", disable_supported)
    motion_app.router.add_post("/motion/forward", forward)
    motion_app.router.add_post("/motion/eef-forward/{action:plan|step}", eef_forward)
    motion_app.router.add_post("/motion/linear-test", start_linear_test)
    motion_app.router.add_post("/motion/linear-test/finish", finish_linear_test)
    return control_app, motion_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("interface", "robot-id", "socket", "motion-socket", "database"):
        parser.add_argument(f"--{field}", required=True)
    parser.add_argument("--gateway-database", help="对应网关的审计库，默认与 latch 同目录的 gateway.sqlite3")
    args = parser.parse_args()
    paths = (args.socket, args.motion_socket, args.database)
    if not all(Path(path).is_absolute() for path in paths) or len(set(map(os.path.realpath, paths))) != len(paths):
        parser.error("控制 Socket、运动 Socket 和数据库需要不同的绝对路径")
    try:
        ident(vars(args), "robot_id")
    except ValueError as exc:
        parser.error(str(exc))
    os.umask(0o077)
    with open(args.database + ".owner", "a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        gate = JointGate(args.database, PiperCan(None), robot_id=args.robot_id,
                         gateway_database=args.gateway_database or Path(args.database).with_name("gateway.sqlite3"))
        control_app, motion_app = create_apps(gate, args.robot_id)

        async def motion_site(_app):
            runner = web.AppRunner(motion_app)
            await runner.setup()

            async def recover_limits():
                while True:
                    await gate.expire_linear_test()
                    await asyncio.sleep(.5)

            watchdogs = (asyncio.create_task(watch_can(gate, args.interface)), asyncio.create_task(recover_limits()))
            try:
                await web.UnixSite(runner, args.motion_socket).start()
                yield
            finally:
                for watchdog in watchdogs:
                    watchdog.cancel()
                await asyncio.gather(*watchdogs, return_exceptions=True)
                await runner.cleanup()

        control_app.cleanup_ctx.append(motion_site)
        try:
            web.run_app(control_app, path=args.socket, shutdown_timeout=2)
        finally:
            if gate.audit is not None:
                gate.audit.close()
            gate.db.close()


if __name__ == "__main__":
    main()
