"""The planner side of the co-op feature: server address handling, CSP, quest status for the room."""
import http.client
import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
from app import config, service  # noqa: E402
from test_service import Base  # noqa: E402


class OriginTests(unittest.TestCase):
    def test_normalises_to_a_plain_origin(self):
        cases = {
            "https://Coop.Example.com": "https://coop.example.com",
            "https://coop.example.com/r/abc?x=1#y": "https://coop.example.com",
            "  http://192.168.0.10:8780/  ": "http://192.168.0.10:8780",
            "http://localhost:8780": "http://localhost:8780",
        }
        for text, expected in cases.items():
            self.assertEqual(config.coop_origin(text), expected, text)

    def test_rejects_everything_else(self):
        bad = ["", None, "coop.example.com", "ftp://x.example.com", "javascript:alert(1)", "https://",
               "https://user:pw@example.com", "https://exa mple.com", "https://example.com:99999", "https://example.com:0",
               "https://example.com;img-src *", "https://-bad.example.com", "https://[::1]:80", "https://a.example.com\r\nX: y"]
        for text in bad:
            self.assertIsNone(config.coop_origin(text), repr(text))


class CoopServiceTests(Base):
    def test_state_carries_the_coop_settings(self):
        self.assertEqual(self.planner.state()["coop"], {"url": None, "name": None})
        self.planner.set_coop("https://coop.example.com/r/abc", "  Alex   B ")
        self.assertEqual(self.planner.state()["coop"], {"url": "https://coop.example.com", "name": "Alex B"})

    def test_settings_survive_a_setup_save(self):
        self.planner.set_coop("https://coop.example.com", "Alex")
        self.planner.setup({"pmc_level": 42, "faction": "BEAR", "mode": "pve", "log_dir": self.logs})
        self.assertEqual(self.planner.state()["coop"]["url"], "https://coop.example.com")

    def test_bad_address_is_refused_and_empty_clears(self):
        with self.assertRaises(service.SetupError):
            self.planner.set_coop("not a url", "x")
        self.planner.set_coop("https://coop.example.com", "x")
        self.planner.set_coop("", "")
        self.assertEqual(self.planner.state()["coop"], {"url": None, "name": None})

    def test_connect_src_allows_only_the_saved_server(self):
        self.assertEqual(self.planner.coop_connect_src(), "")
        self.planner.set_coop("https://coop.example.com", "x")
        self.assertEqual(self.planner.coop_connect_src(), " https://coop.example.com wss://coop.example.com")
        self.planner.set_coop("http://192.168.0.10:8780", "x")
        self.assertEqual(self.planner.coop_connect_src(), " http://192.168.0.10:8780 ws://192.168.0.10:8780")

    def test_quest_status_for_the_room(self):
        # setUp: quest b is started in the log, so a is done (inferred) and b is active. Nothing else is reported.
        self.assertEqual(self.planner.coop_quests(), {"a": "done", "b": "started"})
        self.planner.set_override("c", "done")
        self.assertEqual(self.planner.coop_quests()["c"], "done")

    def test_quest_status_without_data(self):
        os.remove(os.path.join(self.root, "data", "cache.json"))
        self.assertEqual(service.Planner(self.root).coop_quests(), {})


class CoopServerTests(Base):
    def setUp(self):
        super().setUp()
        self.httpd = server.create_server(self.planner, 0)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json", **(headers or {})})
        response = conn.getresponse()
        data = response.read()
        policy = response.getheader("Content-Security-Policy")
        conn.close()
        return response.status, data, policy

    def test_csp_follows_the_saved_server(self):
        _, _, policy = self.request("GET", "/")
        self.assertIn("connect-src 'self'", policy)
        self.assertNotIn("example.com", policy)
        status, data, _ = self.request("POST", "/api/coop/config", {"url": "https://coop.example.com", "name": "Alex"}, {"X-Planner": "1"})
        self.assertEqual((status, json.loads(data)), (200, {"url": "https://coop.example.com", "name": "Alex"}))
        _, _, policy = self.request("GET", "/")
        self.assertTrue(policy.endswith("connect-src 'self' https://coop.example.com wss://coop.example.com"), policy)

    def test_config_needs_the_csrf_header_and_a_valid_address(self):
        self.assertEqual(self.request("POST", "/api/coop/config", {"url": "https://x.example.com"})[0], 403)
        self.assertEqual(self.request("POST", "/api/coop/config", {"url": "nonsense"}, {"X-Planner": "1"})[0], 400)

    def test_quest_status_endpoint(self):
        status, data, _ = self.request("GET", "/api/coop/quests")
        self.assertEqual((status, json.loads(data)), (200, {"a": "done", "b": "started"}))

    def test_page_loads_the_coop_script_before_the_app(self):
        _, html, _ = self.request("GET", "/")
        self.assertLess(html.index(b"coop.js"), html.index(b"app.js"))
        self.assertEqual(self.request("GET", "/coop.js")[0], 200)


if __name__ == "__main__":
    unittest.main()
