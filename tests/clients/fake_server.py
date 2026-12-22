"""A tiny local HTTP server that plays scripted model-server responses."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Reply:
    def __init__(self, status=200, body=None, events=None, delay=0.0, stall=None, trickle=None, hangup=False):
        self.status, self.body, self.events = status, body, events
        self.delay, self.stall, self.trickle, self.hangup = delay, stall, trickle, hangup


class FakeServer:
    """routes: {(method, path): Reply or list of Replies used in order}."""

    def __init__(self, routes):
        self.routes = routes
        self.requests: list[tuple[str, str, dict, dict | None]] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                server.requests.append((self.command, self.path, dict(self.headers), body))
                reply = server.routes.get((self.command, self.path), Reply(404, body={"error": "nope"}))
                if isinstance(reply, list):
                    reply = reply.pop(0)
                try:
                    self._send(reply)
                except OSError:
                    pass  # the client gave up, which some tests want

            def _send(self, reply):
                if reply.delay:
                    time.sleep(reply.delay)
                self.send_response(reply.status)
                self.end_headers()
                if reply.events is None:
                    self.wfile.write(json.dumps(reply.body).encode())
                    return
                for event in reply.events:
                    text = event if isinstance(event, str) else json.dumps(event)
                    self.wfile.write(f"data: {text}\n\n".encode())
                    self.wfile.flush()
                if reply.stall:
                    time.sleep(reply.stall)
                if reply.trickle:
                    end = time.monotonic() + reply.trickle
                    while time.monotonic() < end:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        time.sleep(0.05)

            do_GET = do_POST = _serve

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
