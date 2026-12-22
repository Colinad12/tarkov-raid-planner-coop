import gzip
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import net, tarkovdata  # noqa: E402


class FakeResponse:
    def __init__(self, body=b"ok", headers=None):
        self._body, self.headers = body, headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def http_error(code, reason="x"):
    return urllib.error.HTTPError("https://json.tarkov.dev/pve/tasks", code, reason, {}, io.BytesIO(b""))


class Download(unittest.TestCase):
    def setUp(self):
        self.sleeps = []
        patcher = mock.patch.object(net, "_sleep", self.sleeps.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_success_needs_one_call(self):
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(b"data")) as call:
            body, _ = net.get("https://json.tarkov.dev/x")
        self.assertEqual((body, call.call_count, self.sleeps), (b"data", 1, []))

    def test_bad_gateway_is_retried_and_then_succeeds(self):
        answers = [http_error(502, "Bad Gateway"), http_error(502, "Bad Gateway"), FakeResponse(b"fine")]
        with mock.patch("urllib.request.urlopen", side_effect=answers) as call:
            body, _ = net.get("https://json.tarkov.dev/x")
        self.assertEqual((body, call.call_count, self.sleeps), (b"fine", 3, [1, 2]))

    def test_permanent_server_error_explains_what_to_do(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(502, "Bad Gateway")) as call:
            with self.assertRaises(net.DownloadError) as caught:
                net.get("https://json.tarkov.dev/pve/tasks")
        message = str(caught.exception)
        self.assertEqual(call.call_count, 3)
        for text in ("json.tarkov.dev", "HTTP 502 Bad Gateway", "short outage", "existing data is kept"):
            self.assertIn(text.lower(), message.lower())

    def test_client_errors_are_not_retried(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(404, "Not Found")) as call:
            with self.assertRaises(net.DownloadError) as caught:
                net.get("https://assets.tarkov.dev/maps/svg/Nope.svg")
        self.assertEqual((call.call_count, self.sleeps), (1, []))
        self.assertIn("HTTP 404", str(caught.exception))

    def test_connection_problems_mention_vpn_and_proxy(self):
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("getaddrinfo failed")):
            with self.assertRaises(net.DownloadError) as caught:
                net.get("https://json.tarkov.dev/x")
        self.assertIn("VPN", str(caught.exception))
        self.assertIn("getaddrinfo failed", str(caught.exception))

    def test_timeouts_are_retried(self):
        answers = [TimeoutError("timed out"), FakeResponse(b"late")]
        with mock.patch("urllib.request.urlopen", side_effect=answers):
            self.assertEqual(net.get("https://json.tarkov.dev/x")[0], b"late")


class FetchJson(unittest.TestCase):
    def test_gzip_and_data_wrapper_are_handled(self):
        body = gzip.compress(json.dumps({"data": {"a": 1}}).encode())
        response = FakeResponse(body, {"Content-Encoding": "gzip", "Last-Modified": "Tue, 22 Dec 2026 10:00:00 GMT"})
        with mock.patch("urllib.request.urlopen", return_value=response):
            self.assertEqual(tarkovdata.fetch("/pve/tasks"), ({"a": 1}, "Tue, 22 Dec 2026 10:00:00 GMT"))

    def test_html_instead_of_json_is_explained(self):
        # A proxy or a captive portal answers with a web page instead of the data.
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(b"<html>Please log in</html>")):
            with self.assertRaises(net.DownloadError) as caught:
                tarkovdata.fetch("/pve/tasks")
        self.assertIn("did not return JSON", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
