"""Client of the robot-side controller that owns movement permission."""

import asyncio
import inspect
from dataclasses import dataclass

from aiohttp import ClientError, ClientSession, ClientTimeout, UnixConnector


@dataclass(frozen=True)
class StopOutcome:
    state: str
    detail: str


@dataclass(frozen=True)
class Takeover:
    reason: str
    unconfirmed: str


@dataclass(frozen=True)
class ControlProfile:
    scope: str | None = None
    backend: str | None = None
    route: str = "/interlock"
    timeout: float = 2
    transport: str | None = None
    requires_scope: bool = False
    position_hold: bool = False
    feedback_fields: tuple[str, ...] = ()
    release_guards: tuple[str, ...] = ()
    linear_limit_mm_s: int | None = None
    takeover: Takeover | None = None
    lock_detail: str = "控制器已确认停稳并锁定运动"
    lock_failure: str | None = None
    recheck_failure: str | None = None
    release_failure: str = "放行未确认，现场核验后复核当前锁定"

    async def ready_for_release(self, **checks):
        for name in self.release_guards:
            result = checks[name]()
            if not (await result if inspect.isawaitable(result) else result):
                return False
        return True


DEFAULT_CONTROL = ControlProfile()


class ControlRejected(RuntimeError):
    """The controller explicitly declined the request before granting permission."""


class MotionInterlock:
    def __init__(self, socket_path, timeout=2, *, route="/interlock"):
        self.socket_path = socket_path
        self.timeout = ClientTimeout(total=timeout)
        self.route = route

    async def status(self, robot_id, fields):
        try:
            async with ClientSession(connector=UnixConnector(path=self.socket_path),
                                     timeout=ClientTimeout(total=.4)) as session:
                async with session.get("http://localhost/interlock/status", allow_redirects=False) as response:
                    if response.status != 200:
                        return None
                    reply = await response.json()
        except (ClientError, asyncio.TimeoutError, ValueError):
            return None
        if not isinstance(reply, dict) or reply.get("robot_id") != robot_id:
            return None
        return {field: reply.get(field) for field in fields}

    async def change(self, action, lock):
        payload = {key: lock[key] for key in ("robot_id", "request_id", "generation")}
        try:
            connector = UnixConnector(path=self.socket_path)
            timeout = ClientTimeout(total=7) if action == "prepare-limit" else self.timeout
            async with ClientSession(connector=connector, timeout=timeout) as session:
                async with session.post(
                    f"http://localhost{self.route}/{action}", json=payload, allow_redirects=False,
                ) as response:
                    if (action in ("release-ordinary", "release-limited") and response.status == 409
                            or action == "prepare-limit" and response.status in (409, 503)):
                        raise ControlRejected((await response.text())[:200])
                    if response.status != 200:
                        return False
                    reply = await response.json()
        except (ClientError, asyncio.TimeoutError, ValueError):
            return False
        state = {"release": "released", "release-limited": "released", "release-ordinary": "released", "prepare-limit": "prepared"}.get(action, "locked")
        return (
            isinstance(reply, dict) and type(reply.get("generation")) is int
            and all(reply.get(key) == value for key, value in payload.items()) and reply.get("state") == state
        )
