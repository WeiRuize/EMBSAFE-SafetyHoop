import asyncio
import base64
import hashlib
import html as html_module
import json
import os
import secrets
import ssl
import sqlite3
from contextlib import closing
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from .accounts import Accounts, SESSION_SECONDS
from .algorithms import add_algorithm_routes
from .adapters import CONTROL_PROFILES, DRIVERS, MODELS, SimulatedRobot, configured_control
from .camera import capture
from .interlock import ControlRejected, DEFAULT_CONTROL, MotionInterlock
from .protocol import HEARTBEAT_SECONDS, STALE_SECONDS, ident, label, message, now_ms, read_message
from .security import HoopIdentity, STOP_NONCE_SECONDS, StopChallenges, StopDenied
from .state import State, StopConflict

WEB = Path(__file__).with_name("web")
GATEWAY = web.AppKey("gateway")
VIEW_ONLY = web.AppKey("view_only", bool)


def secure_eq(a, b):
    return secrets.compare_digest(a.encode(), b.encode())


@web.middleware
async def access(request, handler):
    gateway = request.app[GATEWAY]
    if request.path.startswith("/ws/hoop/"):
        if gateway.demo:
            if not secure_eq(request.headers.get("Authorization", ""), f"Bearer {gateway.token}"):
                raise web.HTTPUnauthorized()
        else:
            tls = request.transport.get_extra_info("ssl_object") if request.transport else None
            if tls is None or tls.context.verify_mode != ssl.CERT_REQUIRED:
                raise web.HTTPUnauthorized()
            certificate = tls.getpeercert(binary_form=True)
            binding = gateway.identity
            if not certificate or not secrets.compare_digest(
                hashlib.sha256(certificate).digest(), binding.certificate_sha256,
            ):
                raise web.HTTPForbidden(text="安全箍证书未绑定此网关")
    else:
        if not gateway.demo:
            if not request.secure:
                raise web.HTTPForbidden(text="真机控制台需要 HTTPS")
            credentials = base64.b64encode(f"operator:{gateway.password}".encode()).decode()
            if not secure_eq(request.headers.get("Authorization", ""), f"Basic {credentials}"):
                raise web.HTTPUnauthorized(headers={"WWW-Authenticate": 'Basic realm="Safety Hoop"'})
        if request.method == "POST" or request.path == "/ws/dashboard":
            origin = request.headers.get("Origin")
            if origin != f"{request.scheme}://{request.host}":
                raise web.HTTPForbidden(text="需要同源控制台")
    return await handler(request)


