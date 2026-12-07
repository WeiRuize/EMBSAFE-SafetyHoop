"""A reviewed +X operation. Only the local IK solver supplies joint targets."""
import asyncio
import json
import math
import os
import secrets
import time
from pathlib import Path

from aiohttp import web

from .piper_can import JOINTS, JOINT_LIMITS, MAX_FORWARD_SPEED_PCT, STATUS


async def position_plan(root, joints):
    proc = await asyncio.create_subprocess_exec(
        str(root / "venv/bin/python"), str(Path(__file__).resolve().parents[1] / "examples/piper_ik_preview.py"),
        "--solver-root", str(root),
        "--seed-deg", *(str(j / 1000) for j in joints), "--position-only", "--travel-mm", "300", "--waypoints",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 30)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode not in (0, 2) or not out.splitlines():
        raise ValueError("位置 IK 未完成：" + err.decode(errors="replace")[-240:])
    report = json.loads(out.splitlines()[-1])
    if not report["reached"]:
        raise ValueError(report["reason"])
    return report


class EefForward:
    def __init__(self, gate):
        self.gate = gate
        self.active = None
        self.planning = asyncio.Lock()

    async def prepare(self, epoch, test_id):
        gate = self.gate
        if self.planning.locked():
            raise web.HTTPConflict(text="正在计算前移轨迹")
        async with self.planning:
            if not epoch or gate.permit() != epoch:
                raise web.HTTPConflict(text="请先在 Dashboard 人工放行")
            trial = gate.linear_test
            if gate.prepared_until or (trial and (test_id, epoch) != trial[:2]) or (test_id and not trial):
                raise web.HTTPConflict(text="当前前移限速授权不匹配")
            cap = min(10, gate.previous_linear_limit) if trial else 10
            count = gate.forwarded
            joints = gate.arm.positions(JOINTS)
            start = gate.arm.end_pose()
            if not joints or not start or not gate.arm.motion_finished():
                raise web.HTTPConflict(text="等待起点的六轴与停稳反馈")
            self.active = None
            try:
                report = await position_plan(Path(os.environ.get("SAFETYHOOP_PIPER_IK_ROOT",
                                                               Path.home() / "safetyhoop-piper-ik")), joints)
            except (OSError, ValueError, asyncio.TimeoutError) as exc:
                raise web.HTTPConflict(text=f"前移规划失败 · {exc}") from exc
            actual = gate.arm.positions(JOINTS)
            xyz = gate.arm.end_pose()
            if (gate.permit() != epoch or count != gate.forwarded or not actual or not xyz
                    or not gate.arm.motion_finished() or max(abs(a-b) for a,b in zip(actual, joints)) > 250
                    or math.dist(start[:3], xyz[:3]) > 1000):
                raise web.HTTPConflict(text="规划期间起姿或运动许可变化")
            origin = [round(v * 1000) for v in report["start_xyz_mm"]]
            if math.dist(origin, start[:3]) > 2000:
                raise web.HTTPConflict(text="实测 EEF 与起点模型不一致")
            points = report["waypoints"]
            if not points:
                raise web.HTTPConflict(text="位置 IK 没有产生关节目标")
            self.active = dict(id=secrets.token_hex(16), epoch=epoch, test_id=test_id, count=count,
                               points=points, index=0, joints=joints, xyz=origin, cap=cap, sent=time.monotonic())
            return {"plan_id": self.active["id"], "steps": len(points), "start_um": start[:3]}

    async def step(self, data, epoch, stamp):
        gate = self.gate
        path = self.active
        index = data.get("index")
        if (not path or data.get("plan_id") != path["id"] or path["epoch"] != epoch
                or type(index) is not int or index != path["index"] or index >= len(path["points"])):
            raise web.HTTPConflict(text="前移任务或步序已失效")
        target, xyz = path["points"][index]
        interval = max(1 / 60, math.dist(xyz, path["xyz"]) / (1000 * path["cap"]))
        await asyncio.sleep(max(0, path["sent"] + interval - time.monotonic()))

        def dispatch():
            if self.active is not path or path["index"] != index or gate.forwarded != path["count"] + index:
                raise ValueError("前移任务已被替换或有其他运动指令")
            measured = gate.arm.positions(JOINTS)
            if not measured or len(target) != 6 or any(
                    not lo <= q <= hi for q, (lo, hi) in zip(target, JOINT_LIMITS)):
                raise ValueError("关节反馈或目标无效")
            if max(abs(q-m) for q,m in zip(path["joints"], measured)) > 3000:
                raise ValueError("实测关节未跟随已发目标")
            if index == 0:
                gate.arm.move_joints(target, MAX_FORWARD_SPEED_PCT)
            else:
                mode = gate.arm.feedback(STATUS)
                if not mode or mode[1][0:3] != b"\x01\x00\x01":
                    raise ValueError("PiPER 主控未确认 CAN 关节控制")
                gate.arm.send_joint_targets(target)
            path.update(index=index+1, sent=time.monotonic(), joints=target, xyz=xyz)

        await gate.forward(epoch, stamp, dispatch, test_id=path["test_id"])
        return {"index": index}
