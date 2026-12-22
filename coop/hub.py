"""WebSocket hub of the co-op server (aiohttp).

POST /api/rooms        creates a room, answers {"code": ..., "path": "/r/<code>"}
GET  /ws/<code>        WebSocket of one room; the first client message must be {"type": "hello", "name": ...}
GET  /healthz          liveness probe for Docker
"""
import asyncio
import json
import pathlib
from collections import defaultdict, deque

from aiohttp import WSMsgType, web

from .rooms import Registry, RoomError

STATIC = pathlib.Path(__file__).parent / "static"
MAX_MESSAGE = 64 * 1024
HELLO_TIMEOUT = 10
HEARTBEAT = 30
CREATE_LIMIT = 10  # rooms per client address and hour
CREATE_WINDOW = 3600
REAP_INTERVAL = 60

# websocket close codes (4000 range is free for applications)
CLOSE_NOT_FOUND = 4404
CLOSE_FULL = 4409
CLOSE_EXPIRED = 4410
CLOSE_BAD_HELLO = 4400


def client_address(request, trust_proxy):
    if trust_proxy:
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:  # the proxy appends the real address last
            return forwarded.split(",")[-1].strip()
    return request.remote or "unknown"


async def create_room(request):
    app = request.app
    address = client_address(request, app["trust_proxy"])
    now = app["registry"].clock()
    recent = app["creations"][address]
    while recent and now - recent[0] > CREATE_WINDOW:
        recent.popleft()
    if len(recent) >= CREATE_LIMIT:
        return web.json_response({"error": "rate_limited"}, status=429)
    try:
        room = app["registry"].create()
    except RoomError as error:
        return web.json_response({"error": error.code}, status=503)
    recent.append(now)
    # The local planner page (another origin) creates rooms with a plain fetch. The answer holds no credentials.
    return web.json_response({"code": room.code, "path": f"/r/{room.code}"}, headers={"Access-Control-Allow-Origin": "*"})


async def landing(request):
    """Page behind a room link: tells the invited player what to do (the planner itself runs on their own PC)."""
    return web.FileResponse(STATIC / "room.html", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                                                "Referrer-Policy": "no-referrer"})


async def healthz(request):
    return web.json_response({"ok": True, "rooms": len(request.app["registry"].rooms)})


async def _broadcast(app, code, event, skip=None):
    for member_id, ws in list(app["sockets"].get(code, {}).items()):
        if member_id != skip and not ws.closed:
            try:
                await ws.send_json(event)
            except ConnectionError:
                pass  # that client is gone; its own handler cleans up


async def websocket(request):
    app = request.app
    registry = app["registry"]
    code = request.match_info["code"]
    ws = web.WebSocketResponse(heartbeat=HEARTBEAT, max_msg_size=MAX_MESSAGE)
    await ws.prepare(request)

    room = registry.get(code)
    if room is None:
        await ws.close(code=CLOSE_NOT_FOUND, message=b"room_not_found")
        return ws

    try:
        first = await asyncio.wait_for(ws.receive(), HELLO_TIMEOUT)
        hello = json.loads(first.data) if first.type == WSMsgType.TEXT else None
    except (asyncio.TimeoutError, ValueError):
        hello = None
    if not isinstance(hello, dict) or hello.get("type") != "hello":
        await ws.close(code=CLOSE_BAD_HELLO, message=b"hello_required")
        return ws

    try:
        member = room.join(hello.get("name"), registry.clock())
    except RoomError as error:
        await ws.close(code=CLOSE_FULL, message=error.code.encode())
        return ws

    sockets = app["sockets"].setdefault(code, {})
    sockets[member.id] = ws
    await ws.send_json(room.snapshot(member.id))
    await _broadcast(app, code, {"type": "joined", "member": member.public()}, skip=member.id)
    try:
        async for message in ws:
            if message.type != WSMsgType.TEXT:
                continue
            try:
                event = room.handle(member.id, json.loads(message.data), registry.clock())
            except ValueError:
                await ws.send_json({"type": "error", "code": "bad_json"})
                continue
            except RoomError as error:
                await ws.send_json({"type": "error", "code": error.code})
                continue
            if event is not None:
                await _broadcast(app, code, event)
    finally:
        sockets.pop(member.id, None)
        if not sockets:
            app["sockets"].pop(code, None)
        if room.leave(member.id, registry.clock()) is not None:
            await _broadcast(app, code, {"type": "left", "member": member.id})
    return ws


async def _reaper(app):
    while True:
        await asyncio.sleep(app["reap_interval"])
        for room in app["registry"].expire():
            for ws in list(app["sockets"].pop(room.code, {}).values()):
                await ws.close(code=CLOSE_EXPIRED, message=b"room_expired")


async def _start_reaper(app):
    task = asyncio.create_task(_reaper(app))
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


def make_app(registry=None, trust_proxy=False, reap_interval=REAP_INTERVAL):
    app = web.Application()
    app["registry"] = registry or Registry()
    app["sockets"] = {}  # room code -> {member id -> WebSocketResponse}
    app["creations"] = defaultdict(deque)
    app["trust_proxy"] = trust_proxy
    app["reap_interval"] = reap_interval
    app.router.add_post("/api/rooms", create_room)
    app.router.add_get("/ws/{code}", websocket)
    app.router.add_get("/healthz", healthz)
    app.router.add_get("/", landing)
    app.router.add_get("/r/{code}", landing)
    app.cleanup_ctx.append(_start_reaper)
    return app