class Gateway:
    def __init__(self, config, token, password, database):
        self.demo = config is None
        self.token = token
        self.password = password
        self.identity = HoopIdentity.from_config(config) if config is not None else None
        self.operator_challenges = StopChallenges()
        self.takeover_challenges = StopChallenges()
        self.review_challenges = StopChallenges()
        self.limit_challenges = StopChallenges()
        if self.demo:
            devices = [{"id": model, "model": model} for model in MODELS]
            cameras = [{"id": "CAM-01", "label": "模拟场景回放"}]
        else:
            devices = [config["robot"]]
            cameras = config.get("cameras", [config["camera"]] if config.get("camera") else [])
        primary = (config or {}).get("camera_primary", cameras[0]["id"] if cameras else None)
        robots = {}
        for device in devices:
            model = device["model"]
            name, category, transport = MODELS[model]
            stop_simulated = self.demo or device.get("simulate_stop") is True
            driver = SimulatedRobot() if stop_simulated else DRIVERS[model](device)
            if model == "go2" and device.get("stop_backend") == "vendor-ros":
                transport = "Go2 原厂适配器 · ROS 2"
            profile = configured_control(device)
            socket_path = device.get("interlock_socket")
            controller = None
            requires_scope = CONTROL_PROFILES.get(model, DEFAULT_CONTROL).requires_scope
            if not profile and not requires_scope and "interlock_scope" not in device:
                profile = DEFAULT_CONTROL
            if socket_path and not stop_simulated and profile:
                controller = MotionInterlock(socket_path, timeout=profile.timeout, route=profile.route)
                transport = profile.transport or transport
            robots[device["id"]] = dict(model=model, name=name, category=category,
                                       transport="模拟执行器" if stop_simulated and not self.demo else transport,
                                       stop_simulated=stop_simulated, driver=driver,
                                       interlock_scope=device.get("interlock_scope"),
                                       interlock=controller, control_profile=profile if controller else DEFAULT_CONTROL)
        self.binding_status = os.getenv("SAFETYHOOP_BINDING_STATUS") if not self.demo else None
        if self.binding_status:
            robots[config["robot"]["id"]]["hardware_state"] = "unknown"
        self.state = State(database, robots, cameras, primary)
        self.control = self.perception = None
        self.heartbeat = None
        self.last_sent_frame = None
        self.tasks = set()

    def links(self):
        alive = self.control is not None and not self.control[1].closed
        age = round((time.monotonic() - self.heartbeat) * 1000) if alive else None
        return {"control": alive and age < STALE_SECONDS * 1000, "heartbeat_age_ms": age,
                "perception": self.perception is not None and not self.perception[1].closed,
                "last_sent_frame": self.last_sent_frame}

    async def monitor_motion_feedback(self, robot_id, robot, fields):
        while True:
            if self.binding_status:
                try:
                    report = json.loads(Path(self.binding_status).read_text())
                    recent = report["robot_id"] == robot_id and 0 <= time.monotonic() - report["ts"] < 5
                    robot["hardware_state"] = report["state"] if recent else "unknown"
                except (OSError, KeyError, TypeError, ValueError):
                    robot["hardware_state"] = "unknown"
            robot["motion_feedback"] = await robot["interlock"].status(robot_id, fields)
            await asyncio.sleep(.5)

    async def monitor_chassis(self, robot):
        while True:
            try:
                robot["chassis_feedback"] = await robot["driver"].feedback()
            except (OSError, ValueError, asyncio.TimeoutError):
                robot["chassis_feedback"] = {"status": "unavailable"}
            await asyncio.sleep(1)

    async def lifecycle(self, app):
        sources = {}
        for camera in self.state.cameras.values():
            source = ("teleimager", camera["source"]) if camera.get("kind") == "teleimager" else ("camera", camera["id"])
            sources.setdefault(source, []).append(camera)
        for cameras in sources.values():
            self.tasks.add(asyncio.create_task(capture(self.state, cameras, self.demo)))
        for robot_id, robot in self.state.robots.items():
            profile = self.state.control_profile(robot_id)
            if robot["model"] == "ranger-mini" and not robot["stop_simulated"]:
                self.tasks.add(asyncio.create_task(self.monitor_chassis(robot)))
            if profile.feedback_fields:
                self.tasks.add(asyncio.create_task(self.monitor_motion_feedback(robot_id, robot, profile.feedback_fields)))
        yield
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.state.shutdown()

    async def dashboard(self, request):
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=256)
        await ws.prepare(request)
        try:
            while not ws.closed:
                snapshot = self.state.snapshot(self.demo, self.links())
                if request.app.get(VIEW_ONLY):
                    snapshot["view_only"] = True
                await asyncio.wait_for(ws.send_json(snapshot), 1)
                try:
                    update = await asyncio.wait_for(ws.receive(), 0.3)
                except asyncio.TimeoutError:
                    continue
                if update.type in (WSMsgType.TEXT, WSMsgType.BINARY):
                    await ws.close(code=1008, message=b"dashboard is read only")
                break
        except (ConnectionError, asyncio.TimeoutError):
            pass
        return ws

    async def frame(self, request):
        camera_id = request.query.get("camera")
        if camera_id is not None and camera_id not in self.state.cameras:
            raise web.HTTPNotFound()
        frame = self.state.frame if camera_id is None else self.state.camera_frames.get(camera_id)
        if frame is None or time.monotonic() - frame.received_at > 2:
            raise web.HTTPServiceUnavailable()
        return web.Response(body=frame.jpeg, content_type="image/jpeg", headers={"Cache-Control": "no-store"})

    async def prepare_limit(self, robot_id, request_id):
        lock = self.state.reviewable_lock(robot_id, request_id)
        try:
            prepared = await self.state.robots[robot_id]["interlock"].change("prepare-limit", lock)
        except ControlRejected as exc:
            raise StopConflict(str(exc)) from exc
        if not prepared:
            raise StopConflict("限速准备未经控制器确认，请查看当前锁定和反馈")
        self.state.reviewable_lock(robot_id, request_id)
        self.state.event("info", "motion.limit_prepared", "已准备本次前移限速", robot_id, request_id)

    async def operator(self, request):
        kind = request.match_info["kind"]
        if kind in ("scenario", "reset") and not self.demo:
            raise web.HTTPNotFound()
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError("请求体需要 JSON 对象")
            robot_id = ident(data, "robot_id")
            if robot_id not in self.state.robots:
                raise ValueError("未注册目标设备")
            if kind in ("stop", "stop-challenge"):
                request_id = ident(data, "request_id")
                takeover = data.get("takeover", False)
                if type(takeover) is not bool:
                    raise ValueError("无效的接管请求")
                capability = self.state.control_profile(robot_id).takeover
                if takeover and capability is None:
                    raise StopDenied("此设备不支持接管 CAN")
                if takeover and data.get("confirmed") is not True:
                    raise ValueError("需要人工确认现场条件")
                challenges = self.takeover_challenges if takeover else self.operator_challenges
                if kind == "stop-challenge":
                    nonce = challenges.issue(robot_id, request_id)
                    return web.json_response({"nonce": nonce, "expires_in_ms": STOP_NONCE_SECONDS * 1000},
                                             headers={"Cache-Control": "no-store"})
                challenges.consume(ident(data, "nonce"), robot_id, request_id)
                reason = capability.reason if takeover else "操作员手动停机"
                if request.get("console_user"):
                    reason += " · " + request["console_user"]["username"]
                row = self.state.request_stop(request_id, robot_id, "dashboard", reason, takeover=takeover)
                return web.json_response(row, status=202 if row["state"] == "pending" else 200,
                                         headers={"Cache-Control": "no-store"})
            if kind == "recheck":
                await self.state.recheck_lock(robot_id, ident(data, "request_id"))
                return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})
            if kind in ("prepare-limit", "prepare-limit-challenge"):
                profile = self.state.control_profile(robot_id)
                if profile.linear_limit_mm_s is None:
                    raise StopDenied("此设备不支持临时末端限速")
                request_id = ident(data, "request_id")
                self.state.reviewable_lock(robot_id, request_id)
                if kind == "prepare-limit-challenge":
                    nonce = self.limit_challenges.issue(robot_id, request_id)
                    return web.json_response({"nonce": nonce}, headers={"Cache-Control": "no-store"})
                self.limit_challenges.consume(ident(data, "nonce"), robot_id, request_id)
                await self.prepare_limit(robot_id, request_id)
                return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})
            if kind in ("release", "release-challenge"):
                request_id = ident(data, "request_id")
                self.state.reviewable_lock(robot_id, request_id)
                limited = data.get("limit_motion")
                if limited is not None and (type(limited) is not bool or self.state.control_profile(robot_id).linear_limit_mm_s is None):
                    raise ValueError("此审核选项不适用于当前设备")
                review_key = (robot_id, limited)
                if kind == "release-challenge":
                    nonce = self.review_challenges.issue(review_key, request_id)
                    return web.json_response({"nonce": nonce, "expires_in_ms": STOP_NONCE_SECONDS * 1000},
                                             headers={"Cache-Control": "no-store"})
                if data.get("confirmed") is not True:
                    raise ValueError("需要人工确认现场条件")
                note = label(data, "note", maximum=160)
                self.review_challenges.consume(ident(data, "nonce"), review_key, request_id)
                if limited:
                    await self.prepare_limit(robot_id, request_id)
                await self.state.release(robot_id, request_id, note, limited=limited,
                                         actor=request.get("console_user", {}).get("username", "operator"))
                if self.demo and not self.state.get_interlock(robot_id) and self.links()["control"]:
                    try:
                        await self.send(self.control[1], message("demo.reset", robot_id=robot_id))
                    except (asyncio.TimeoutError, ConnectionError):
                        pass
                return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})
            if not self.links()["control"]:
                return web.json_response({"error": "模拟安全箍控制链路离线"}, status=503)
            if kind == "reset":
                self.state.reset_demo(robot_id)
            elif not self.links()["perception"] or self.last_sent_frame is None:
                return web.json_response({"error": "相机数据链路尚未建立"}, status=503)
            await self.send(self.control[1], message(f"demo.{kind}", robot_id=robot_id))
            return web.json_response({"ok": True}, status=202)
        except StopDenied as exc:
            return web.json_response({"error": str(exc)}, status=403)
        except StopConflict as exc:
            return web.json_response({"error": str(exc)}, status=409)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except (asyncio.TimeoutError, ConnectionError):
            return web.json_response({"error": "无法送达模拟安全箍"}, status=503)

    async def send(self, ws, data):
        await asyncio.wait_for(ws.send_json(data), 1)

    async def hello(self, request, channel):
        ws = web.WebSocketResponse(max_msg_size=8192, heartbeat=15)
        await ws.prepare(request)
        try:
            data = read_message(await ws.receive_str(timeout=3))
            if data["type"] != "hello":
                raise ValueError("首个消息必须是 hello")
            peer = ident(data, "peer_id")
            if self.identity is not None and peer != self.identity.peer_id:
                raise ValueError("安全箍标识与网关配置不匹配")
            if getattr(self, channel) is not None:
                raise ValueError("该链路已有会话")
            if channel == "perception" and (self.control is None or self.control[0] != peer):
                raise ValueError("需要同一 peer_id 的控制链路")
            setattr(self, channel, (peer, ws))
            if channel == "control":
                self.heartbeat = time.monotonic()
                self.state.decision.clear()
            await self.send(ws, message("hello.ok", robot_ids=list(self.state.robots),
                                        heartbeat_seconds=HEARTBEAT_SECONDS, simulated=self.demo,
                                        stop_allowed=self.identity is None or self.identity.allow_stop))
            if getattr(self, channel) != (peer, ws):
                raise ValueError("链路已失效")
            self.state.event("info", f"link.{channel}.online",
                             f"{'控制' if channel == 'control' else '感知'}链路在线 · {peer}")
            return ws, peer
        except (TypeError, ValueError, asyncio.TimeoutError, ConnectionError):
            if getattr(self, channel) is not None and getattr(self, channel)[1] is ws:
                setattr(self, channel, None)
            await ws.close(code=1008, message=b"invalid or unavailable session")
            return ws, None

    def matching_frame(self, data, robot_id):
        frame_id = ident(data, "frame_id")
        for frame in reversed(self.state.recent_frames):
            if frame["frame_id"] == frame_id and frame["robot_id"] in (robot_id, None):
                return frame
        raise ValueError("帧 ID 不存在或与目标设备不匹配")

    async def stop_reply(self, ws, row):
        result = await self.state.wait_stop(row)
        try:
            await self.send(ws, message("stop.result", **result))
        except (ConnectionError, asyncio.TimeoutError):
            pass

    def authorize_hoop_stop(self, robot_id):
        if self.identity is not None and (
            self.identity.robot_id != robot_id or not self.identity.allow_stop
        ):
            raise StopDenied("安全箍无权请求该设备停机")
        if robot_id not in self.state.robots:
            raise StopDenied("未注册目标设备")

    async def control_channel(self, request):
        ws, peer = await self.hello(request, "control")
        if peer is None:
            return ws
        replies = {}
        challenges = StopChallenges()
        try:
            while not ws.closed:
                remaining = STALE_SECONDS - (time.monotonic() - self.heartbeat)
                if remaining <= 0:
                    break
                packet = await ws.receive(timeout=remaining)
                if packet.type != WSMsgType.TEXT:
                    break
                data = None
                try:
                    data = read_message(packet.data)
                    kind = data["type"]
                    if kind == "heartbeat":
                        self.heartbeat = time.monotonic()
                        await self.send(ws, message("heartbeat.ok", gateway_ms=now_ms()))
                    elif kind == "algorithm.result":
                        robot_id = ident(data, "robot_id")
                        frame = self.matching_frame(data, robot_id)
                        level = ident(data, "level")
                        if robot_id not in self.state.robots or level not in ("clear", "warn", "stop", "unknown"):
                            raise ValueError("无效的目标设备或算法级别")
                        result = {"frame_id": frame["frame_id"], "level": level, "engine": label(data, "engine", 80),
                                  "reason": label(data, "reason"), "ts_ms": now_ms(),
                                  "input_rx_ms": frame["gateway_rx_ms"], "frame_seq": frame["seq"]}
                        previous = self.state.decision.get(robot_id)
                        if previous is None or frame["seq"] >= previous["frame_seq"]:
                            self.state.record_decision(robot_id, result)
                    elif kind in ("stop.challenge", "stop.request"):
                        robot_id = ident(data, "robot_id")
                        request_id = ident(data, "request_id")
                        self.authorize_hoop_stop(robot_id)
                        if kind == "stop.challenge":
                            nonce = challenges.issue(robot_id, request_id)
                            await self.send(ws, message("stop.challenge.ok", request_id=request_id,
                                                        robot_id=robot_id, nonce=nonce,
                                                        expires_in_ms=STOP_NONCE_SECONDS * 1000))
                            continue
                        frame_id = ident(data, "frame_id") if "frame_id" in data else None
                        reason = label(data, "reason")
                        challenges.consume(ident(data, "nonce"), robot_id, request_id)
                        row = self.state.request_stop(
                            request_id, robot_id, f"hoop:{peer}", reason, frame_id,
                        )
                        await self.send(ws, message("stop.accepted", request_id=request_id,
                                                    robot_id=robot_id, state=row["state"]))
                        if request_id not in replies:
                            task = asyncio.create_task(self.stop_reply(ws, row))
                            replies[request_id] = task
                            task.add_done_callback(lambda _, key=request_id: replies.pop(key, None))
                    elif kind == "stop.get":
                        row = self.state.get_stop(ident(data, "request_id"))
                        if row is None or row["source"] != f"hoop:{peer}" or (
                            self.identity is not None and row["robot_id"] != self.identity.robot_id
                        ):
                            raise ValueError("请求 ID 不存在")
                        await self.send(ws, message("stop.result", **row))
                    else:
                        raise ValueError("未知消息类型")
                except ValueError as exc:
                    candidate = data.get("request_id") if data else None
                    request_id = candidate if isinstance(candidate, str) and len(candidate) <= 96 else None
                    await self.send(ws, message("error", request_id=request_id, error=str(exc),
                                                code="forbidden" if isinstance(exc, StopDenied) else "invalid"))
        except (ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            perception = self.perception
            self.control = None
            self.heartbeat = None
            self.state.event("warn", "link.control.offline", f"安全箍控制链路离线 · {peer}")
            for task in list(replies.values()):
                task.cancel()
            if perception is not None:
                self.detach_perception(*perception)
                await perception[1].close()
            await ws.close()
        return ws

    def detach_perception(self, peer, ws):
        if self.perception == (peer, ws):
            self.perception = None
            self.last_sent_frame = None
            self.state.event("warn", "link.perception.offline", f"安全箍感知链路离线 · {peer}")

    async def perception_channel(self, request):
        ws, peer = await self.hello(request, "perception")
        if peer is None:
            return ws

        async def stream():
            last = None
            while not ws.closed:
                changed, frame = self.state.changed, self.state.frame
                if frame is not None and frame is not last and time.monotonic() - frame.received_at <= 2:
                    await asyncio.wait_for(ws.send_bytes(frame.packet()), 1)
                    last = frame
                    if self.perception == (peer, ws):
                        self.last_sent_frame = frame.metadata["frame_id"]
                await changed.wait()

        sender = asyncio.create_task(stream())
        receiver = asyncio.create_task(ws.receive())
        try:
            done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*done, *pending, return_exceptions=True)
        finally:
            for task in (sender, receiver):
                task.cancel()
            self.detach_perception(peer, ws)
            await ws.close()
        return ws

    async def close_hoop(self, _app):
        sockets = [session[1] for session in (self.control, self.perception) if session is not None]
        await asyncio.gather(*(socket.close(code=1001) for socket in sockets))


