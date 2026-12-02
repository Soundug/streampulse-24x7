import json
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import pytest

from streampulse.api import make_server
from streampulse.db import Database
from streampulse.sources import SyntheticSource
from streampulse.worker import IngestWorker


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "t.db")
    yield d
    d.close()


@pytest.fixture
def api(db):
    srv = make_server(db, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(path):
        try:
            with urllib.request.urlopen(base + path, timeout=5) as r:
                return r.status, r.headers["Content-Type"], r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers["Content-Type"], e.read().decode()
    yield get
    srv.shutdown()
    srv.server_close()


def ingest(db, n=30, **kw):
    w = IngestWorker(SyntheticSource(scene_every=10, **kw), [db], heartbeat_every=10)
    w.run(max_frames=n)
    return w


def test_schema_has_timestamp_indexes(db):
    names = {r["name"] for r in db._read("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"ix_events_stream_ts", "ix_events_ts", "ix_hb_stream_ts"} <= names
    plan = db._read("EXPLAIN QUERY PLAN SELECT * FROM events WHERE stream_id='ch1' ORDER BY ts DESC")
    assert "ix_events_stream_ts" in " ".join(r["detail"] for r in plan)


def test_persistence_and_queries(db, tmp_path):
    ingest(db, 30)
    ev = db.recent_events(5)
    assert len(ev) == 5 and ev[0]["seq"] == 30 and isinstance(ev[0]["black"], bool)
    assert db.latest_health()["frames_ok"] == 30
    s = db.stats()
    assert s["events"] == 30 and s["scene_changes"] >= 2 and s["silent_frames"] == 10
    db2 = Database(tmp_path / "t.db")  # survives reopen
    assert db2.stats()["events"] == 30
    db2.close()


def test_prune_retention(db):
    old = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    db.insert_event({"stream_id": "ch1", "seq": 1, "ts": old, "status": "OK"})
    ingest(db, 5)
    assert db.prune(keep_hours=24) == 1 and db.stats()["events"] == 5


def test_api_endpoints(db, api):
    assert api("/api/health")[0] == 503  # no data yet
    ingest(db, 20)
    code, _, body = api("/api/health")
    assert code == 200 and json.loads(body)["frames_ok"] == 20
    code, _, body = api("/api/events?limit=3")
    assert code == 200 and [e["seq"] for e in json.loads(body)] == [20, 19, 18]
    assert json.loads(api("/api/stats")[2])["events"] == 20
    assert len(json.loads(api("/feed.json?limit=4")[2])["events"]) == 4
    code, ctype, body = api("/feed.xml?limit=7")
    assert "xml" in ctype and len(ET.fromstring(body)) == 7
    code, ctype, body = api("/")
    assert code == 200 and "text/html" in ctype and "StreamPulse" in body
    assert api("/nope")[0] == 404 and api("/api/events?limit=x")[0] == 400


def test_stale_feed_reported(db, api):
    db.insert_heartbeat({"stream_id": "ch1", "ts": "2020-01-01T00:00:00.000+00:00", "status": "OK"})
    code, _, body = api("/api/health")
    assert code == 503 and json.loads(body)["status"] == "STALE"


def test_end_to_end_with_faults(db, api):
    w = ingest(db, 100, fail_rate=0.2, seed=3)
    h = json.loads(api("/api/health")[2])
    assert h["errors"] == w.errors > 0 and json.loads(api("/api/stats")[2])["events"] == w.frames_ok
