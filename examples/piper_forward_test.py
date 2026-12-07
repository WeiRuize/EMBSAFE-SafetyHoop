"""Check PiPER's locked forward path or measure guarded travel along base +X."""

import argparse
import asyncio
import json
import sys
import time
from contextlib import AsyncExitStack

from aiohttp import ClientError, ClientSession, ClientTimeout, UnixConnector

from safetyhoop.piper_can import DEFAULT_FORWARD_SPEED_PCT, MAX_FORWARD_SPEED_PCT, TEST_LINEAR_LIMIT_MM_S

STEP_TIMEOUT_SECONDS = 60
PROGRESS_TIMEOUT_SECONDS = 20
PROGRESS_UM = 100
SETTLE_SECONDS = .2
POSE_GAP_SECONDS = .5


def motion_pose(snapshot, *, during_move=False):
    arm_status = snapshot["arm_status"]
    if arm_status == 0x04:
        raise RuntimeError("PiPER 主控报告目标关节角超限（0x04），请核对目标姿态和设备限位")
    if arm_status is None:
        message = ("PiPER CAN 正在自动重连，运动许可已关闭"
                   if snapshot.get("can_state") in {"connecting", "reconnecting"}
                   else "PiPER 主控状态反馈中断")
        raise RuntimeError(message)
    if arm_status != 0:
        raise RuntimeError(f"PiPER 主控状态异常（0x{arm_status:02X}）")
    if not snapshot["armed"]:
        mode = snapshot["control_mode"]
        if snapshot.get("stop_latched") is False:
            detail = "等待控制模式、六轴反馈和网关就绪，无急停时自动放行"
        else:
            detail = ("请在 Dashboard 核验 CAN 接管和当前锁定，再审核放行" if mode == 2 else
                      "请在 Dashboard 核验当前锁定并审核放行")
        reason = snapshot.get("permit_revoked_reason")
        if reason:
            detail = reason if during_move else f"{detail}（上次撤销原因 · {reason}）"
        raise RuntimeError(f"当前没有运动许可 · {detail}")
    if snapshot["pose"] is None and not during_move:
        raise RuntimeError("PiPER 末端位姿反馈中断")
    return snapshot["pose"]