def create_app(config=None, token=None, password=None, database=":memory:"):
    if config is not None and not password:
        raise ValueError("真机网关需要操作员密码")
    gateway = Gateway(config, token or secrets.token_urlsafe(32), password, database)
    app = create_console_app(gateway)
    app.cleanup_ctx.append(gateway.lifecycle)
    return app


def create_console_app(gateway):
    app = web.Application(middlewares=[access], client_max_size=8192)
    app[GATEWAY] = gateway
    add_monitor_routes(app, gateway)
    add_algorithm_routes(app, gateway)
    app.router.add_post("/api/{kind:stop|stop-challenge|recheck|release|release-challenge|prepare-limit|prepare-limit-challenge|scenario|reset}", gateway.operator)
    if gateway.demo:
        add_hoop_routes(app, gateway)
    return app


def add_monitor_routes(app, gateway):
    app.router.add_get("/", index)
    app.router.add_get("/algorithms", index)
    app.router.add_get("/app.js", asset)
    app.router.add_get("/styles.css", asset)
    app.router.add_get("/embsafe-logo.png", asset)
    app.router.add_get("/embsafe-icon.png", asset)
    app.router.add_get("/topology.js", asset)
    app.router.add_get("/vendor/three.module.js", asset)
    app.router.add_get("/vendor/three.core.js", asset)
    app.router.add_get("/vendor/gltf-loader.js", asset)
    for model in MODELS:
        for extension in ("glb", "webp"):
            app.router.add_get(f"/models/{model}.{extension}", asset)
    app.router.add_get("/ws/dashboard", gateway.dashboard)
    app.router.add_get("/api/frame.jpg", gateway.frame)


