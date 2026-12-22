import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from aiohttp import WSMsgType
    from aiohttp.test_utils import TestClient, TestServer
    from coop import hub, rooms
except ImportError:  # the co-op server needs aiohttp, the local planner does not
    hub = None


async def recv(ws, timeout=2):
    return await asyncio.wait_for(ws.receive_json(), timeout)


@unittest.skipIf(hub is None, "aiohttp is not installed")
class HubTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.clock = [1000.0]
        registry = rooms.Registry(ttl=100, max_rooms=3, clock=lambda: self.clock[0])
        self.client = TestClient(TestServer(hub.make_app(registry, reap_interval=0.05)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def new_room(self):
        response = await self.client.post("/api/rooms")
        self.assertEqual(response.status, 200)
        return (await response.json())["code"]

    async def join(self, code, name):
        ws = await self.client.ws_connect(f"/ws/{code}")
        await ws.send_json({"type": "hello", "name": name})
        return ws, await recv(ws)

    async def test_create_room_returns_a_secret_code(self):
        response = await self.client.post("/api/rooms")
        data = await response.json()
        self.assertTrue(rooms.valid_code(data["code"]))
        self.assertEqual(data["path"], "/r/" + data["code"])

    async def test_room_creation_answers_cross_origin_fetches(self):
        response = await self.client.post("/api/rooms", headers={"Origin": "http://127.0.0.1:8765"})
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")

    async def test_room_link_serves_the_landing_page(self):
        for path in ("/", "/r/" + "a" * 22):
            response = await self.client.get(path)
            self.assertEqual(response.status, 200)
            self.assertIn("text/html", response.headers["Content-Type"])
            self.assertIn("Raid Planner Co-op", await response.text())

    async def test_healthz(self):
        data = await (await self.client.get("/healthz")).json()
        self.assertEqual(data, {"ok": True, "rooms": 0})

    async def test_unknown_room_is_closed_with_404_code(self):
        ws = await self.client.ws_connect("/ws/" + "a" * 22)
        message = await ws.receive()
        self.assertEqual(message.type, WSMsgType.CLOSE)
        self.assertEqual(ws.close_code, hub.CLOSE_NOT_FOUND)

    async def test_two_players_see_each_other_live(self):
        code = await self.new_room()
        a, welcome_a = await self.join(code, "Alex")
        self.assertEqual(welcome_a["type"], "welcome")
        self.assertEqual([m["name"] for m in welcome_a["members"]], ["Alex"])
        b, welcome_b = await self.join(code, "Bo")
        self.assertEqual([m["name"] for m in welcome_b["members"]], ["Alex", "Bo"])
        joined = await recv(a)
        self.assertEqual(joined, {"type": "joined", "member": {"id": welcome_b["you"], "name": "Bo"}})

        await a.send_json({"type": "quests", "states": {"q1": "done"}})
        for ws in (a, b):  # the sender gets the echo too, so every client applies the same events
            event = await recv(ws)
            self.assertEqual(event, {"type": "quests", "member": welcome_a["you"], "states": {"q1": "done"}})

        await b.send_json({"type": "set", "key": "tick:q1:s1", "value": True})
        for ws in (a, b):
            self.assertEqual((await recv(ws))["key"], "tick:q1:s1")

        await b.close()
        self.assertEqual(await recv(a), {"type": "left", "member": welcome_b["you"]})

    async def test_late_joiner_gets_the_current_state(self):
        code = await self.new_room()
        a, welcome_a = await self.join(code, "Alex")
        await a.send_json({"type": "set", "key": "route", "value": ["x"]})
        await a.send_json({"type": "quests", "states": {"q1": "started"}})
        await recv(a)
        await recv(a)
        _, welcome = await self.join(code, "Late")
        self.assertEqual(welcome["shared"], {"route": ["x"]})
        self.assertEqual(welcome["quests"][str(welcome_a["you"])], {"q1": "started"})

    async def test_sixth_player_is_turned_away(self):
        code = await self.new_room()
        sockets = [(await self.join(code, f"p{i}"))[0] for i in range(5)]
        ws = await self.client.ws_connect(f"/ws/{code}")
        await ws.send_json({"type": "hello", "name": "sixth"})
        await ws.receive()
        self.assertEqual(ws.close_code, hub.CLOSE_FULL)
        self.assertEqual(len(sockets), 5)

    async def test_hello_is_required_first(self):
        code = await self.new_room()
        ws = await self.client.ws_connect(f"/ws/{code}")
        await ws.send_json({"type": "set", "key": "k", "value": 1})
        await ws.receive()
        self.assertEqual(ws.close_code, hub.CLOSE_BAD_HELLO)
        ws = await self.client.ws_connect(f"/ws/{code}")
        await ws.send_str("not json")
        await ws.receive()
        self.assertEqual(ws.close_code, hub.CLOSE_BAD_HELLO)

    async def test_bad_messages_get_an_error_and_keep_the_socket(self):
        code = await self.new_room()
        a, _ = await self.join(code, "Alex")
        await a.send_str("{broken")
        self.assertEqual(await recv(a), {"type": "error", "code": "bad_json"})
        await a.send_json({"type": "quests", "states": {"q": "nonsense"}})
        self.assertEqual(await recv(a), {"type": "error", "code": "bad_quests"})
        await a.send_json({"type": "set", "key": "k", "value": 1})
        self.assertEqual((await recv(a))["type"], "set")

    async def test_oversized_message_closes_the_socket(self):
        code = await self.new_room()
        a, _ = await self.join(code, "Alex")
        await a.send_str("x" * (hub.MAX_MESSAGE + 1))
        message = await a.receive()
        self.assertIn(message.type, (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED))

    async def test_room_creation_is_rate_limited_per_address(self):
        self.client.server.app["registry"].max_rooms = 1000
        for _ in range(hub.CREATE_LIMIT):
            self.assertEqual((await self.client.post("/api/rooms")).status, 200)
        self.assertEqual((await self.client.post("/api/rooms")).status, 429)
        self.clock[0] += hub.CREATE_WINDOW + 1
        self.assertEqual((await self.client.post("/api/rooms")).status, 200)

    async def test_forwarded_address_only_counts_when_the_proxy_is_trusted(self):
        app = self.client.server.app
        app["registry"].max_rooms = 1000
        headers = lambda n: {"X-Forwarded-For": f"1.2.3.4, 10.0.0.{n}"}  # noqa: E731
        for n in range(hub.CREATE_LIMIT):  # not trusted: the header is ignored, all share one address
            await self.client.post("/api/rooms", headers=headers(n))
        self.assertEqual((await self.client.post("/api/rooms", headers=headers(99))).status, 429)
        app["creations"].clear()
        app["trust_proxy"] = True
        for _ in range(hub.CREATE_LIMIT):
            await self.client.post("/api/rooms", headers=headers(1))
        self.assertEqual((await self.client.post("/api/rooms", headers=headers(1))).status, 429)
        self.assertEqual((await self.client.post("/api/rooms", headers=headers(2))).status, 200)

    async def test_idle_room_expires_and_connections_are_closed(self):
        code = await self.new_room()
        a, _ = await self.join(code, "Alex")
        self.clock[0] += 101
        message = await asyncio.wait_for(a.receive(), 2)
        self.assertEqual(message.type, WSMsgType.CLOSE)
        self.assertEqual(a.close_code, hub.CLOSE_EXPIRED)
        ws = await self.client.ws_connect(f"/ws/{code}")
        await ws.receive()
        self.assertEqual(ws.close_code, hub.CLOSE_NOT_FOUND)


if __name__ == "__main__":
    unittest.main()
