"""SHIYIN-AI 片场服务移植，提供工程版本、模型资产、限时分享与街区取材。"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager, closing
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import struct
import time
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse

LIMIT = 8_000_000
AI_SET_MESSAGE_MAX_LENGTH = 2_000_000
KEY = re.compile(r"^[A-Za-z0-9_:-]{1,120}$")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")


def validate_project(value):
    if not isinstance(value, dict) or value.get("version") != 1:
        raise HTTPException(422, "不支持的片场工程")
    try:
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (ValueError, TypeError):
        raise HTTPException(422, "工程包含无效数值")
    if len(raw.encode()) > LIMIT or not isinstance(value.get("objects"), list) or len(value["objects"]) > 600:
        raise HTTPException(413, "片场工程过大")
    return raw


class AISetStore:
    def __init__(self, root):
        self.root = Path(root) / "ai-set"
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "projects.sqlite3"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS workspaces(owner TEXT,key TEXT,project TEXT,revision INTEGER DEFAULT 0,live TEXT DEFAULT '{}',PRIMARY KEY(owner,key));
                CREATE TABLE IF NOT EXISTS assistant_tasks(
                    owner TEXT, workspace TEXT, id TEXT, saved_at INTEGER, task TEXT,
                    PRIMARY KEY(owner,workspace,id)
                );
                CREATE TABLE IF NOT EXISTS assistant_selection(
                    owner TEXT, workspace TEXT, active_id TEXT, selected_at INTEGER,
                    PRIMARY KEY(owner,workspace)
                );
                CREATE TABLE IF NOT EXISTS versions(id TEXT PRIMARY KEY,owner TEXT,key TEXT,name TEXT,project TEXT,created REAL);
                CREATE INDEX IF NOT EXISTS versions_owner ON versions(owner,key,created);
                CREATE TABLE IF NOT EXISTS links(hash TEXT PRIMARY KEY,owner TEXT,key TEXT,role TEXT,expires REAL,project TEXT,seq INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS commands(link TEXT,seq INTEGER,body TEXT,created REAL,PRIMARY KEY(link,seq));
            """)

    def connection(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def db(self):
        with closing(self.connection()) as db, db:
            yield db

    def asset_root(self, owner):
        path = self.root / "assets" / hashlib.sha256(owner.encode()).hexdigest()[:32]
        path.mkdir(parents=True, exist_ok=True)
        return path

    def link(self, token):
        if not TOKEN.fullmatch(token):
            raise HTTPException(404, "分享不存在")
        with self.db() as db:
            row = db.execute("SELECT * FROM links WHERE hash=?", (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        if not row or row["expires"] < time.time():
            raise HTTPException(410, "分享已失效或已撤销")
        return dict(row)


def install_ai_set(app, *, data_root, web_root, owner, assistant, video_root=None):
    if getattr(app.state, "ai_set_service", None):
        return
    from .creative_resources import install_web_recovery
    install_web_recovery(app, Path(__file__).resolve().parents[1], Path(web_root))
    store = AISetStore(data_root)
    app.state.ai_set_service = store
    router = APIRouter(prefix="/api/ai-set")
    from .ai_set_reference_images import install_assistant_images
    images = install_assistant_images(router, store, owner)
    search_cache = {}
    search_lock = asyncio.Lock()
    last_search_at = 0.0

    @router.get("/assistant/providers")
    async def assistant_providers(request: Request):
        return await asyncio.to_thread(assistant.public, await owner(request))

    @router.post("/assistant/stream")
    async def assistant_stream(request: Request):
        account = await owner(request)
        payload = await body(request)
        payload['image_parts'] = await asyncio.to_thread(images.model_parts, account, payload)

        async def events():
            queue = asyncio.Queue(maxsize=32)

            async def publish(delta):
                if delta:
                    await queue.put({"type": "delta", "delta": str(delta)})

            async def generate():
                try:
                    result = await assistant.complete(account, payload, publish)
                    await queue.put({"type": "done", "result": result})
                except HTTPException as exc:
                    await queue.put({"type": "error", "detail": exc.detail, "status": exc.status_code})
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await queue.put({"type": "error", "detail": "片场助手请求失败，请稍后重试"})

            task = asyncio.create_task(generate())
            try:
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=10)
                    except asyncio.TimeoutError:
                        yield ": waiting\n\n"
                        continue
                    yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                    if event["type"] in {"done", "error"}:
                        break
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
        })

    def key(value):
        if not KEY.fullmatch(value):
            raise HTTPException(422, "片场ID无效")
        return value

    async def body(request, limit=LIMIT):
        chunks = bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks) > limit:
                raise HTTPException(413, "请求过大")
        try:
            value = json.loads(chunks, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid number')))
            if not isinstance(value, dict):
                raise ValueError('expected object')
            return value
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(422, "JSON无效")

    @router.get("/assistant/history/{workspace}")
    async def assistant_history(workspace: str, request: Request):
        scope = (await owner(request), key(workspace))
        with store.db() as db:
            rows = db.execute(
                "SELECT task FROM assistant_tasks WHERE owner=? AND workspace=?", scope
            ).fetchall()
            active = db.execute(
                "SELECT active_id,selected_at FROM assistant_selection WHERE owner=? AND workspace=?", scope
            ).fetchone()
        return JSONResponse({
            "version": 1, "tasks": [json.loads(row["task"]) for row in rows],
            "activeId": active["active_id"] if active else "",
            "selectedAt": active["selected_at"] if active else 0,
        }, headers={"Cache-Control": "no-store"})

    @router.put("/assistant/history/{workspace}")
    async def save_assistant_history(workspace: str, request: Request):
        scope = (await owner(request), key(workspace))
        payload = await body(request)
        tasks = payload.get("tasks")
        active_id = payload.get("activeId")
        selected_at = payload.get("selectedAt")

        def stamp(value):
            return type(value) is int and 0 <= value <= 2**53 - 1

        if (payload.get("version") != 1 or not isinstance(tasks, list)
                or not isinstance(active_id, str) or len(active_id) > 100 or not stamp(selected_at)):
            raise HTTPException(422, "会话记录格式无效")
        rows = []
        for task in tasks:
            if (not isinstance(task, dict) or not isinstance(task.get("id"), str)
                    or not 1 <= len(task["id"]) <= 100 or not stamp(task.get("savedAt"))
                    or not isinstance(task.get("messages"), list)):
                raise HTTPException(422, "会话内容格式无效")
            rows.append((*scope, task["id"], task["savedAt"], json.dumps(task, ensure_ascii=True)))

        with store.db() as db:
            db.executemany("""
                INSERT INTO assistant_tasks VALUES(?,?,?,?,?)
                ON CONFLICT(owner,workspace,id) DO UPDATE SET saved_at=excluded.saved_at,task=excluded.task
                WHERE excluded.saved_at > assistant_tasks.saved_at
            """, rows)
            if active_id:
                db.execute("""
                    INSERT INTO assistant_selection VALUES(?,?,?,?)
                    ON CONFLICT(owner,workspace) DO UPDATE SET active_id=excluded.active_id,selected_at=excluded.selected_at
                    WHERE excluded.selected_at > assistant_selection.selected_at
                """, (*scope, active_id, selected_at))
        return {"saved": True}

    @router.get("/capabilities")
    async def capabilities(request: Request):
        await owner(request)
        return {"versions": True, "sharing": True, "control": True, "maps": True, "assets": True,
                "assistant_stream": True,
                "assistant_message_max_length": AI_SET_MESSAGE_MAX_LENGTH}

    @router.get("/workspaces/{workspace}")
    async def current(workspace: str, request: Request):
        account = await owner(request)
        with store.db() as db:
            row = db.execute("SELECT project FROM workspaces WHERE owner=? AND key=?",
                             (account, key(workspace))).fetchone()
        return {"project": json.loads(row[0]) if row else None}

    @router.put("/workspaces/{workspace}")
    async def save_current(workspace: str, request: Request):
        account = await owner(request)
        payload = await body(request)
        raw = validate_project(payload.get("project"))
        with store.db() as db:
            row = db.execute("SELECT revision FROM workspaces WHERE owner=? AND key=?", (account, key(workspace))).fetchone()
            revision = row[0] + 1 if row else 1
            db.execute("INSERT INTO workspaces(owner,key,project,revision) VALUES(?,?,?,?) ON CONFLICT(owner,key) DO UPDATE SET project=excluded.project,revision=excluded.revision", (account, workspace, raw, revision))
        return {"revision": revision}

    @router.get("/workspaces/{workspace}/versions")
    async def versions(workspace: str, request: Request):
        with store.db() as db:
            rows = db.execute("SELECT id,name,created FROM versions WHERE owner=? AND key=? ORDER BY created DESC LIMIT 40", (await owner(request), key(workspace))).fetchall()
        return {"versions": [dict(r) for r in rows]}

    @router.post("/workspaces/{workspace}/versions")
    async def create_version(workspace: str, request: Request):
        account = await owner(request)
        payload = await body(request)
        raw = validate_project(payload.get("project"))
        version = secrets.token_hex(16)
        with store.db() as db:
            db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?)", (version, account, key(workspace), str(payload.get("name") or "手动版本")[:200], raw, time.time()))
            db.execute("DELETE FROM versions WHERE owner=? AND key=? AND id NOT IN (SELECT id FROM versions WHERE owner=? AND key=? ORDER BY created DESC LIMIT 40)", (account, workspace, account, workspace))
        return {"id": version}

    @router.get("/workspaces/{workspace}/versions/{version}")
    async def load_version(workspace: str, version: str, request: Request):
        with store.db() as db:
            row = db.execute("SELECT project FROM versions WHERE owner=? AND key=? AND id=?", (await owner(request), key(workspace), version)).fetchone()
        if not row:
            raise HTTPException(404, "版本不存在")
        return {"project": json.loads(row[0])}

    @router.post("/assets")
    async def upload_model(request: Request):
        account = await owner(request)
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > 50 * 1024**2:
                raise HTTPException(413, "模型超过50MB")
        if len(content) < 20 or content[:4] != b"glTF" or struct.unpack_from("<I", content, 8)[0] != len(content):
            raise HTTPException(422, "需要完整的GLB模型")
        name = hashlib.sha256(content).hexdigest() + ".glb"
        target = store.asset_root(account) / name
        if not target.exists():
            temp = target.with_suffix("." + secrets.token_hex(4) + ".tmp")
            temp.write_bytes(content)
            temp.replace(target)
        return {"url": "/api/ai-set/assets/" + name, "name": name, "bytes": len(content)}

    @router.get("/assets/{name}")
    async def model_asset(name: str, request: Request):
        if not re.fullmatch(r"[0-9a-f]{64}\.glb", name):
            raise HTTPException(404)
        target = store.asset_root(await owner(request)) / name
        if not target.is_file():
            raise HTTPException(404)
        return FileResponse(target, media_type="model/gltf-binary")

    @router.post("/workspaces/{workspace}/links")
    async def create_link(workspace: str, request: Request):
        payload = await body(request)
        account = await owner(request)
        raw = validate_project(payload.get("project"))
        role = payload.get("role", "view")
        if role not in {"view", "control"}:
            raise HTTPException(422, "分享权限无效")
        hours = payload.get("hours", 24)
        if not isinstance(hours, (int, float)) or not math.isfinite(hours) or hours < 1 or hours > 168:
            raise HTTPException(422, "有效期为1～168小时")
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        expires = time.time() + hours * 3600
        with store.db() as db:
            active = db.execute("SELECT count(*) FROM links WHERE owner=? AND expires>?", (account, time.time())).fetchone()[0]
            if active >= 30:
                raise HTTPException(409, "有效分享已达30个，请先撤销旧分享")
            db.execute("INSERT INTO links(hash,owner,key,role,expires,project) VALUES(?,?,?,?,?,?)", (digest, account, key(workspace), role, expires, raw))
            db.execute("INSERT INTO workspaces(owner,key,project,revision) VALUES(?,?,?,1) ON CONFLICT(owner,key) DO UPDATE SET project=excluded.project,revision=workspaces.revision+1", (account, workspace, raw))
        base = str(request.base_url).rstrip("/")
        addresses = []
        try:
            addresses = sorted({a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET) if not a[4][0].startswith("127.")})
        except OSError:
            pass
        port = request.url.port or 80
        path = "/ai-set/public/" + token + "/page"
        return {"id": digest, "url": base + path, "lan_urls": [f"http://{a}:{port}{path}" for a in addresses], "role": role, "expires": expires}

    @router.get("/workspaces/{workspace}/links")
    async def list_links(workspace: str, request: Request):
        with store.db() as db:
            rows = db.execute("SELECT hash AS id,role,expires FROM links WHERE owner=? AND key=? AND expires>?", (await owner(request), key(workspace), time.time())).fetchall()
        return {"links": [dict(r) for r in rows]}

    @router.delete("/workspaces/{workspace}/links/{link}")
    async def revoke_link(workspace: str, link: str, request: Request):
        with store.db() as db:
            db.execute("UPDATE links SET expires=0 WHERE hash=? AND owner=? AND key=?", (link, await owner(request), key(workspace)))
        return {"ok": True}

    @router.post("/workspaces/{workspace}/live")
    async def live(workspace: str, request: Request):
        payload = await body(request, 16000)
        account = await owner(request)
        data = {k: payload[k] for k in ("time", "playing", "view") if k in payload}
        live_json = json.dumps(data, allow_nan=False)
        ack = payload.get("ack") or {}
        workspace_key = key(workspace)
        def sync_live():
            db = store.connection()
            try:
                with db:
                    now = time.time()
                    shared = db.execute("SELECT 1 FROM links WHERE owner=? AND key=? AND expires>? LIMIT 1", (account, workspace_key, now)).fetchone() is not None
                    # 无有效分享时没有读者，不写库；有分享时值未变化也不产生写事务。
                    if shared:
                        db.execute("UPDATE workspaces SET live=? WHERE owner=? AND key=? AND live IS NOT ?", (live_json, account, workspace_key, live_json))
                    for digest, seq in ack.items():
                        db.execute("DELETE FROM commands WHERE link=? AND seq<=? AND link IN (SELECT hash FROM links WHERE owner=? AND key=?)", (digest, int(seq), account, workspace))
                    rows = db.execute("SELECT c.seq,c.body,c.link FROM commands c JOIN links l ON c.link=l.hash WHERE l.owner=? AND l.key=? AND l.expires>? ORDER BY c.created LIMIT 64", (account, workspace, now)).fetchall() if shared else []
                return shared, rows
            finally:
                db.close()
        # SQLite 访问放到线程池，避免高频同步请求阻塞整个后端事件循环。
        shared, rows = await asyncio.to_thread(sync_live)
        return {"commands": [{"seq": r["seq"], "link": r["link"], **json.loads(r["body"])} for r in rows], "shared": shared}

    @router.get("/maps/search")
    async def search_places(request: Request, q: str = ""):
        nonlocal last_search_at
        await owner(request)
        query = q.strip()
        if not 2 <= len(query) <= 120:
            raise HTTPException(422, "地点名称需要2～120字")
        cached = search_cache.get(query)
        if cached and time.time() - cached[0] < 86400:
            return {"places": cached[1]}
        async with search_lock:
            await asyncio.sleep(max(0, 1.05 - (time.monotonic() - last_search_at)))
            last_search_at = time.monotonic()
            try:
                async with httpx.AsyncClient(timeout=18) as client:
                    result = await client.get(os.environ.get("AI_SET_GEOCODER_URL", "https://photon.komoot.io/api/"), params={"q": query, "limit": "5"}, headers={"User-Agent": "SHIYIN-AI-SceneEditor/1.0 (https://github.com/luojiang419/SHIYIN-AI-source)"})
                    result.raise_for_status()
                    data = result.json()
                places = [{"name": " · ".join(str(v["properties"].get(k, "")) for k in ("name", "city", "state", "country") if v["properties"].get(k))[:300], "lat": float(v["geometry"]["coordinates"][1]), "lon": float(v["geometry"]["coordinates"][0])} for v in data.get("features", [])[:5]]
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise HTTPException(502, "地点检索暂不可用，可直接填写经纬度或导入地图文件")
            if len(search_cache) >= 100:
                search_cache.pop(next(iter(search_cache)))
            search_cache[query] = (time.time(), places)
            return {"places": places}

    @router.post("/maps")
    async def map_data(request: Request):
        await owner(request)
        p = await body(request, 10000)
        lat, lon, radius = p.get("lat"), p.get("lon"), p.get("radius", 200)
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (lat, lon, radius)) or not -85 <= lat <= 85 or not -180 <= lon <= 180 or not 50 <= radius <= 500:
            raise HTTPException(422, "需要有效经纬度，半径50～500米")
        delta = radius / 111320
        dx = delta / math.cos(math.radians(lat))
        bbox = f"{lat-delta},{lon-dx},{lat+delta},{lon+dx}"
        query = f'[out:json][timeout:18];(way["building"]({bbox});way["highway"]({bbox});way["waterway"]({bbox}););out geom;'
        endpoint = os.environ.get("AI_SET_OVERPASS_URL", "")
        method = "POST" if endpoint else "GET"
        url = endpoint or "https://api.openstreetmap.org/api/0.6/map"
        arguments = {"data": {"data": query}} if endpoint else {"params": {"bbox": f"{lon-dx},{lat-delta},{lon+dx},{lat+delta}"}}
        try:
            async with httpx.AsyncClient(timeout=25) as client:
                async with client.stream(method, url, **arguments, headers={"User-Agent": "SHIYIN-AI-SceneEditor/1.0", "Accept": "application/json"}) as r:
                    r.raise_for_status()
                    raw = bytearray()
                    async for chunk in r.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 5_000_000:
                            raise HTTPException(413, "该区域元素过多，请缩小半径")
            value = json.loads(raw)
            elements = value.get("elements", [])
            nodes = {n["id"]: n for n in elements if n.get("type") == "node"}
            ways = []
            for way in elements:
                tags = way.get("tags", {})
                if way.get("type") != "way" or not any(k in tags for k in ("building", "highway", "waterway")):
                    continue
                geometry = way.get("geometry") or [{"lat": nodes[n]["lat"], "lon": nodes[n]["lon"]} for n in way.get("nodes", []) if n in nodes]
                if len(geometry) >= 2:
                    ways.append({"type": "way", "id": way["id"], "tags": tags, "geometry": geometry[:1000]})
                if len(ways) >= 550:
                    break
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise HTTPException(502, "公开街区服务暂不可用，可导入OSM/Overpass JSON文件")
        return {"elements": ways, "origin": [lat, lon], "attribution": "© OpenStreetMap contributors · ODbL", "license": "https://www.openstreetmap.org/copyright"}

    from .ai_set_whitebox import install_whitebox
    install_whitebox(router, store, Path(video_root) if video_root else store.root / 'whitebox', owner)
    app.include_router(router)

    def published_project(link):
        if link["role"] == "control":
            with store.db() as db:
                row = db.execute("SELECT project FROM workspaces WHERE owner=? AND key=?", (link["owner"], link["key"])).fetchone()
            if row:
                return json.loads(row[0])
        return json.loads(link["project"])

    async def public_response(request):
        rest = request.url.path.removeprefix("/ai-set/public/").split("/")
        if len(rest) < 2:
            raise HTTPException(404)
        token, action = rest[0], rest[1]
        link = store.link(token)
        if action == "page" and request.method == "GET":
            html = (Path(web_root) / "ai-set/shared.html").read_text(encoding="utf-8")
            return HTMLResponse(html.replace("__AI_SET_BASE__", "/ai-set/public/" + token))
        if action == "runtime.js" and request.method == "GET":
            return FileResponse(Path(web_root) / "ai-set/shared.js", media_type="text/javascript")
        if action == "state" and request.method == "GET":
            project = published_project(link)
            for o in project["objects"]:
                if o.get("assetUrl", "").startswith("/api/ai-set/assets/"):
                    o["assetUrl"] = "/ai-set/public/" + token + "/asset/" + o["assetUrl"].rsplit("/", 1)[-1]
                elif o.get("assetUrl"):
                    o.pop("assetUrl", None)
            with store.db() as db:
                workspace = db.execute("SELECT live FROM workspaces WHERE owner=? AND key=?", (link["owner"], link["key"])).fetchone()
            return JSONResponse({"project": project, "role": link["role"], "live": json.loads(workspace[0]) if workspace else {}})
        if action == "asset" and len(rest) == 3 and request.method == "GET":
            name = rest[2]
            allowed = {o.get("assetUrl", "").rsplit("/", 1)[-1] for o in published_project(link)["objects"] if o.get("assetUrl", "").startswith("/api/ai-set/assets/")}
            if name not in allowed or not re.fullmatch(r"[0-9a-f]{64}\.glb", name):
                raise HTTPException(404)
            return FileResponse(store.asset_root(link["owner"]) / name, media_type="model/gltf-binary")
        if action == "commands" and request.method == "POST":
            if link["role"] != "control":
                raise HTTPException(403, "此链接仅可观看")
            payload = await body(request, 3000)
            command = payload.get("command")
            if command not in {"play", "pause", "seek", "home", "shot", "view"}:
                raise HTTPException(422, "控制指令无效")
            value = payload.get("value")
            if command in {"seek", "shot"} and (not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 300):
                raise HTTPException(422, "控制参数无效")
            if command == "view":
                if not isinstance(value, dict) or not all(isinstance(value.get(k), list) and len(value[k]) == 3 and all(isinstance(n, (int, float)) and math.isfinite(n) and abs(n) <= 2000 for n in value[k]) for k in ("position", "target")) or not isinstance(value.get("fov"), (int, float)) or not 10 <= value["fov"] <= 110:
                    raise HTTPException(422, "相机参数无效")
            with store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                count = db.execute("SELECT count(*) FROM commands WHERE link=?", (link["hash"],)).fetchone()[0]
                if count >= 64:
                    raise HTTPException(429, "请等待片场处理已有指令")
                db.execute("UPDATE links SET seq=seq+1 WHERE hash=?", (link["hash"],))
                seq = db.execute("SELECT seq FROM links WHERE hash=?", (link["hash"],)).fetchone()[0]
                db.execute("INSERT INTO commands VALUES(?,?,?,?)", (link["hash"], seq, json.dumps({"command": command, "value": value}), time.time()))
            return JSONResponse({"ok": True, "seq": seq})
        raise HTTPException(404)

    @app.middleware("http")
    async def ai_set_public_gate(request: Request, call_next):
        if not request.url.path.startswith("/ai-set/public/"):
            return await call_next(request)
        try:
            response = await public_response(request)
        except HTTPException as e:
            response = JSONResponse({"detail": e.detail}, status_code=e.status_code)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response
