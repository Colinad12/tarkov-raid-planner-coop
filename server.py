"""Local web server of the raid planner. Standard library only, reachable on 127.0.0.1 only.

Aufruf: python server.py [--port 8765] [--no-browser]
"""
import argparse
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from app import service  # noqa: E402

WEB_DIR = os.path.join(ROOT, "web")
MAX_BODY = 1024 * 1024
# Protection against foreign web pages that send requests to localhost (DNS rebinding, cross-site POST).
CSRF_HEADER = "X-Planner"

# Fixed types instead of mimetypes: that reads the Windows registry, where .js is text/plain on some PCs.
# Together with nosniff the browser would then refuse the script and the page would stay empty.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".ico": "image/x-icon",
}


def make_handler(planner):
    class Handler(BaseHTTPRequestHandler):
        server_version = "RaidPlaner"

        def log_message(self, *args):  # write nothing to the console: paths and parameters stay private
            pass

        def _report(self, error):
            """Names an unexpected error in the console window, so it can be reported. Request paths carry no personal data."""
            print(f"Error while handling {self.command} {urlparse(self.path).path}: {type(error).__name__}: {str(error)[:200]}",
                  file=sys.stderr, flush=True)

        # --- Helpers --------------------------------------------------------------------------------------------

        def _allowed_host(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ("127.0.0.1", "localhost")

        def _send(self, status, body, content_type="application/json; charset=utf-8"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            # connect-src: this server plus the one co-op server the user configured (if any)
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "img-src 'self' data: https://*.wikia.nocookie.net; connect-src 'self'" + planner.coop_connect_src())
            self.end_headers()
            self.wfile.write(body)

        def _json_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ValueError("Request too large")
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw or b"{}")

        # --- Routes ---------------------------------------------------------------------------------------------

        def do_GET(self):
            if not self._allowed_host():
                return self._send(403, {"error": "Host not allowed"})
            path = unquote(urlparse(self.path).path)
            try:
                if path.startswith("/api/"):
                    return self._api_get(path)
                return self._static(path)
            except Exception as error:  # no details to the browser, the interface shows a general message
                self._report(error)
                return self._send(500, {"error": "Internal error"})

        def do_POST(self):
            if not self._allowed_host():
                return self._send(403, {"error": "Host not allowed"})
            origin = self.headers.get("Origin")
            if (origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost")) or not self.headers.get(CSRF_HEADER):
                return self._send(403, {"error": "Request not allowed"})
            path = unquote(urlparse(self.path).path)
            try:
                return self._api_post(path, self._json_body())
            except service.SetupError as error:
                return self._send(400, {"error": str(error)})
            except ValueError:
                return self._send(400, {"error": "Invalid request"})
            except Exception as error:
                self._report(error)
                return self._send(500, {"error": "Internal error"})

        def _api_get(self, path):
            parts = path.strip("/").split("/")[1:]
            if parts == ["state"]:
                return self._send(200, planner.state())
            if parts == ["maps"]:
                return self._send(200, planner.maps())
            if parts == ["hideout"]:
                return self._send(200, planner.hideout_view())
            if parts == ["coop", "quests"]:
                return self._send(200, planner.coop_quests())
            if len(parts) == 2 and parts[0] == "map":
                view = planner.map_view(parts[1])
                return self._send(200, view) if view else self._send(404, {"error": "Map or data missing"})
            if len(parts) == 3 and parts[0] == "quest" and parts[2] == "predecessors":
                result = planner.predecessors(parts[1])
                return self._send(200, result) if result else self._send(404, {"error": "Unknown quest"})
            if len(parts) == 3 and parts[0] == "quest" and parts[2] == "info":
                result = planner.quest_info(parts[1])
                return self._send(200, result) if result else self._send(404, {"error": "Unknown quest"})
            return self._send(404, {"error": "Unknown"})

        def _api_post(self, path, body):
            if path == "/api/setup":
                return self._send(200, planner.setup(body))
            if path == "/api/hideout/level":
                planner.set_hideout_level(body.get("station"), body.get("level"))
                return self._send(200, planner.hideout_view())
            if path == "/api/hideout/plan":
                result = planner.hideout_plan(body.get("targets"), body.get("next"))
                return self._send(200, result) if result is not None else self._send(404, {"error": "Hideout data missing"})
            if path == "/api/coop/config":
                return self._send(200, planner.set_coop(body.get("url"), body.get("name")))
            if path == "/api/check-log-dir":
                return self._send(200, planner.check_log_dir(body.get("path")))
            if path == "/api/update-data":
                return self._send(200, planner.update_data())
            if path == "/api/update-check":
                return self._send(200, planner.check_updates())
            if path == "/api/update-install":
                return self._send(200, planner.install_update())
            if path == "/api/wiki":
                return self._send(200, planner.wiki_images(str(body.get("quest", ""))))
            if path == "/api/search":
                return self._send(200, planner.search(str(body.get("q", ""))[:100]))
            if path == "/api/plan":
                result = planner.plan(body.get("map"), [q for q in body.get("quests", []) if isinstance(q, str)])
                return self._send(200, result) if result else self._send(404, {"error": "Map or data missing"})
            if path in ("/api/route", "/api/export"):
                args = (body.get("map"), [q for q in body.get("quests", []) if isinstance(q, str)], body.get("spawn"),
                        body.get("extract"), [s for s in body.get("order") or [] if isinstance(s, str)])
                if path == "/api/export":
                    filename, document = planner.export_html(*args)
                    return self._send(200, {"filename": filename, "html": document})
                result = planner.route_view(*args)
                return self._send(200, result) if result else self._send(404, {"error": "Map or data missing"})
            if path == "/api/override-many":
                ids = [q for q in body.get("quests", []) if isinstance(q, str)]
                return self._send(200, {"marked": planner.set_overrides(ids, body.get("state"))})
            if path == "/api/quests/reset":
                planner.reset_quests()
                return self._send(200, {"ok": True})
            if path == "/api/anywhere":
                planner.set_anywhere(body.get("quest"), body.get("value"))
                return self._send(200, {"ok": True})
            if path == "/api/override":
                planner.set_override(body.get("quest"), body.get("state"))
                return self._send(200, {"ok": True})
            if path == "/api/predecessors/mark":
                return self._send(200, {"marked": planner.mark_predecessors(body.get("quest"))})
            if path == "/api/predecessors/unmark":
                planner.unmark_predecessors(body.get("quest"))
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "Unknown"})

        def _static(self, path):
            if path in ("", "/"):
                path = "/index.html"
            base = WEB_DIR
            if path.startswith("/maps/") and path.endswith(".svg"):  # Kartenbilder liegen in data/maps
                base, path = planner.maps_dir, path[len("/maps"):]
            full = os.path.realpath(os.path.join(base, path.lstrip("/")))
            if not full.startswith(os.path.realpath(base) + os.sep) or not os.path.isfile(full):
                return self._send(404, {"error": "Not found"})
            with open(full, "rb") as handle:
                data = handle.read()
            content_type = CONTENT_TYPES.get(os.path.splitext(full)[1].lower(), "application/octet-stream")
            return self._send(200, data, content_type)

    return Handler


