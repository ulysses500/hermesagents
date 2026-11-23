"""Local HTTP fixture server for integration tests."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PRODUCT = """
<article class="product">
  <h2><a href="/p/{slug}">{name}</a></h2>
  <img src="/img/{slug}.jpg" alt="{name}">
  <span class="price">{price}</span>
  <p>{name} is a fixture product used for pagination tests.</p>
</article>
"""

PAGE1 = f"""<!doctype html><html lang="en"><head><title>Shop page one</title>
<meta name="description" content="Fixture catalogue page one."></head><body>
<h1>Products</h1><div class="grid">
{PRODUCT.format(slug='alpha', name='Alpha', price='$10.00')}
{PRODUCT.format(slug='beta', name='Beta', price='$20.00')}
{PRODUCT.format(slug='gamma', name='Gamma', price='$30.00')}
</div><a rel="next" href="/page2">Next</a></body></html>"""

PAGE2 = f"""<!doctype html><html lang="en"><head><title>Shop page two</title></head><body>
<h1>Products</h1><div class="grid">
{PRODUCT.format(slug='delta', name='Delta', price='$40.00')}
{PRODUCT.format(slug='epsilon', name='Epsilon', price='$50.00')}
</div></body></html>"""

JS_SHELL = """<!doctype html><html><head><title>App</title>
<script src="/a.js"></script><script src="/b.js"></script><script src="/c.js"></script>
<script src="/d.js"></script></head><body><div id="root"></div>
<script>window.__STATE__ = {"x": 1};</script></body></html>"""


class FixtureHandler(BaseHTTPRequestHandler):
    server_version = "Fixture/1.0"

    def log_message(self, *args):  # keep test output clean
        headers = {key.lower(): value for key, value in self.headers.items()}
        self.server.requests.append((self.command, self.path, headers))  # type: ignore[attr-defined]

    def _send(self, status: int, body: str | bytes, content_type: str = "text/html; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/robots.txt":
            self._send(200, "User-agent: *\nDisallow: /blocked\n", "text/plain")
            return
        if path == "/blocked":
            self._send(200, "<title>Should not be reached</title>")
            return
        if path == "/page2":
            self._send(200, PAGE2)
            return
        if path == "/image":
            self._send(200, b"\x89PNG\r\n\x1a\n" + b"0" * 100, "image/png")
            return
        if path == "/large":
            self._send(200, "x" * 200_000)
            return
        if path == "/redirect-file":
            self.send_response(302)
            self.send_header("location", "file:///etc/passwd")
            self.end_headers()
            return
        if path == "/redirect-private":
            self.send_response(302)
            self.send_header("location", "http://127.0.0.1:1/")
            self.end_headers()
            return
        if path == "/redirect-ok":
            self.send_response(302)
            self.send_header("location", "/page2")
            self.end_headers()
            return
        if path == "/headers":
            import json

            self._send(200, json.dumps({"ua": self.headers.get("user-agent", ""), "accept": self.headers.get("accept", "")}), "application/json")
            return
        if path == "/js":
            self._send(200, JS_SHELL)
            return
        self._send(200, PAGE1)


class FixtureServer:
    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        self.httpd.requests = []  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def requests(self):
        return self.httpd.requests  # type: ignore[attr-defined]

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
