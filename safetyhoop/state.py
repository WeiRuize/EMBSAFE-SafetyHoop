import asyncio
import sqlite3
import time
from collections import defaultdict, deque

from .interlock import DEFAULT_CONTROL, ControlRejected, StopOutcome
from .protocol import now_ms


class StopConflict(ValueError):
    pass


class State:
    def __init__(self, database, robots, cameras=(), primary_camera=None):
        self.db = sqlite3.connect(database)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS stops (
                request_id TEXT PRIMARY KEY, robot_id TEXT NOT NULL, source TEXT NOT NULL,
                reason TEXT NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL,
                requested_ms INTEGER NOT NULL, updated_ms INTEGER NOT NULL, active INTEGER NOT NULL,
                frame_id TEXT
            );
            CREATE INDEX IF NOT EXISTS stops_by_robot ON stops(robot_id, active, requested_ms);
            CREATE TABLE IF NOT EXISTS interlocks (
                robot_id TEXT PRIMARY KEY, request_id TEXT NOT NULL,
                generation INTEGER NOT NULL, phase TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, ts_ms INTEGER, level TEXT, kind TEXT, text TEXT,
                robot_id TEXT, request_id TEXT, frame_id TEXT
            );
        """)
        self.robots = robots
        self.pending = {}
        self.releases = set()
        self.decision = {}
        self.cameras = {camera["id"]: camera for camera in cameras}
        self.primary_camera = primary_camera
        self.camera_frames = {}
        self.frame_rates = defaultdict(lambda: deque(maxlen=16))
        self.frame = None
        self.recent_frames = deque(maxlen=160)
        self.changed = asyncio.Event()
        with self.db:
            self.db.execute("UPDATE interlocks SET phase='unconfirmed' WHERE phase='engaging'")
            self.db.execute("UPDATE interlocks SET phase='release_unknown' WHERE phase='releasing'")
            stranded = self.db.execute("SELECT * FROM stops WHERE state='pending'").fetchall()
            for row in stranded:
                detail = "网关曾退出，执行结果未知；记录已保留"
                self.db.execute(
                    "UPDATE stops SET state='unknown',detail=?,updated_ms=? WHERE request_id=?",
                    (detail, now_ms(), row["request_id"]),
                )
                self._event("critical", "stop.unknown", detail, row["robot_id"], row["request_id"], row["frame_id"])
            for robot_id, robot in robots.items():
                if robot.get("stop_simulated"):
                    self.db.execute("""
                        INSERT OR IGNORE INTO interlocks
                        SELECT robot_id, request_id, rowid,
                            CASE state WHEN 'simulated' THEN 'locked' ELSE 'unconfirmed' END
                        FROM stops WHERE robot_id=? AND active=1 ORDER BY rowid DESC LIMIT 1
                    """, (robot_id,))

    def _event(self, level, kind, text, robot_id=None, request_id=None, frame_id=None):
        self.db.execute(
            "INSERT INTO events(ts_ms,level,kind,text,robot_id,request_id,frame_id) VALUES(?,?,?,?,?,?,?)",
            (now_ms(), level, kind, text, robot_id, request_id, frame_id),
        )

    def event(self, level, kind, text, robot_id=None, request_id=None, frame_id=None):
        with self.db:
            self._event(level, kind, text, robot_id, request_id, frame_id)

    def get_stop(self, request_id):
        row = self.db.execute("SELECT * FROM stops WHERE request_id=?", (request_id,)).fetchone()
        return dict(row) if row else None

    def get_interlock(self, robot_id):
        row = self.db.execute("SELECT * FROM interlocks WHERE robot_id=?", (robot_id,)).fetchone()
        return dict(row) if row else None

    def control_profile(self, robot_id):
        robot = self.robots[robot_id]
        return robot.get("control_profile", DEFAULT_CONTROL) if robot.get("interlock") else DEFAULT_CONTROL

    def request_stop(self, request_id, robot_id, source, reason, frame_id=None, *, takeover=False):
        if robot_id not in self.robots:
            raise ValueError("未注册目标设备")
        if takeover and (source != "dashboard" or self.control_profile(robot_id).takeover is None):
            raise ValueError("此请求不支持接管 CAN")
        current = self.get_stop(request_id)
        if current:
            if (current["robot_id"], current["source"], current["reason"], current["frame_id"]) != (
                robot_id, source, reason, frame_id
            ):
                raise ValueError("请求 ID 已用于其他停机请求")
            return current
        if robot_id in self.pending:
            raise ValueError("目标设备已有停机请求在执行，请查询其结果")
        stamp = now_ms()
        robot = self.robots[robot_id]
        lock = None
        with self.db:
            inserted = self.db.execute(
                "INSERT INTO stops VALUES(?,?,?,?,?,?,?,?,1,?)",
                (request_id, robot_id, source, reason, "pending", "已受理，等待驱动响应", stamp, stamp, frame_id),
            )
            if robot.get("interlock") or robot.get("stop_simulated"):
                lock = dict(robot_id=robot_id, request_id=request_id, generation=inserted.lastrowid)
                self.db.execute("INSERT OR REPLACE INTO interlocks VALUES(?,?,?,'engaging')",
                                (robot_id, request_id, lock["generation"]))
            self._event("critical", "stop.request", f"收到软件停机请求 · {reason}", robot_id, request_id, frame_id)
        self.pending[robot_id] = asyncio.create_task(self._run_stop(request_id, robot_id, frame_id, lock, takeover))
        return self.get_stop(request_id)

    async def _run_stop(self, request_id, robot_id, frame_id, lock, takeover):
        robot = self.robots[robot_id]
        controller = robot.get("interlock")
        profile = self.control_profile(robot_id)
        try:
            action = "takeover" if takeover else "lock"
            if controller and await controller.change(action, lock):
                outcome = StopOutcome("interlock_ack", profile.lock_detail)
            elif action == "takeover":
                outcome = StopOutcome("unknown", profile.takeover.unconfirmed)
            elif "hardware_state" in robot:
                outcome = StopOutcome("unknown", "等待绑定的联锁控制器确认停机")
            elif profile.lock_failure:
                outcome = StopOutcome("unknown", profile.lock_failure)
            else:
                outcome = await robot["driver"].stop()
        except (TimeoutError, asyncio.TimeoutError):
            outcome = StopOutcome("unknown", "驱动响应超时，执行结果未知")
        except Exception as exc:
            outcome = StopOutcome("failed", f"驱动调用异常 · {type(exc).__name__}: {str(exc)[:160]}")
        locked = outcome.state in ("simulated", "interlock_ack")
        if controller and not locked:
            outcome = StopOutcome(outcome.state, f"联锁未确认 · {outcome.detail}")
        with self.db:
            self.db.execute(
                "UPDATE stops SET state=?,detail=?,updated_ms=? WHERE request_id=?",
                (outcome.state, outcome.detail, now_ms(), request_id),
            )
            if lock:
                self.db.execute("UPDATE interlocks SET phase=? WHERE robot_id=? AND request_id=?",
                                ("locked" if locked else "unconfirmed", robot_id, request_id))
            level = "critical" if outcome.state in ("failed", "unknown") or (controller and not locked) else "info"
            self._event(level, f"stop.{outcome.state}", outcome.detail, robot_id, request_id, frame_id)
        self.pending.pop(robot_id)
        return self.get_stop(request_id)

    async def wait_stop(self, row):
        if row["state"] == "pending":
            task = self.pending.get(row["robot_id"])
            if task is not None:
                await asyncio.shield(task)
        return self.get_stop(row["request_id"])

    def reviewable_lock(self, robot_id, request_id):
        robot = self.robots[robot_id]
        lock = self.get_interlock(robot_id)
        if not (robot.get("interlock") or robot.get("stop_simulated")):
            raise StopConflict("此设备尚未接入运动联锁")
        if not lock or lock["request_id"] != request_id or lock["phase"] != "locked":
            raise StopConflict("当前停机锁定未确认、正在放行或记录已过期")
        return lock

    async def recheck_lock(self, robot_id, request_id):
        robot = self.robots[robot_id]
        lock = self.get_interlock(robot_id)
        profile = self.control_profile(robot_id)
        phases = ("unconfirmed", "release_unknown", "locked") if profile.position_hold else ("unconfirmed", "release_unknown")
        if not profile.recheck_failure or not lock or lock["request_id"] != request_id or lock["phase"] not in phases:
            raise StopConflict("当前没有需要复核的停机记录")
        if not await robot["interlock"].change("recheck", lock):
            raise StopConflict(profile.recheck_failure)
        detail = profile.lock_detail
        with self.db:
            updated = self.db.execute(
                "UPDATE interlocks SET phase='locked' WHERE robot_id=? AND request_id=? AND phase=?",
                (robot_id, request_id, lock["phase"]),
            )
            if updated.rowcount != 1:
                raise StopConflict("当前停机记录已变化")
            self.db.execute("UPDATE stops SET state='interlock_ack',detail=?,updated_ms=? WHERE request_id=?",
                            (detail, now_ms(), request_id))
            self._event("info", "interlock.rechecked", detail, robot_id, request_id)

    async def release(self, robot_id, request_id, note, *, limited=None, actor="operator"):
        lock = self.reviewable_lock(robot_id, request_id)
        with self.db:
            self.db.execute("UPDATE interlocks SET phase='releasing' WHERE robot_id=?", (robot_id,))
            self._event("info", "interlock.review", f"{actor} 审核放行 · {note}", robot_id, request_id)
        task = asyncio.create_task(self._run_release(lock, limited))
        self.releases.add(task)
        task.add_done_callback(self.releases.discard)
        if not await asyncio.shield(task):
            raise StopConflict(self.control_profile(robot_id).release_failure)

    async def _run_release(self, lock, limited):
        robot_id, request_id = lock["robot_id"], lock["request_id"]
        controller = self.robots[robot_id].get("interlock")
        try:
            action = {True: "release-limited", False: "release-ordinary", None: "release"}[limited]
            released = controller is None or await controller.change(action, lock)
        except ControlRejected as exc:
            with self.db:
                self.db.execute("UPDATE interlocks SET phase='unconfirmed' WHERE robot_id=? AND request_id=?",
                                (robot_id, request_id))
                self._event("warn", "interlock.release_denied", str(exc), robot_id, request_id)
            raise StopConflict(str(exc)) from exc
        except Exception:
            released = False
        with self.db:
            same = (robot_id, request_id)
            if not released:
                self.db.execute("UPDATE interlocks SET phase='release_unknown' WHERE robot_id=? AND request_id=?", same)
                self._event("critical", "interlock.release_unknown", "控制器放行结果未经确认", *same)
                return False
            deleted = self.db.execute("DELETE FROM interlocks WHERE robot_id=? AND request_id=?", same).rowcount
            if not deleted:
                self._event("warn", "interlock.superseded", "审核期间收到新的停机请求", *same)
                return False
            self.db.execute("UPDATE stops SET active=0 WHERE robot_id=?", (robot_id,))
            self.decision.pop(robot_id, None)
            self._event("info", "interlock.released", "控制器确认放行，等待新的操作指令", *same)
        return True

    def reset_demo(self, robot_id):
        if robot_id in self.pending:
            raise ValueError("停机请求正在执行")
        if self.get_interlock(robot_id):
            raise StopConflict("当前设备已锁定，请走人工审核放行流程")
        self.decision.pop(robot_id, None)
        with self.db:
            self.db.execute("UPDATE stops SET active=0 WHERE robot_id=?", (robot_id,))
            self._event("info", "demo.reset", "已复位模拟状态", robot_id)

    def publish_frame(self, frame):
        camera_id = frame.metadata.get("sensor_id")
        self.camera_frames[camera_id] = frame
        self.frame_rates[camera_id].append(frame.received_at)
        if self.primary_camera in (None, camera_id):
            self.frame = frame
            self.recent_frames.append(frame.metadata)
            event, self.changed = self.changed, asyncio.Event()
            event.set()

    def frame_snapshot(self, frame, now):
        if frame is None:
            return None
        age = now - frame.received_at
        times = self.frame_rates[frame.metadata.get("sensor_id")]
        fps = (len(times) - 1) / max(times[-1] - times[0], 0.001) if len(times) > 1 and age < 2 else 0
        return {**frame.metadata, "age_ms": round(age * 1000), "fps": round(fps, 1)}

    def record_decision(self, robot_id, result):
        previous = self.decision.get(robot_id)
        self.decision[robot_id] = result
        if previous is None or (previous["level"], previous["reason"]) != (result["level"], result["reason"]):
            severity = {"clear": "info", "unknown": "warn", "warn": "warn", "stop": "critical"}
            self.event(severity[result["level"]], "algorithm.result", result["reason"], robot_id,
                       frame_id=result["frame_id"])

    def snapshot(self, demo, links):
        robots = []
        for robot_id, robot in self.robots.items():
            row = self.db.execute(
                "SELECT * FROM stops WHERE robot_id=? AND active=1 ORDER BY rowid DESC LIMIT 1", (robot_id,),
            ).fetchone()
            lock = self.get_interlock(robot_id)
            enabled = bool(robot.get("interlock") or robot.get("stop_simulated"))
            phase = (lock["phase"] if lock else "ready") if enabled else "unavailable"
            profile = self.control_profile(robot_id)
            robots.append({**{key: val for key, val in robot.items()
                              if key not in ("driver", "interlock", "control_profile")},
                           "id": robot_id, "stop": dict(row) if row else None,
                           "motion_capabilities": {"linear_limit_mm_s": profile.linear_limit_mm_s,
                                                   "takeover": profile.takeover is not None,
                                                   "position_hold": profile.position_hold,
                                                   "recheck": profile.recheck_failure is not None},
                           "interlock": {"phase": phase, "request_id": lock["request_id"] if lock else None,
                                         "position_hold": bool(profile.position_hold and row
                                                               and row["detail"] == profile.lock_detail)},
                           "decision": self.decision.get(robot_id)})
        now = time.monotonic()
        cameras = [{"id": camera_id, "label": camera.get("label", camera_id),
                    "robot_id": camera.get("robot_id"), "primary": camera_id == self.primary_camera,
                    "frame": self.frame_snapshot(self.camera_frames.get(camera_id), now)}
                   for camera_id, camera in self.cameras.items()]
        return {"demo": demo, "links": links, "ts_ms": now_ms(), "robots": robots,
                "frame": self.frame_snapshot(self.frame, now), "cameras": cameras,
                "events": [dict(row) for row in self.db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 60")]}

    async def shutdown(self):
        await asyncio.gather(*self.pending.values(), *self.releases, return_exceptions=True)
        self.db.close()
