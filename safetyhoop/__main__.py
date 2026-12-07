import argparse
import asyncio
import json
import logging
import os
from contextlib import AsyncExitStack
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web

from .adapters import MODELS, configured_control
from .demo import run_demo
from .protocol import ident, label
from .security import HoopIdentity, server_tls
from .server import GATEWAY, create_app, create_console_app, create_hoop_app, create_viewer_app


def load_config(path):
    config = json.loads(Path(path).read_text())
    if not isinstance(config, dict):
        raise ValueError("真机配置需要 JSON 对象")
    robot = config["robot"]
    ident(robot, "id")
    model = robot["model"]
    if model not in MODELS:
        raise ValueError("不支持的机型")
    if type(robot.get("simulate_stop", False)) is not bool:
        raise ValueError("robot.simulate_stop 必须为布尔值")
    if "interlock_socket" in robot:
        if robot.get("simulate_stop") or not Path(robot["interlock_socket"]).is_absolute():
            raise ValueError("运动联锁 Socket 需要真机模式与绝对路径")
    if "interlock_scope" in robot and (
        not robot.get("interlock_socket") or configured_control(robot) is None
    ):
        raise ValueError("联锁范围需要匹配机型、控制路径与 interlock_socket")
    if model == "go2" and robot.get("stop_backend", "sdk") not in ("sdk", "vendor-ros"):
        raise ValueError("Go2 stop_backend 需要 sdk 或 vendor-ros")
    if model == "go2" and "ros_fastdds_profile" in robot:
        profile = Path(robot["ros_fastdds_profile"])
        if robot.get("stop_backend") != "vendor-ros" or not profile.is_absolute() or not profile.is_file():
            raise ValueError("Go2 ROS Fast DDS 配置需要 vendor-ros 和现有绝对路径")
    HoopIdentity.from_config(config)
    if model in ("go2", "piper") or (model == "ranger-mini" and "interface" in robot):
        ident(robot, "interface")
    if model == "ranger-mini":
        if robot.get("variant") != "v3" or not Path(robot.get("helper", "")).is_absolute():
            raise ValueError("RANGER MINI 需要 variant=v3 和辅助程序的绝对路径")
    if model == "g1d":
        layout = robot["layout"]
        if layout not in ("fixed", "mobile"):
            raise ValueError("G1-D 需要选择 fixed 或 mobile")
        fields = ("arm_stop_argv", "base_stop_argv") if layout == "mobile" else ("arm_stop_argv",)
        if layout == "fixed" and "base_stop_argv" in robot:
            raise ValueError("fixed 模式只接受双臂停机接口")
        for field in fields:
            argv = robot[field]
            if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv):
                raise ValueError(f"{field} 需要可执行文件和参数数组")
            if not Path(argv[0]).is_absolute():
                raise ValueError(f"{field} 需要使用绝对可执行文件路径")
    if "camera" in config and "cameras" in config:
        raise ValueError("camera 与 cameras 只能配置一个")
    cameras = config.get("cameras", [] if config.get("camera") is None else [config["camera"]])
    if not isinstance(cameras, list):
        raise ValueError("cameras 需要相机配置列表")
    camera_ids = set()
    go2_cameras = 0
    stereo_shapes = {}
    for camera in cameras:
        if not isinstance(camera, dict):
            raise ValueError("相机配置需要 JSON 对象")
        camera_id = ident(camera, "id")
        if camera_id in camera_ids:
            raise ValueError("相机 ID 不能重复")
        camera_ids.add(camera_id)
        if "label" in camera:
            camera["label"] = label(camera, "label", 60)
        if camera["kind"] == "go2" and model == "go2":
            go2_cameras += 1
            if go2_cameras > 1:
                raise ValueError("Go2 SDK 只提供一路机身视频")
            camera.update(interface=robot["interface"], domain=robot.get("domain", 0))
        elif camera["kind"] == "ros2-jpeg":
            if not isinstance(camera.get("topic"), str) or not camera["topic"].startswith("/"):
                raise ValueError("ROS 2 相机需要绝对 topic 名")
        elif camera["kind"] == "teleimager":
            if not isinstance(camera.get("source"), str):
                raise ValueError("TeleImager 相机需要 tcp://HOST:PORT")
            source = urlsplit(camera["source"])
            if (source.scheme != "tcp" or not source.hostname or not source.port or source.path
                    or source.username or source.password or source.query or source.fragment):
                raise ValueError("TeleImager 相机需要 tcp://HOST:PORT")
            if "view" in camera:
                if camera["view"] not in ("left", "right"):
                    raise ValueError("TeleImager 双目视图需要设置为 left 或 right")
                shape = camera.get("stereo_shape")
                if (not isinstance(shape, list) or len(shape) != 2 or
                        not all(type(value) is int and value > 0 for value in shape) or shape[1] % 2):
                    raise ValueError("TeleImager 双目视图需要填写实测 stereo_shape [高, 宽]")
                if stereo_shapes.setdefault(camera["source"], shape) != shape:
                    raise ValueError("同一 TeleImager 流的 stereo_shape 必须一致")
        elif camera["kind"] != "ffmpeg" or not isinstance(camera.get("source"), str) or not camera["source"]:
            raise ValueError("相机需要匹配 Go2 SDK、TeleImager、ROS 2 JPEG 或 FFmpeg 输入")
        camera["robot_id"] = robot["id"]
    if "camera_primary" in config and ident(config, "camera_primary") not in camera_ids:
        raise ValueError("camera_primary 需要匹配一个相机 ID")
    return config


