"""Execute one 300 mm base +X EEF translation under the current PiPER interlock."""
import asyncio
import sys
import time
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout, UnixConnector


async def execute(runtime):
    robot = {"robot_id": "piper-lab"}
    timeout = ClientTimeout(total=40)
    async with ClientSession(connector=UnixConnector(path=str(runtime / "control.sock")), timeout=timeout) as control, \
            ClientSession(connector=UnixConnector(path=str(runtime / "motion.sock")), timeout=timeout) as motion:
        async def status():
            async with control.get("http://localhost/interlock/status") as response:
                response.raise_for_status()
                state = await response.json()
                if state["robot_id"] != robot["robot_id"]:
                    raise RuntimeError("联锁绑定的设备不是 piper-lab")
                return state

        async def post(route, **fields):
            async with motion.post("http://localhost/motion/" + route, json={**robot, **fields}) as response:
                if response.status != 200:
                    raise RuntimeError(await response.text())
                return await response.json()

        initial = await status()
        if not initial["armed"]:
            if initial.get("stop_latched") is False:
                raise RuntimeError("等待控制模式、六轴反馈和网关就绪，无急停时自动放行")
            raise RuntimeError("运动许可关闭，请在 Dashboard 确认保持姿势并人工放行")
        epoch = (await post("epoch"))["epoch"]
        current = await status()
        if current["ticket"] != initial["ticket"] or not current["armed"]:
            raise RuntimeError("放行记录已变化，请重新发起本次前移")
        test = None
        try:
            if current["linear_limit_prepared"]:
                test = (await post("linear-test", epoch=epoch))["test_id"]
            plan = await post("eef-forward/plan", epoch=epoch, issued_ns=time.monotonic_ns(), test_id=test)
            print("位置 IK 已就绪，开始沿基座 +X 前移 300 mm", flush=True)
            for index in range(plan["steps"]):
                await post("eef-forward/step", epoch=epoch, issued_ns=time.monotonic_ns(),
                           plan_id=plan["plan_id"], index=index)
            deadline = time.monotonic() + 8
            delta = None
            while time.monotonic() < deadline:
                state = await status()
                if not state["armed"] or state["ticket"] != initial["ticket"]:
                    raise RuntimeError("联锁已关闭本次前移")
                if state["pose"]:
                    delta = [(a-b)/1000 for a,b in zip(state["pose"][:3], plan["start_um"])]
                    if (state["stationary"] and state["motion_status"] == 0 and abs(delta[0]-300) <= 1
                            and max(abs(delta[1]), abs(delta[2])) <= 1.5):
                        print("EEF 实测位移 (mm) · X %+.2f，Y %+.2f，Z %+.2f" % tuple(delta))
                        return
                await asyncio.sleep(.05)
            raise RuntimeError(f"已发完轨迹，末端到位未确认。最后实测位移 (mm) {delta}")
        finally:
            if test:
                await post("linear-test/finish", test_id=test)


if __name__ == "__main__":
    try:
        asyncio.run(execute(Path(__file__).absolute().parent / "runtime"))
    except (OSError, ClientError, RuntimeError) as exc:
        sys.exit(f"PiPER 前移结束 · {exc}")
