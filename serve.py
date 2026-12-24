#!/usr/bin/env python3
"""Local dashboard server: python serve.py  ->  http://127.0.0.1:8000
Lets the dashboard save watchlist.json, likes.json and data/profile.json to disk."""
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8000
WRITABLE = {"/api/watchlist": ("watchlist.json", "targets"),
            "/api/likes": ("likes.json", "interested"),
            "/api/profile": ("data/profile.json", "fund")}
PUBLIC = {"/", "/index.html", "/app.js", "/styles.css", "/icon.png", "/catalog.json", "/deals.json",
          "/watchlist.json", "/likes.json", "/data/profile.json"}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _local(self) -> bool:  # blocks DNS rebinding
        return self.headers.get("Host") in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if not self._local() or path not in PUBLIC | {"/api/ping"}:
            return self.send_error(404)
        if path == "/api/ping":
            self.send_response(204)
            return self.end_headers()
        super().do_GET()

    def do_HEAD(self):
        self.send_error(405)

    def do_PUT(self):
        # A JSON content type forces a CORS preflight, so other websites cannot write here.
        target = WRITABLE.get(self.path)
        if not (self._local() and target and self.headers.get("Content-Type") == "application/json"):
            return self.send_error(403)
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 2_000_000:
            return self.send_error(413)
        try:
            data = json.loads(self.rfile.read(length))
            assert isinstance(data, dict) and target[1] in data
        except (ValueError, AssertionError):
            return self.send_error(400)
        out = ROOT / target[0]
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    print(f"Grail Watch Hunter on http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