async def exercise(args):
    timeout = ClientTimeout(total=3)
    async with (ClientSession(connector=UnixConnector(path=args.control_socket), timeout=timeout) as control,
                ClientSession(connector=UnixConnector(path=args.motion_socket), timeout=timeout) as motion,
                AsyncExitStack() as cleanup):
        test_id = None
        async def status():
            async with control.get("http://localhost/interlock/status") as response:
                response.raise_for_status()
                snapshot = await response.json()
            if snapshot["robot_id"] != args.robot_id:
                raise RuntimeError("控制器目标与 robot-id 不一致")
            return snapshot

        async def forward(epoch, step, issued_ns=None):
            payload = {"robot_id": args.robot_id, "epoch": epoch,
                       "issued_ns": time.monotonic_ns() if issued_ns is None else issued_ns,
                       "step_mm": step, "speed_pct": args.speed_pct}
            if test_id is not None:
                payload["test_id"] = test_id
            return await motion.post("http://localhost/motion/forward", json=payload)

        async def finish_test():
            try:
                async with motion.post("http://localhost/motion/linear-test/finish", json={
                    "robot_id": args.robot_id, "test_id": test_id,
                }) as response:
                    finished = response.status == 200
                    restored = finished and (await response.json())["restored"]
                if finished and not restored:
                    deadline = time.monotonic() + 2
                    while time.monotonic() < deadline:
                        await asyncio.sleep(.2)
                        if (await status()).get("linear_limit_restore_pending") is False:
                            restored = True
                            break
            except (ClientError, OSError, ValueError):
                restored = False
            if not restored:
                print("原限速待恢复。可在 Dashboard 查看，确认保持姿势后可普通审核放行", file=sys.stderr)

        locked_stamp = time.monotonic_ns()
        before = await status()
        if getattr(args, "prepare_limit", False):
            if not before["ticket"] or before["armed"]:
                raise RuntimeError("请先在 Dashboard 保持姿势并锁定")
            generation, request_id = before["ticket"]
            async with motion.post("http://localhost/motion/linear-test/prepare", json={
                "robot_id": args.robot_id, "generation": generation, "request_id": request_id,
            }) as response:
                if response.status != 200:
                    raise RuntimeError(await response.text())
                return {"result": "prepared_locked", "locked_issued_ns": locked_stamp, **await response.json()}
        if not args.execute:
            if not before["ticket"] or before["armed"] or not before.get("holding"):
                raise RuntimeError("需要 Dashboard 锁定记录和六轴保持姿势反馈")
            for _ in range(10):
                async with await forward("0" * 48, args.step_mm) as response:
                    if response.status != 409:
                        raise RuntimeError(f"锁定时应拒绝前移，实际返回 {response.status}")
                await asyncio.sleep(.05)
            after = await status()
            if (after["ticket"] != before["ticket"] or after["armed"] or not after.get("holding")
                    or after["forwarded"] != before["forwarded"] or after["dropped"] - before["dropped"] != 10):
                raise RuntimeError("锁定状态或转发计数与预期不符")
            return {"result": "locked", "rejected": 10, "forwarded": 0}

        ticket = before["ticket"]
        limited = getattr(args, "linear_limit_mm_s", None) is not None or before.get("linear_limit_prepared")
        motion_pose(before, during_move=True)
        async with motion.post("http://localhost/motion/epoch", json={"robot_id": args.robot_id}) as response:
            response.raise_for_status()
            epoch = (await response.json())["epoch"]
        ready_deadline = time.monotonic() + 1.4
        while True:
            before = await status()
            pose = motion_pose(before, during_move=True)
            if before["ticket"] != ticket:
                raise RuntimeError("锁定记录已变化，已取消本次前移")
            if before["stationary"] and before["motion_status"] == 0 and pose:
                break
            if time.monotonic() >= ready_deadline:
                raise RuntimeError(f"启动前未确认停稳和末端位姿 · 运动状态={before['motion_status']}，"
                                   f"六轴停稳={before['stationary']}，有位姿={pose is not None}")
            await asyncio.sleep(.02)
        start_x, start_y, start_z, *_ = pose
        speed_limit = before.get("max_forward_speed_pct", DEFAULT_FORWARD_SPEED_PCT)
        if args.speed_pct > speed_limit:
            raise RuntimeError(f"当前 CAN 服务只支持最高 {speed_limit}% 前移速度，请先部署速度参数更新")
        if limited:
            if not before.get("linear_test_capable"):
                raise RuntimeError("当前 PiPER CAN 服务未加载本次线速度上限功能")
            async with motion.post("http://localhost/motion/linear-test", json={
                "robot_id": args.robot_id, "epoch": epoch,
            }) as response:
                if response.status != 200:
                    raise RuntimeError(f"限速前移未启动 · {await response.text()}")
                trial = await response.json()
            test_id = trial["test_id"]
            cleanup.push_async_callback(finish_test)
            print(f"本次原厂末端线速度上限：{trial['linear_limit_mm_s']} mm/s", file=sys.stderr)
        goal_x = start_x + (args.travel_mm or args.step_mm) * 1000
        if getattr(args, "check_stale_ns", None) is not None:
            async with await forward(epoch, args.step_mm, args.check_stale_ns) as response:
                if response.status != 409:
                    raise RuntimeError(f"旧指令应被拒绝，实际 HTTP {response.status}，已中止新指令")
            checked = await status()
            if (not checked["armed"] or checked["forwarded"] != before["forwarded"]
                    or checked["dropped"] != before["dropped"] + 1):
                raise RuntimeError("未确认旧指令拦截计数，已中止新指令")
            print("放行前旧指令 HTTP 409，拦截 +1、转发 +0", file=sys.stderr)
        planned_steps = ((args.travel_mm + args.step_mm - 1) // args.step_mm) if args.travel_mm else 1
        deadline = time.monotonic() + (max(180, planned_steps * STEP_TIMEOUT_SECONDS) if args.travel_mm
                                       else STEP_TIMEOUT_SECONDS)
        after, x, steps = before, start_x, 0
        while goal_x - x > 500:
            if deadline <= time.monotonic():
                raise RuntimeError(f"长距离验证超时，最后确认位移 {(x - start_x) / 1000:.2f} mm")
            if not after["armed"] or not after["stationary"] or after["motion_status"] != 0 or not after["pose"]:
                raise RuntimeError("运动许可、停稳或位姿反馈失效，已中止后续指令")
            step = min(args.step_mm, max(1, round((goal_x - x) / 1000)))
            segment_start = x
            async with await forward(epoch, step) as response:
                if response.status != 200:
                    raise RuntimeError(f"第 {steps + 1} 段被拒绝 · {response.status} · {await response.text()}")
                target_x = (await response.json())["target_x_um"]
            steps += 1
            sent_at = time.monotonic()
            step_deadline = min(deadline, sent_at + STEP_TIMEOUT_SECONDS)
            progress_deadline = sent_at + PROGRESS_TIMEOUT_SECONDS
            progress_x = segment_start
            settled_since = None
            last_pose_at = sent_at
            while time.monotonic() < step_deadline:
                after = await status()
                if after["arm_status"] == 0x04:
                    raise RuntimeError(f"第 {steps} 段已下发，目标 X={target_x / 1000:.2f} mm。"
                                       "主控回报目标角度超限（0x04），已停止发送后续段")
                pose = motion_pose(after, during_move=True)
                if after["forwarded"] != before["forwarded"] + steps:
                    raise RuntimeError("检测到测试之外的运动指令，已中止后续指令")
                now = time.monotonic()
                if pose is None:
                    settled_since = None
                    if now - last_pose_at >= POSE_GAP_SECONDS:
                        raise RuntimeError(f"PiPER 末端位姿反馈中断至少 {POSE_GAP_SECONDS:g} 秒，已停止发送后续段")
                    await asyncio.sleep(.05)
                    continue
                last_pose_at = now
                x, y, z, *_ = pose
                if x < segment_start - 1000 or x > target_x + 1000 or abs(y - start_y) > 1500 or abs(z - start_z) > 1500:
                    raise RuntimeError("末端超出测试轨迹容差，已中止后续指令")
                if x - progress_x >= PROGRESS_UM:
                    progress_x = x
                    progress_deadline = now + PROGRESS_TIMEOUT_SECONDS
                if after["stationary"] and after["motion_status"] == 0 and x - segment_start >= 500:
                    settled_since = now if settled_since is None else settled_since
                    if now - settled_since >= SETTLE_SECONDS:
                        break
                else:
                    settled_since = None
                    if now >= progress_deadline:
                        raise RuntimeError(f"第 {steps} 段连续 {PROGRESS_TIMEOUT_SECONDS:g} 秒无有效前移，"
                                           f"目标 X={target_x / 1000:.2f} mm，实测 X={x / 1000:.2f} mm。"
                                           "已停止发送后续段")
                await asyncio.sleep(.05)
            else:
                raise RuntimeError(f"第 {steps} 段在时限内未确认到位、停稳和有效位移，"
                                   f"目标 X={target_x / 1000:.2f} mm，实测 X={x / 1000:.2f} mm。"
                                   "已停止发送后续段")
            if not args.travel_mm:
                break
        if abs(x - goal_x) > 1000:
            raise RuntimeError(f"最终位移 {(x - start_x) / 1000:.2f} mm 超出目标容差")
        return {"result": "reached", "forward_mm": round((x - start_x) / 1000, 2), "steps": steps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--robot-id", default="piper-lab")
    parser.add_argument("--control-socket", required=True)
    parser.add_argument("--motion-socket", required=True)
    parser.add_argument("--step-mm", type=int, choices=range(1, 6), default=5)
    parser.add_argument("--speed-pct", type=int, choices=range(1, MAX_FORWARD_SPEED_PCT + 1),
                        default=DEFAULT_FORWARD_SPEED_PCT, help="PiPER Move L speed percentage")
    parser.add_argument("--linear-limit-mm-s", type=int, choices=(TEST_LINEAR_LIMIT_MM_S,),
                        help="temporary controller-side linear speed limit for this test")
    parser.add_argument("--travel-mm", type=int, help="total +X travel, verified in individual segments")
    parser.add_argument("--execute", action="store_true", help="move after on-site reset and human approval")
    parser.add_argument("--prepare-limit", action="store_true", help="锁定时准备本次 10 mm/s 临时上限")
    parser.add_argument("--check-stale-ns", type=int, help="用准备阶段返回的 locked_issued_ns 验证旧指令被拒")
    args = parser.parse_args()
    if args.prepare_limit and args.execute:
        parser.error("--prepare-limit 与 --execute 分别在放行前后使用")
    if args.check_stale_ns is not None and (not args.execute or not 0 < args.check_stale_ns < time.monotonic_ns() - 250_000_000):
        parser.error("--check-stale-ns 需要本机准备阶段的过期时间戳和 --execute")
    if args.travel_mm is not None and (not args.execute or not 1 <= args.travel_mm <= 300):
        parser.error("--travel-mm requires --execute and a distance within 1–300 mm")
    if args.linear_limit_mm_s is not None and not args.execute:
        parser.error("--linear-limit-mm-s requires --execute")
    try:
        print(json.dumps(asyncio.run(exercise(args)), ensure_ascii=False))
    except (ClientError, OSError, RuntimeError) as exc:
        parser.exit(1, f"PiPER 前移检查未通过 · {exc}\n")


if __name__ == "__main__":
    main()
