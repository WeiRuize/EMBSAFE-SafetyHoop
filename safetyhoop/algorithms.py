"""Algorithm artifacts and desired selections; uploaded code is never executed."""
import hashlib
import secrets
from pathlib import PurePosixPath

from aiohttp import web

from .adapters import MODELS
from .protocol import now_ms

MAX_UPLOAD = 20 * 1024 * 1024
FIELDS = "id,name,version,filename,model,size,sha256,uploaded_by,created_ms"


def add_algorithm_routes(app, gateway, *, writable=True):
    db = gateway.state.db
    db.executescript("""
        CREATE TABLE IF NOT EXISTS algorithms (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, version TEXT NOT NULL,
            filename TEXT NOT NULL, model TEXT NOT NULL, size INTEGER NOT NULL,
            sha256 TEXT NOT NULL, uploaded_by TEXT NOT NULL, created_ms INTEGER NOT NULL,
            artifact BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS algorithm_selections (
            robot_id TEXT PRIMARY KEY, algorithm_id TEXT NOT NULL,
            selected_by TEXT NOT NULL, selected_ms INTEGER NOT NULL
        );
    """)

    def fail(text, status=400):
        return web.json_response({"error": text}, status=status)

    def actor(request):
        return request.get("console_user", {}).get("username", "local-operator")

    async def listing(request):
        return web.json_response({
            "algorithms": [dict(row) for row in db.execute(f"SELECT {FIELDS} FROM algorithms ORDER BY created_ms DESC")],
            "selections": {row["robot_id"]: dict(row) for row in db.execute("SELECT * FROM algorithm_selections")},
            "execution_connected": False,
            "writable": writable,
        }, headers={"Cache-Control": "no-store"})

    async def upload(request):
        values = {k: request.query.get(k, "").strip() for k in ("name", "version", "filename", "model")}
        if any(not v or len(v) > 120 or any(ord(c) < 32 for c in v) for v in values.values()):
            return fail("请填写有效的算法名称、版本和适用机型")
        filename = values["filename"]
        if (PurePosixPath(filename).name != filename or "\\" in filename
                or PurePosixPath(filename).suffix.lower() not in (".py", ".onnx", ".zip")):
            return fail("请选择 .py、.onnx 或 .zip 文件")
        if values["model"] not in MODELS and values["model"] != "all":
            return fail("适用机型无效")
        if request.content_length is not None and request.content_length > MAX_UPLOAD:
            return fail("文件不能超过 20 MB", 413)
        content = bytearray()
        async for chunk in request.content.iter_chunked(65536):
            if len(content) + len(chunk) > MAX_UPLOAD:
                return fail("文件不能超过 20 MB", 413)
            content.extend(chunk)
        if not content:
            return fail("不能上传空文件")
        algorithm_id = secrets.token_hex(16)
        user = actor(request)
        with db:
            db.execute("INSERT INTO algorithms VALUES(?,?,?,?,?,?,?,?,?,?)", (
                algorithm_id, values["name"], values["version"], filename, values["model"], len(content),
                hashlib.sha256(content).hexdigest(), user, now_ms(), bytes(content)))
        gateway.state.event("info", "algorithm.upload", f"{user} · 上传算法 {values['name']} {values['version']}")
        return web.json_response({"id": algorithm_id}, status=201)

    async def select(request):
        try:
            data = await request.json()
        except (ValueError, UnicodeError):
            return fail("算法选择格式无效")
        if not isinstance(data, dict):
            return fail("算法选择格式无效")
        robot_id, algorithm_id = data.get("robot_id"), data.get("algorithm_id")
        if not isinstance(robot_id, str) or robot_id not in gateway.state.robots:
            return fail("目标机器人不存在", 404)
        if algorithm_id is not None:
            if not isinstance(algorithm_id, str):
                return fail("算法选择格式无效")
            row = db.execute("SELECT model FROM algorithms WHERE id=?", (algorithm_id,)).fetchone()
            if row is None:
                return fail("算法不存在", 404)
            if row["model"] not in ("all", gateway.state.robots[robot_id]["model"]):
                return fail("算法不适用于当前机型", 409)
        user = actor(request)
        with db:
            if algorithm_id is None:
                db.execute("DELETE FROM algorithm_selections WHERE robot_id=?", (robot_id,))
            else:
                db.execute("INSERT OR REPLACE INTO algorithm_selections VALUES(?,?,?,?)",
                           (robot_id, algorithm_id, user, now_ms()))
        gateway.state.event("info", "algorithm.select", f"{user} · 算法选择 {algorithm_id or 'none'}", robot_id=robot_id)
        return web.json_response({"ok": True, "execution_connected": False})

    app.router.add_get("/api/algorithms", listing)
    if writable:
        app.router.add_post("/api/algorithms", upload)
        app.router.add_post("/api/algorithms/selection", select)
