"""Dependency-free HTTP feed API + dashboard (stdlib ThreadingHTTPServer)."""
import json
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .emitters import to_xml

STATIC = Path(__file__).parent / "static"
STALE_AFTER_S = 15  # no heartbeat for this long => feed considered STALE


def health_payload(db):
    hb = db.latest_health()
    if not hb:
        return {"status": "NO_DATA"}
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(hb["ts"])).total_seconds()
    hb["heartbeat_age_s"] = round(age, 2)
    if age > STALE_AFTER_S:
        hb["status"] = "STALE"
    return hb


class Handler(BaseHTTPRequestHandler):
    db = None  # bound by make_server

    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj))

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            limit = max(1, min(500, int(q.get("limit", ["50"])[0])))
        except ValueError:
            return self._json({"error": "limit must be an integer"}, 400)
        stream = q.get("stream_id", [None])[0]
        try:
            if u.path in ("/", "/index.html"):
                self._send(200, (STATIC / "index.html").read_bytes(), "text/html")
            elif u.path == "/api/health":
                h = health_payload(self.db)
                self._json(h, 200 if h["status"] in ("OK", "DEGRADED") else 503)
            elif u.path == "/api/events":
                self._json(self.db.recent_events(limit, stream))
            elif u.path == "/api/stats":
                self._json(self.db.stats())
            elif u.path == "/feed.json":
                self._json({"health": health_payload(self.db), "events": self.db.recent_events(limit, stream)})
            elif u.path == "/feed.xml":
                self._send(200, to_xml(self.db.recent_events(limit, stream)), "application/xml")
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:  # never let one bad request kill the server
            self._json({"error": str(e)}, 500)

    def log_message(self, *args):  # keep console quiet; worker logs matter more
        pass


def make_server(db, host="127.0.0.1", port=8080):
    handler = type("BoundHandler", (Handler,), {"db": db})
    return ThreadingHTTPServer((host, port), handler)