def main():
    parser = argparse.ArgumentParser(description="Safety Hoop 局域网控制网关")
    parser.add_argument("--config", help="启用真机模式并读取配置")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--hoop-host", help="安全箍 mTLS 监听地址，默认与 --host 相同")
    parser.add_argument("--hoop-port", default=8766, type=int)
    parser.add_argument("--database", default="runtime/gateway.sqlite3")
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--client-ca", help="签发安全箍证书的 CA PEM 文件")
    parser.add_argument("--viewer-port", type=int, default=os.getenv("SAFETYHOOP_VIEWER_PORT"),
                        help="启用远程只读入口，仅监听 127.0.0.1")
    parser.add_argument("--public-demo-db", type=Path, help="持久化公网模拟操作，必须搭配独立的查看入口")
    parser.add_argument("--history-db", action="append", default=[], metavar="MODEL=PATH",
                        help="按机型只读展示原网关审计日志")
    args = parser.parse_args()
    history = {}
    for spec in args.history_db:
        model, sep, path = spec.partition("=")
        if not sep or model not in MODELS or not path or model in history:
            parser.error("--history-db 需要唯一的 MODEL=PATH")
        history[model] = Path(path).resolve()
    if args.public_demo_db and (args.config or not args.viewer_port):
        parser.error("公网模拟操作只适用于独立的模拟网关")
    if history and (not args.public_demo_db or args.public_demo_db.resolve() in history.values()):
        parser.error("历史日志必须与模拟运行库分开")
    if not 1 <= args.port <= 65535 or not 1 <= args.hoop_port <= 65535:
        parser.error("端口须为 1–65535")
    if bool(args.cert) != bool(args.key):
        parser.error("--cert 和 --key 需要同时提供")
    config = None
    password = None
    database = str(args.public_demo_db.resolve()) if args.public_demo_db else ":memory:"
    context = None
    hoop_context = None
    loopback = args.host in ("localhost", "127.0.0.1", "::1")
    if args.config:
        if not (args.cert and args.key and args.client_ca):
            parser.error("真机模式需要 --cert、--key 与 --client-ca")
        if args.port == args.hoop_port:
            parser.error("Dashboard 和安全箍需要不同端口")
        try:
            config = load_config(args.config)
            context = server_tls(args.cert, args.key)
            hoop_context = server_tls(args.cert, args.key, args.client_ca)
        except (OSError, TypeError, KeyError, ValueError) as exc:
            parser.error(f"真机或 TLS 配置错误 · {exc}")
        password = os.environ.get("SAFETYHOOP_OPERATOR_PASSWORD", "")
        if len(password) < 16:
            parser.error("真机模式需要设置 SAFETYHOOP_OPERATOR_PASSWORD（至少 16 字符）")
        if args.database == ":memory:":
            parser.error("真机模式需要持久化数据库")
        database = str(Path(args.database).resolve())
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    elif not loopback or args.cert or args.client_ca or args.hoop_host:
        parser.error("模拟模式使用本地 HTTP")
    app = create_app(config=config, password=password, database=database)
    if args.viewer_port is not None:
        if not 1 <= args.viewer_port <= 65535 or args.viewer_port in (args.port, args.hoop_port):
            parser.error("只读入口需要单独的有效端口")
        try:
            viewer_password = Path(os.environ["SAFETYHOOP_VIEWER_PASSWORD_FILE"]).read_text().strip()
        except (KeyError, OSError) as exc:
            parser.error(f"只读入口需要可读的 SAFETYHOOP_VIEWER_PASSWORD_FILE · {exc}")
        if len(viewer_password) < 20 or viewer_password == password:
            parser.error("请为 viewer 设置独立的至少 20 字符口令")

        async def viewer_listener(console_app):
            runner = web.AppRunner(create_viewer_app(console_app[GATEWAY], viewer_password,
                                                     public_demo=bool(args.public_demo_db), history=history), shutdown_timeout=2)
            await runner.setup()
            async def listen():
                while True:
                    site = web.TCPSite(runner, "127.0.0.1", args.viewer_port)
                    try:
                        await site.start()
                        return
                    except OSError as exc:
                        await site.stop()
                        logging.getLogger(__name__).warning("只读端口暂不可用 · %s", exc)
                        await asyncio.sleep(5)
            task = asyncio.create_task(listen())
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await runner.cleanup()
        app.cleanup_ctx.append(viewer_listener)
    if config is None:
        base = "127.0.0.1" if args.host == "localhost" else "[::1]" if args.host == "::1" else args.host

        async def demo_peer():
            while True:
                try:
                    await run_demo(f"http://{base}:{args.port}", app[GATEWAY].token)
                except (OSError, asyncio.TimeoutError):
                    pass
                except Exception:
                    # The simulation has no effect on the gateway or hardware mode.
                    import logging
                    logging.getLogger(__name__).exception("模拟安全箍连接中断")
                await asyncio.sleep(0.5)

        async def launch_demo(_app):
            app[GATEWAY].tasks.add(asyncio.create_task(demo_peer()))

        app.on_startup.append(launch_demo)
    else:
        async def hoop_listener(console_app):
            runner = web.AppRunner(create_hoop_app(console_app[GATEWAY]), shutdown_timeout=2)
            await runner.setup()
            try:
                site = web.TCPSite(runner, args.hoop_host or args.host, args.hoop_port, ssl_context=hoop_context)
                await site.start()
                yield
            finally:
                await runner.cleanup()

        app.cleanup_ctx.append(hoop_listener)
        if link := config.get("board_link"):
            console_tls = server_tls(link["cert"], link["key"])
            peer_tls = server_tls(link["cert"], link["key"], link["client_ca"])

            async def board_listeners(app):
                async def listen():
                    while True:
                        try:
                            async with AsyncExitStack() as stack:
                                for factory, port, tls in ((create_console_app, link["dashboard_port"], console_tls),
                                                           (lambda gw: create_hoop_app(gw, close_sessions=False),
                                                            link["peer_port"], peer_tls)):
                                    runner = web.AppRunner(factory(app[GATEWAY]), shutdown_timeout=2)
                                    await runner.setup()
                                    stack.push_async_callback(runner.cleanup)
                                    await web.TCPSite(runner, link["host"], port, ssl_context=tls).start()
                                await asyncio.Future()
                        except OSError as exc:
                            logging.getLogger(__name__).warning("独立板监听暂未就绪 · %s", exc)
                            await asyncio.sleep(2)
                task = asyncio.create_task(listen())
                try:
                    yield
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            app.cleanup_ctx.append(board_listeners)
    web.run_app(app, host=args.host, port=args.port, ssl_context=context, shutdown_timeout=2)


if __name__ == "__main__":
    main()
