"""Display a TLS-authenticated remote Dashboard through an SSH loopback tunnel."""

import argparse
import asyncio
import base64
import ssl
import sys

from aiohttp import ClientError, ClientSession, ClientTimeout, TCPConnector, WSMsgType, web

READ_PATHS = (
    "/", "/app.js", "/styles.css", "/topology.js", "/api/frame.jpg",
    "/vendor/three.module.js", "/vendor/three.core.js",
)


def create_proxy(port, upstream_port, ca, password):
    local = f"http://127.0.0.1:{port}"
    upstream = f"https://127.0.0.1:{upstream_port}"
    tls = ssl.create_default_context(cafile=ca)
    session = None

    @web.middleware
    async def same_origin(request, handler):
        origin = request.headers.get("Origin")
        if (request.host != f"127.0.0.1:{port}" or origin not in (None, local)
                or (request.path != "/" and request.headers.get("Sec-Fetch-Site") == "cross-site")):
            raise web.HTTPForbidden(text="仅接受本机 Dashboard 同源访问")
        if (request.method == "POST" or request.path == "/ws/dashboard") and origin != local:
            raise web.HTTPForbidden(text="需要 Dashboard 同源请求")
        return await handler(request)

    async def lifecycle(_app):
        nonlocal session
        auth = "Basic " + base64.b64encode(f"operator:{password}".encode()).decode()
        async with ClientSession(connector=TCPConnector(ssl=tls),
                                 headers={"Authorization": auth, "Origin": upstream},
                                 timeout=ClientTimeout(total=12, connect=4)) as client:
            session = client
            yield

    async def http(request):
        body = await request.read() if request.method == "POST" else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        try:
            async with session.request(request.method, upstream + str(request.rel_url), data=body,
                                       headers=headers, allow_redirects=False) as response:
                return web.Response(status=response.status, body=await response.read(), headers={
                    "Content-Type": response.headers.get("Content-Type", "application/octet-stream"),
                    "Cache-Control": "no-store",
                    "Cross-Origin-Resource-Policy": "same-origin",
                    "Content-Security-Policy": "frame-ancestors 'none'",
                    "X-Content-Type-Options": "nosniff",
                })
        except (ClientError, asyncio.TimeoutError):
            raise web.HTTPBadGateway(text="感知塔 Dashboard 连接不可用，检查转发和服务器")

    async def websocket(request):
        try:
            remote = await session.ws_connect(upstream + "/ws/dashboard")
        except (ClientError, asyncio.TimeoutError):
            raise web.HTTPBadGateway(text="感知塔状态通道不可用")
        async with remote:
            browser = web.WebSocketResponse(heartbeat=15, max_msg_size=256)
            await browser.prepare(request)

            async def snapshots():
                async for packet in remote:
                    if packet.type != WSMsgType.TEXT:
                        break
                    await browser.send_str(packet.data)

            relay = asyncio.create_task(snapshots())
            from_browser = asyncio.create_task(browser.receive())
            try:
                await asyncio.wait((relay, from_browser), return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in (relay, from_browser):
                    task.cancel()
                await asyncio.gather(relay, from_browser, return_exceptions=True)
                await browser.close()
            return browser

    app = web.Application(middlewares=[same_origin], client_max_size=8192)
    app.cleanup_ctx.append(lifecycle)
    for path in READ_PATHS:
        app.router.add_get(path, http)
    app.router.add_post("/api/stop-challenge", http)
    app.router.add_post("/api/stop", http)
    app.router.add_post("/api/recheck", http)
    app.router.add_post("/api/prepare-limit-challenge", http)
    app.router.add_post("/api/prepare-limit", http)
    app.router.add_post("/api/release-challenge", http)
    app.router.add_post("/api/release", http)
    app.router.add_get("/ws/dashboard", websocket)
    return app


def main():
    parser = argparse.ArgumentParser(description="在本机打开已通过 SSH 转发的 Dashboard")
    parser.add_argument("--port", type=int, default=8875)
    parser.add_argument("--upstream-port", type=int, default=8876)
    parser.add_argument("--ca", required=True)
    args = parser.parse_args()
    password = sys.stdin.readline().rstrip("\r\n")
    if not password:
        parser.error("通过标准输入提供感知塔 Dashboard 的操作员凭据")
    web.run_app(create_proxy(args.port, args.upstream_port, args.ca, password),
                host="127.0.0.1", port=args.port, shutdown_timeout=2)


if __name__ == "__main__":
    main()
