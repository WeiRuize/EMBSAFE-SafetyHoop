"""Verify the Dashboard and PiPER interlock on virtual CAN, or read a live gate's status."""

import argparse
import asyncio
import base64
import json
import ssl
import struct
import subprocess
import tempfile
import time
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import ClientSession, ClientTimeout, TCPConnector, UnixConnector, web
from aiohttp.test_utils import TestServer

from examples.piper_forward_test import exercise as exercise_forward
from safetyhoop.piper_can import (DRIVES, END_LIMITS_FEEDBACK, END_LIMITS_QUERY, END_LIMITS_SET, FIRMWARE,
                                 JOINTS, MOTORS, POSE, STATUS, TAKEOVER_FIRMWARE, UNCHANGED_PARAMETER, PiperCan)
from safetyhoop.piper_gate import JointGate, create_apps
from safetyhoop.security import server_tls
from safetyhoop.server import GATEWAY, create_app

ROBOT = "piper-test"


def expect(condition, detail):
    if not condition:
        raise RuntimeError(detail)


async def exercise():
    from can import Bus, Message, Notifier

    with tempfile.TemporaryDirectory(prefix="piper-test-", dir="/tmp") as tmp, \
            Bus(interface="virtual", channel=tmp, ignore_config=True) as host, \
            Bus(interface="virtual", channel=tmp, ignore_config=True) as device:
        directory = Path(tmp)
        cert, key = directory / "test.crt", directory / "test.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-nodes", "-days", "1",
                        "-pkeyopt", "ec_paramgen_curve:prime256v1", "-subj", "/CN=virtual-piper",
                        "-addext", "subjectAltName=IP:127.0.0.1", "-out", str(cert), "-keyout", str(key)],
                       check=True, capture_output=True, timeout=10)
        arm = PiperCan(host)
        gate = JointGate(directory / "latch.db", arm)
        notifier = Notifier(host, [arm.receive], timeout=.02)
        frames = []
        enabled = True
        speed = 0
        partial_next_move = False
        pose_gap_next_move = 0
        control_mode, teach_status = 2, 2
        firmware = b"S-V1.8-2"
        original_limits = (1200, 1500, 1800, 2100)
        limits = list(original_limits)
        original = positions = (1000, 16000, -50000, 0, 0, 4000)
        firmware_request = (FIRMWARE, b"\x01" + bytes(7))
        hold_frames = [(0x151, bytes((1, 1, 3, 0, 0, 0, 0, 0)))] + [
            (0x155 + i // 2, struct.pack(">ii", *positions[i:i + 2])) for i in range(0, 6, 2)]

        async def plant():
            nonlocal control_mode, partial_next_move, pose_gap_next_move
            x = 230_000
            mode = 2
            delayed_move = None
            resume_drives_at = 0
            resume_pose_at = 0
            while True:
                while (frame := device.recv(0)) is not None:
                    frames.append((frame.arbitration_id, bytes(frame.data)))
                    if frame.arbitration_id == FIRMWARE:
                        device.send(Message(arbitration_id=FIRMWARE, is_extended_id=False, data=firmware))
                    if frame.arbitration_id == END_LIMITS_QUERY:
                        device.send(Message(arbitration_id=END_LIMITS_FEEDBACK, is_extended_id=False,
                                            data=struct.pack(">4H", *limits)))
                    if frame.arbitration_id == END_LIMITS_SET:
                        expect(gate.epoch is None, "limit write while movement permitted")
                        resume_drives_at = time.monotonic() + .282
                        for index, value in enumerate(struct.unpack(">4H", frame.data)):
                            if value != UNCHANGED_PARAMETER:
                                limits[index] = value
                    if frame.arbitration_id == 0x151:
                        control_mode = frame.data[0]
                        mode = frame.data[1]
                        if mode == 1:
                            delayed_move = None
                    if frame.arbitration_id == 0x152:
                        target = struct.unpack_from(">i", frame.data)[0]
                        if pose_gap_next_move:
                            resume_pose_at = time.monotonic() + pose_gap_next_move
                            pose_gap_next_move = 0
                        if partial_next_move:
                            delayed_move = (time.monotonic(), x, target - 2000)
                            partial_next_move = False
                        else:
                            x = target
                if delayed_move:
                    started, start_x, final_x = delayed_move
                    progress = min(1, (time.monotonic() - started) / 5.2)
                    x = start_x + round((final_x - start_x) * progress)
                    if progress == 1:
                        delayed_move = None
                device.send(Message(arbitration_id=STATUS, is_extended_id=False,
                                    data=bytes((control_mode, 0, mode, teach_status,
                                                int(control_mode == 2 or delayed_move is not None), 0, 0, 0))))
                for motor in MOTORS:
                    device.send(Message(arbitration_id=motor, is_extended_id=False,
                                        data=struct.pack(">h6x", speed)))
                for drive in DRIVES if time.monotonic() >= resume_drives_at else ():
                    device.send(Message(arbitration_id=drive, is_extended_id=False,
                                        data=bytes((0, 0, 0, 0, 0, 0x40 if enabled else 0, 0, 0))))
                for i, frame_id in enumerate(JOINTS):
                    device.send(Message(arbitration_id=frame_id, is_extended_id=False,
                                        data=struct.pack(">ii", *positions[i * 2:i * 2 + 2])))
                if time.monotonic() >= resume_pose_at:
                    for frame_id, pair in zip(POSE, ((x, 0), (200_000, 0), (90_000, 0))):
                        device.send(Message(arbitration_id=frame_id, is_extended_id=False,
                                            data=struct.pack(">ii", *pair)))
                await asyncio.sleep(.01)

        plant_task = asyncio.create_task(plant())
        try:
            async with AsyncExitStack() as stack:
                control_sock, motion_sock = (str(directory / f"{name}.sock") for name in ("control", "motion"))
                for app, path in zip(create_apps(gate, ROBOT), (control_sock, motion_sock)):
                    runner = web.AppRunner(app)
                    await runner.setup()
                    stack.push_async_callback(runner.cleanup)
                    await web.UnixSite(runner, path).start()
                app = create_app(config={
                    "hoop": {"peer_id": "hoop-test", "robot_id": ROBOT, "certificate_sha256": "a" * 64},
                    "robot": {"model": "piper", "id": ROBOT, "interface": "virtual",
                              "interlock_scope": "piper_joint_can", "interlock_socket": control_sock},
                }, password="only-for-virtual-test")
                server = TestServer(app, scheme="https")
                await server.start_server(ssl=server_tls(cert, key))
                stack.push_async_callback(server.close)
                origin = str(server.make_url("/")).rstrip("/")
                credentials = base64.b64encode(b"operator:only-for-virtual-test").decode("ascii")
                dashboard = await stack.enter_async_context(ClientSession(
                    headers={"Authorization": f"Basic {credentials}", "Origin": origin},
                    connector=TCPConnector(ssl=ssl.create_default_context(cafile=cert)), timeout=ClientTimeout(total=6)))
                motion = await stack.enter_async_context(ClientSession(connector=UnixConnector(path=motion_sock)))
                control = await stack.enter_async_context(ClientSession(connector=UnixConnector(path=control_sock)))

                async def post(client, url, payload, code):
                    async with client.post(url, json={"robot_id": ROBOT, **payload}) as response:
                        expect(response.status == code, f"{url} returned {response.status}, expected {code}")
                        return await response.json() if response.content_type == "application/json" else None

                async def api(kind, payload, code):
                    return await post(dashboard, origin + "/api/" + kind, payload, code)

                async def stop_receipt(payload):
                    challenge = await api("stop-challenge", payload, 200)
                    stop = await api("stop", {**payload, "nonce": challenge["nonce"]}, 202)
                    return await app[GATEWAY].state.wait_stop(stop)

                async def command(epoch, stamp, code):
                    await post(motion, "http://localhost/motion/joint",
                               {"epoch": epoch, "issued_ns": stamp, "joints_mdeg": [1000, 1000, -1000, 0, 0, 0],
                                "speed_pct": 3}, code)

                async with dashboard.ws_connect(origin + "/ws/dashboard") as ws:
                    for _ in range(8):
                        robot, = (await ws.receive_json(timeout=2))["robots"]
                        if (robot.get("motion_feedback") or {}).get("control_mode") == 2:
                            break
                    else:
                        raise RuntimeError("The gateway did not report the controller mode")
                    expect(robot["motion_capabilities"] == {"takeover": True, "position_hold": True, "recheck": True, "linear_limit_mm_s": 10},
                           "The gateway did not advertise the PiPER control profile")
                    expect(robot["motion_feedback"]["armed"] is False, "The dashboard reported incorrect permission")
                async with control.get("http://localhost/interlock/status") as response:
                    status = await response.json()
                    expect(response.status == 200 and status["joint_feedback"] == 6 and
                           status["control_mode"] == 2 and status["teach_status"] == 2 and
                           status["max_forward_speed_pct"] == 6,
                           "Startup status did not follow live CAN feedback")
                expect(not frames and not status["armed"], "Starting the service or polling status sent CAN data")
                print("PASS · 服务启动后读取 CAN 模式反馈，示教结束也不会自动发 CAN 指令")
                receipt = await stop_receipt({"request_id": "hold-in-teach-mode"})
                expect(receipt["state"] == "unknown" and not frames, "A normal stop automatically switched the mode")

                ticket = {"request_id": "virtual-stop"}
                await post(motion, "http://localhost/motion/epoch", {}, 409)
                await post(control, "http://localhost/interlock/lock", {**ticket, "generation": 1}, 409)
                enabled = False
                control_mode, teach_status = 1, 0
                await asyncio.sleep(.05)
                receipt = await stop_receipt({"request_id": "disabled-drives"})
                expect(receipt["state"] == "unknown" and not frames, "Disabled drives received hold data")
                enabled = True
                control_mode, teach_status = 2, 1
                await asyncio.sleep(.05)
                takeover = {"takeover": True, "confirmed": True}
                await api("stop-challenge", {**ticket, "takeover": True}, 400)
                ordinary = await api("stop-challenge", ticket, 200)
                await api("stop", {**ticket, **takeover, "nonce": ordinary["nonce"]}, 403)
                recording = await stop_receipt({**takeover, "request_id": "active-teach"})
                expect(recording["state"] == "unknown" and not frames, "Sent CAN data during teaching")
                teach_status = 2
                speed = 20
                await asyncio.sleep(.05)
                moving = await stop_receipt({**takeover, "request_id": "moving-after-teach"})
                expect(moving["state"] == "unknown" and not frames, "Sent CAN data while a motor was moving")
                await api("release-challenge", {"request_id": "moving-after-teach"}, 409)
                speed = 0
                await asyncio.sleep(.05)
                unsupported = await stop_receipt({**takeover, "request_id": "unsupported-firmware"})
                expect(unsupported["state"] == "unknown" and frames == [firmware_request],
                       "Sent motion data to an unverified firmware")
                frames.clear()
                firmware = TAKEOVER_FIRMWARE.encode("ascii")
                receipt = await stop_receipt({**ticket, **takeover})
                expect(receipt["state"] == "interlock_ack", receipt["detail"])
                expect(control_mode == 1 and not gate.permit(), "CAN takeover also released movement")
                hold_frames.insert(0, firmware_request)
                print("PASS · 未到达旧目标但已停稳可接管，实测仍运动时禁止接管，接管后仍锁定运动")
                args = SimpleNamespace(control_socket=control_sock, motion_socket=motion_sock, robot_id=ROBOT,
                                       step_mm=5, speed_pct=6, travel_mm=None, execute=False)
                expect((await exercise_forward(args))["rejected"] == 10, "Locked forward test failed")
                old_stamp = time.monotonic_ns()
                for _ in range(10):
                    await command("0" * 48, time.monotonic_ns(), 409)
                expect(frames == hold_frames, "Unexpected CAN writes while locked")
                print("PASS · 只下发实测六轴角度用于保持姿势，连续前移指令被拦截")

                review = {**ticket, "confirmed": True, "note": "virtual test"}
                enabled = False
                await asyncio.sleep(.05)
                challenge = await api("release-challenge", ticket, 200)
                await api("release", {**review, "nonce": challenge["nonce"]}, 409)
                await post(motion, "http://localhost/motion/epoch", {}, 409)
                enabled = True
                positions = (original[0] + 1000, *original[1:])
                await api("recheck", ticket, 409)
                positions = original
                await api("recheck", ticket, 200)
                challenge = await api("release-challenge", ticket, 200)
                await api("release", {**review, "nonce": challenge["nonce"]}, 200)
                permit = await post(motion, "http://localhost/motion/epoch", {}, 200)
                expect(frames == hold_frames, "Review sent a reset or motion frame")
                await post(motion, "http://localhost/motion/forward", {"epoch": permit["epoch"],
                           "issued_ns": time.monotonic_ns(), "step_mm": 5, "speed_pct": 7}, 400)
                expect(frames == hold_frames, "An over-limit forward speed reached CAN")
                await command("0" * 48, time.monotonic_ns(), 409)
                await command(permit["epoch"], old_stamp, 409)
                stamp = time.monotonic_ns()
                await command(permit["epoch"], stamp, 200)
                await command(permit["epoch"], stamp, 409)
                await asyncio.sleep(.05)
                expect([frame_id for frame_id, _ in frames[len(hold_frames):]] == [0x151, 0x155, 0x156, 0x157],
                       f"Unexpected CAN frames: {frames}")
                args.execute = True
                expect((await exercise_forward(args))["forward_mm"] == 5, "SDK Move L test failed")
                expect([frame_id for frame_id, _ in frames[-4:]] == [0x151, 0x152, 0x153, 0x154],
                       f"Unexpected SDK Move L frames: {frames}")
                expect(frames[-4][1] == bytes((1, 2, 6, 0, 0, 0, 0, 0)), "Move L did not use the requested 6%")
                async def lock_review(name, prepare):
                    t = {"request_id": name}
                    receipt = await stop_receipt(t)
                    expect(receipt["state"] == "interlock_ack", receipt["detail"])
                    if prepare and name == "prepare-first":
                        limit_nonce = (await api("prepare-limit-challenge", t, 200))["nonce"]
                        await api("prepare-limit", {**t, "nonce": limit_nonce}, 200)
                        await api("prepare-limit", {**t, "nonce": limit_nonce}, 403)
                        expect(gate.epoch is None and gate.arm.healthy(), "prepared limit before feedback recovery")
                    options = {**t, "limit_motion": prepare}
                    challenge = await api("release-challenge", options, 200)
                    await api("release", {**options, "limit_motion": not prepare, "confirmed": True,
                                          "note": "wrong option", "nonce": challenge["nonce"]}, 403)
                    await api("release", {**options, "confirmed": True, "note": "test", "nonce": challenge["nonce"]}, 200)
                    return await post(motion, "http://localhost/motion/epoch", {}, 200)

                await post(motion, "http://localhost/motion/linear-test", {"epoch": permit["epoch"]}, 409)
                permit = await lock_review("prepare-first", True)
                start = await post(motion, "http://localhost/motion/linear-test", {"epoch": permit["epoch"]}, 200)
                expect(start["linear_limit_mm_s"] == 10 and limits == [10, *original_limits[1:]], "Temporary limit was not verified")
                await command(permit["epoch"], time.monotonic_ns(), 409)
                done = await post(motion, "http://localhost/motion/linear-test/finish", {"test_id": start["test_id"]}, 200)
                expect(done["restored"] and tuple(limits) == original_limits, "Original limit was not restored")
                await asyncio.sleep(.35)
                permit = await lock_review("prepare-second", True)
                args.linear_limit_mm_s = 10
                args.check_stale_ns = old_stamp
                pose_gap_next_move = .25
                expect((await exercise_forward(args))["forward_mm"] == 5 and tuple(limits) == original_limits,
                       "Scoped forward failed on a short pose gap or did not restore factory speed parameters")
                await asyncio.sleep(.35)
                await lock_review("auto-limit-200mm", True)
                args.linear_limit_mm_s = None
                args.check_stale_ns = None
                args.travel_mm = 200
                before_auto = gate.forwarded
                travelled = await exercise_forward(args)
                expect(travelled == {"result": "reached", "forward_mm": 200, "steps": 40}
                       and gate.forwarded == before_auto + 40 and tuple(limits) == original_limits,
                       f"Dashboard-limited 200 mm travel failed: {travelled}")
                print("PASS · Dashboard 限速放行，脚本省略限速参数，200 mm 到位并恢复原限速")
                await asyncio.sleep(.35)
                permit = await lock_review("ordinary-review", False)
                args.linear_limit_mm_s = None
                args.check_stale_ns = None
                print("PASS · 速度测试回读 10 mm/s，短暂漏帧恢复后继续观察同一段，结束恢复原值")
                pose_gap_next_move = .85
                args.travel_mm = 10
                forwarded_before_gap = gate.forwarded
                try:
                    await exercise_forward(args)
                except RuntimeError as exc:
                    expect("位姿反馈中断至少" in str(exc) and gate.forwarded == forwarded_before_gap + 1,
                           f"Persistent pose gap did not block the next segment: {exc}")
                else:
                    raise RuntimeError("Persistent pose gap was accepted")
                await asyncio.sleep(.4)
                print("PASS · 持续缺位姿时中止，后续段没有下发")
                partial_next_move = True
                args.travel_mm = 10
                with patch("examples.piper_forward_test.PROGRESS_TIMEOUT_SECONDS", .6):
                    partial = await exercise_forward(args)
                expect(partial["forward_mm"] == 10 and partial["steps"] == 3,
                       f"Travel did not adapt to a settled short segment: {partial}")
                print("PASS · 有实测进展时可超过无进展时限，少走的一段按实测位置补足")
                args.travel_mm = 300
                travelled = await exercise_forward(args)
                expect(travelled["forward_mm"] == 300 and travelled["steps"] == 60, f"Travel check failed: {travelled}")
                permit = await lock_review("prepare-third", True)
                args.travel_mm = 200
                partial_next_move = True
                before_move = gate.forwarded
                travel = asyncio.create_task(exercise_forward(args))
                try:
                    for _ in range(200):
                        if gate.forwarded > before_move:
                            break
                        await asyncio.sleep(.02)
                    expect(gate.forwarded == before_move + 1, "No first segment to interrupt")
                    receipt = await stop_receipt({"request_id": "normal-can-hold"})
                    expect(receipt["state"] == "interlock_ack" and not gate.permit(), "Mid-travel hold failed")
                    try:
                        await travel
                    except RuntimeError as exc:
                        expect("运动许可" in str(exc), str(exc))
                    else:
                        raise RuntimeError("Old travel survived a new lock")
                finally:
                    if not travel.done():
                        travel.cancel()
                    await asyncio.gather(travel, return_exceptions=True)
                # Recreate a pending restore independently of the CLI's successful cleanup.
                if gate.previous_linear_limit is None:
                    await gate.prepare_linear_test(gate.ticket)
                receipt = await stop_receipt({"request_id": "second-hold"})
                expect(receipt["state"] == "interlock_ack", "Repeated stop failed")
                old_epoch = permit["epoch"]
                current = {"request_id": "second-hold", "limit_motion": False}
                challenge = await api("release-challenge", current, 200)
                await api("release", {**current, "nonce": challenge["nonce"], "confirmed": True, "note": "ordinary"}, 200)
                fresh = await post(motion, "http://localhost/motion/epoch", {}, 200)
                await asyncio.sleep(.3)
                expect(gate.forwarded == before_move + 1, "Released old travel resumed")
                await command(old_epoch, time.monotonic_ns(), 409)
                await command(fresh["epoch"], time.monotonic_ns(), 200)
                expect(tuple(limits) != original_limits, "Test did not exercise an outstanding backup")
                receipt = await stop_receipt({"request_id": "restore-when-locked"})
                expect(receipt["state"] == "interlock_ack", "Could not lock after ordinary release")
                await gate.expire_linear_test()
                expect(tuple(limits) == original_limits and not gate.permit(), "Stop failed to restore speed under lock")
                before_retry = len(frames)
                receipt = await stop_receipt({**takeover, "request_id": "already-in-can-mode"})
                expect(receipt["state"] == "interlock_ack" and not gate.permit(), "CAN mode rejected a confirmed lock")
                expect(frames[before_retry:] == hold_frames[1:], "CAN mode repeated the firmware takeover query")
                restarted = JointGate(directory / "latch.db", arm)
                try:
                    expect(restarted.ticket == gate.ticket and not restarted.permit(), "Restart lost the latch")
                    expect(not await restarted.release(gate.ticket), "Restart restored a stale confirmation")
                    positions = (original[0] + 1000, *original[1:])
                    expect(not await restarted.recheck(gate.ticket), "Restart accepted a different hold pose")
                    positions = original
                    expect(await restarted.recheck(gate.ticket) and await restarted.release(gate.ticket),
                           "Fresh feedback did not recover the original hold after restart")
                finally:
                    restarted.db.close()
                expect(not any(frame_id in (0x150, 0x471) for frame_id, _ in frames), "Unexpected stop or enable frame")
                print("PASS · 使能异常拒绝放行，姿势偏移拒绝复核，审核后只转发新指令")
                print("PASS · PiPER SDK 前移脚本锁定时被拒，放行后验证单段 5 mm 和分段 300 mm")
        finally:
            plant_task.cancel()
            await asyncio.gather(plant_task, return_exceptions=True)
            notifier.stop(timeout=.2)
            gate.db.close()


async def show_status(socket):
    async with ClientSession(connector=UnixConnector(path=socket), timeout=ClientTimeout(total=3)) as client:
        async with client.get("http://localhost/interlock/status") as response:
            response.raise_for_status()
            print(json.dumps(await response.json(), ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", metavar="CONTROL_SOCKET", help="only query a running gate, without sending CAN commands")
    args = parser.parse_args()
    asyncio.run(show_status(args.status) if args.status else exercise())


if __name__ == "__main__":
    main()
