"""SQLite storage for feed events + health heartbeats (portable SQL: maps 1:1 to PostgreSQL/MySQL)."""
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,  -- BIGSERIAL / BIGINT AUTO_INCREMENT
    stream_id     TEXT    NOT NULL,
    seq           INTEGER NOT NULL,
    ts            TEXT    NOT NULL,                   -- ISO-8601 UTC; TIMESTAMPTZ in Postgres
    brightness    REAL,
    motion        REAL,
    scene_score   REAL,
    scene_change  INTEGER NOT NULL DEFAULT 0,         -- BOOLEAN
    audio_rms_db  REAL,
    black         INTEGER NOT NULL DEFAULT 0,
    silent        INTEGER NOT NULL DEFAULT 0,
    status        TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_stream_ts ON events (stream_id, ts);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events (ts);
CREATE TABLE IF NOT EXISTS heartbeats (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    stream_id     TEXT    NOT NULL,
    ts            TEXT    NOT NULL,
    status        TEXT    NOT NULL,
    uptime_s      REAL,
    frames_ok     INTEGER,
    errors        INTEGER,
    reconnects    INTEGER,
    availability  REAL
);
CREATE INDEX IF NOT EXISTS ix_hb_stream_ts ON heartbeats (stream_id, ts);
"""

EVENT_COLS = ("stream_id", "seq", "ts", "brightness", "motion", "scene_score", "scene_change",
              "audio_rms_db", "black", "silent", "status")
HB_COLS = ("stream_id", "ts", "status", "uptime_s", "frames_ok", "errors", "reconnects", "availability")
BOOL_COLS = ("scene_change", "black", "silent")


def _insert_sql(table, cols):
    return f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"


class Database:
    """Thread-safe wrapper; also usable directly as a worker sink: db(kind, data)."""

    def __init__(self, path="streampulse.db"):
        self.conn = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            if str(path) != ":memory:":
                self.conn.execute("PRAGMA journal_mode=WAL")  # concurrent readers while worker writes
            self.conn.executescript(SCHEMA)

    def _write(self, sql, params):
        with self.lock, self.conn:
            self.conn.execute(sql, params)

    def _read(self, sql, params=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params)]

    def insert_event(self, e):
        self._write(_insert_sql("events", EVENT_COLS),
                    [int(bool(e.get(c))) if c in BOOL_COLS else e.get(c) for c in EVENT_COLS])

    def insert_heartbeat(self, h):
        self._write(_insert_sql("heartbeats", HB_COLS), [h.get(c) for c in HB_COLS])

    def __call__(self, kind, data):
        (self.insert_event if kind == "event" else self.insert_heartbeat)(data)

    def recent_events(self, limit=50, stream_id=None):
        where, params = ("WHERE stream_id = ?", [stream_id]) if stream_id else ("", [])
        rows = self._read(f"SELECT * FROM events {where} ORDER BY ts DESC, id DESC LIMIT ?", params + [limit])
        for r in rows:
            for c in BOOL_COLS:
                r[c] = bool(r[c])
        return rows

    def latest_health(self, stream_id=None):
        where, params = ("WHERE stream_id = ?", [stream_id]) if stream_id else ("", [])
        rows = self._read(f"SELECT * FROM heartbeats {where} ORDER BY ts DESC, id DESC LIMIT 1", params)
        return rows[0] if rows else None

    def stats(self):
        return self._read("""SELECT COUNT(*) AS events,
            COALESCE(SUM(scene_change),0) AS scene_changes, COALESCE(SUM(black),0) AS black_frames,
            COALESCE(SUM(silent),0) AS silent_frames,
            COALESCE(SUM(status <> 'OK'),0) AS degraded_frames FROM events""")[0]

    def prune(self, keep_hours=24):
        """Retention: delete rows older than keep_hours. Returns rows deleted."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=keep_hours)).isoformat(timespec="milliseconds")
        with self.lock, self.conn:
            n = self.conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,)).rowcount
            n += self.conn.execute("DELETE FROM heartbeats WHERE ts < ?", (cutoff,)).rowcount
        return n

    def close(self):
        self.conn.close()