def create_viewer_app(gateway, password, *, public_demo=False, history=None):
    """Authenticated tunnel origin. Only an explicitly enabled simulation may register actions."""
    if public_demo and not gateway.demo:
        raise ValueError("公网模拟操作不能连接真机网关")
    accounts = Accounts(gateway.state.db, password)
    cookie_name = "__Host-embsafe-viewer"

    def session_cookie(response, username):
        response.set_cookie(cookie_name, accounts.login(username), max_age=SESSION_SECONDS,
                            secure=True, httponly=True, samesite="Strict", path="/")

    def login_page(error="", registering=False, status=200):
        html = (WEB / "viewer-login.html").read_text(encoding="utf-8")
        html = html.replace("{{mode}}", "register" if registering else "login")
        html = html.replace("{{registration}}", "enabled" if public_demo else "disabled")
        html = html.replace("{{error}}", html_module.escape(error))
        html = html.replace("{{error_hidden}}", "" if error else "hidden")
        html = html.replace("{{signup_hidden}}", "" if public_demo else "hidden")
        html = html.replace("{{register_hidden}}", "" if registering else "hidden")
        html = html.replace("{{login_hidden}}", "hidden" if registering else "")
        html = html.replace("{{register_disabled}}", "" if registering else "disabled")
        html = html.replace("{{action}}", "/viewer/register" if registering else "/viewer/login")
        html = html.replace("{{autocomplete}}", "new-password" if registering else "current-password")
        html = html.replace("{{title}}", "创建账号" if registering else "欢迎回来")
        html = html.replace("{{submit}}", "创建账号" if registering else "登录控制台")
        return web.Response(text=html, content_type="text/html", status=status,
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    async def register(request):
        if request.method == "GET":
            return login_page(registering=True)
        if request.headers.get("Origin") != "https://" + request.host:
            raise web.HTTPForbidden()
        data = await request.post()
        try:
            user = accounts.register(data.get("username"), data.get("display_name"),
                                     data.get("password"), data.get("confirm_password"))
        except ValueError as exc:
            return login_page(str(exc), registering=True, status=400)
        gateway.state.event("info", "account.register", user["username"] + " · 账号已创建")
        response = web.HTTPSeeOther("/", headers={"Cache-Control": "no-store"})
        session_cookie(response, user["username"])
        raise response

    async def login(request):
        if request.headers.get("Origin") != "https://" + request.host:
            raise web.HTTPForbidden()
        form = await request.post()
        user = accounts.verify(str(form.get("username", "")), str(form.get("password", "")))
        if not user:
            return login_page("账号或密码不正确，或请稍后重试", status=401)
        response = web.HTTPSeeOther("/", headers={"Cache-Control": "no-store"})
        session_cookie(response, user["username"])
        raise response

    @web.middleware
    async def authenticate(request, handler):
        if request.method == "GET" and request.path in ("/auth.css", "/auth.js", "/embsafe-logo.png", "/embsafe-icon.png"):
            return await asset(request)
        if public_demo and request.path == "/viewer/register" and request.method in ("GET", "POST"):
            return await register(request)
        if request.path == "/viewer/login" and request.method == "POST":
            return await handler(request)
        user = accounts.session(request.cookies.get(cookie_name, ""))
        if user is None and request.headers.get("Authorization", "").startswith("Basic "):
            try:
                username, supplied = base64.b64decode(request.headers["Authorization"][6:], validate=True).decode().split(":", 1)
                user = accounts.verify(username, supplied)
            except (ValueError, UnicodeError):
                pass
        if user is None:
            if request.path in ("/", "/algorithms") and request.method == "GET":
                return login_page()
            raise web.HTTPUnauthorized(headers={"Cache-Control": "no-store"})
        request["console_user"] = user
        if request.path == "/ws/dashboard" or request.method == "POST":
            if request.headers.get("Origin") != "https://" + request.host:
                raise web.HTTPForbidden(text="远程查看需要同源 HTTPS")
        return await handler(request)

    app = web.Application(middlewares=[authenticate], client_max_size=8192)
    async def viewer_snapshot(request):
        snapshot = gateway.state.snapshot(gateway.demo, gateway.links())
        snapshot["user"] = request["console_user"]
        if public_demo:
            snapshot["public_demo"] = True
            snapshot["history"] = {}
            for model, path in (history or {}).items():
                try:
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
                        db.row_factory = sqlite3.Row
                        snapshot["history"][model] = [dict(row) for row in db.execute(
                            "SELECT id,ts_ms,level,text,robot_id,request_id FROM events ORDER BY id DESC LIMIT 60")]
                except sqlite3.Error:
                    snapshot["history"][model] = None
            return web.json_response(snapshot, headers={"Cache-Control": "no-store"})
        snapshot["view_only"] = True
        present = {robot["model"] for robot in snapshot["robots"]}
        snapshot["model_previews"] = [
            dict(id="preview:" + model, model=model, name=name, category=category, transport=transport)
            for model, (name, category, transport) in MODELS.items() if model not in present
        ]
        return web.json_response(snapshot, headers={"Cache-Control": "no-store"})

    async def account(request):
        user = request["console_user"]
        action = request.match_info["action"]
        if request.method == "GET":
            return web.json_response(user, headers={"Cache-Control": "no-store"})
        if action == "logout":
            accounts.logout(request.cookies.get(cookie_name, ""))
            response = web.json_response({"ok": True})
            response.del_cookie(cookie_name, secure=True, httponly=True, samesite="Strict")
            return response
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError("个人资料格式无效")
            if action == "profile":
                user = accounts.update(user["username"], data)
                response = web.json_response(user, headers={"Cache-Control": "no-store"})
            else:
                accounts.change_password(user["username"], data.get("current_password"), data.get("new_password"))
                response = web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})
                session_cookie(response, user["username"])
            gateway.state.event("info", "account." + action, user["username"] + " · " +
                                ("个人资料已更新" if action == "profile" else "登录密码已更新"))
            return response
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    for resource in ("auth.css", "auth.js"):
        app.router.add_get("/" + resource, asset)
    if public_demo:
        app.router.add_get("/viewer/register", register)
        app.router.add_post("/viewer/register", register)
    app.router.add_get("/api/account/{action:profile}", account)
    app.router.add_post("/api/account/{action:profile|password|logout}", account)
    app[VIEW_ONLY] = True
    if public_demo:
        app.router.add_post("/api/{kind:stop-challenge|stop|release-challenge|release|scenario}", gateway.operator)
    app.router.add_post("/viewer/login", login)
    add_algorithm_routes(app, gateway, writable=public_demo)
    app.router.add_get("/api/viewer/snapshot", viewer_snapshot)
    add_monitor_routes(app, gateway)
    return app


def add_hoop_routes(app, gateway, *, close_sessions=True):
    app.router.add_get("/ws/hoop/control", gateway.control_channel)
    app.router.add_get("/ws/hoop/perception", gateway.perception_channel)
    if close_sessions:
        app.on_shutdown.append(gateway.close_hoop)


def create_hoop_app(gateway, *, close_sessions=True):
    app = web.Application(middlewares=[access], client_max_size=8192)
    app[GATEWAY] = gateway
    add_hoop_routes(app, gateway, close_sessions=close_sessions)
    return app


async def index(request):
    if request.app.get(VIEW_ONLY):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        return web.Response(text=html.replace("<html ", "<html data-view-only ", 1), content_type="text/html",
                            headers={"Cache-Control": "no-store"})
    return web.FileResponse(WEB / "index.html")


async def asset(request):
    return web.FileResponse(WEB / request.path.lstrip("/"))