def create_server(planner, port):
    """Binds to 127.0.0.1. If the port is taken, up to 20 further ports are tried."""
    last_error = None
    for candidate in range(port, port + 20) if port else [0]:
        try:
            return ThreadingHTTPServer(("127.0.0.1", candidate), make_handler(planner))
        except OSError as error:
            last_error = error
    raise last_error


def update_at_start(planner):
    """Checks for a newer release and installs it. True when the planner was replaced and has to stop now
    (a helper starts the new version). Any problem only prints a message, the planner starts normally."""
    print("Checking for updates ...")
    planner.check_updates(timeout=6)
    info = planner.update_info
    if planner.update_error:
        print("Update check skipped: " + planner.update_error)
    elif info and info["available"]:
        print(f"New version {info['latest']} found (you have {info['current']}). Updating ...")
        try:
            planner.install_update_files()
            return True
        except service.SetupError as error:
            print("Update failed: " + str(error))
    return False


def main():
    parser = argparse.ArgumentParser(description="Tarkov Raid Planner")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-update", action="store_true", help="do not check for updates at the start")
    args = parser.parse_args()
    planner = service.Planner(ROOT)
    if not args.no_update:
        if planner.config()["auto_update"]:
            if update_at_start(planner):
                return
        else:
            threading.Thread(target=planner.check_updates, daemon=True).start()  # only shows a hint in the page
    server = create_server(planner, args.port)
    planner.request_exit = lambda: threading.Thread(target=server.shutdown, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Raid Planner running at {url}  (Ctrl+C quits)")
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, args=[url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
