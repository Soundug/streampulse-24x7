"""Continuous ingestion worker: read -> analyze -> emit, resilient to bad chunks."""
import argparse
import logging
import os
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from .emitters import FileSink
from .metrics import FrameAnalyzer
from .sources import FileSource, StreamError, SyntheticSource

log = logging.getLogger("streampulse")


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class IngestWorker:
    def __init__(self, source, sinks=(), stream_id="ch1", interval=0.0,
                 max_consecutive_errors=5, heartbeat_every=10, clock=time.monotonic):
        self.source, self.sinks, self.stream_id = source, list(sinks), stream_id
        self.interval, self.max_err = interval, max_consecutive_errors
        self.hb_every, self.clock = heartbeat_every, clock
        self.analyzer = FrameAnalyzer()
        self.started = clock()
        self.seq = self.frames_ok = self.errors = self.consecutive = self.reconnects = 0
        self.status = "STARTING"

    def _emit(self, kind, data):
        for s in self.sinks:
            try:
                s(kind, data)
            except Exception:  # a broken sink must not kill ingestion
                log.exception("sink failed")

    def health(self):
        total = self.frames_ok + self.errors
        return {
            "type": "heartbeat", "ts": utcnow(), "stream_id": self.stream_id, "status": self.status,
            "uptime_s": round(self.clock() - self.started, 2), "frames_ok": self.frames_ok,
            "errors": self.errors, "reconnects": self.reconnects,
            "availability": round(self.frames_ok / total, 4) if total else 1.0,
        }

    def step(self):
        """Process one frame. Never raises on media errors; returns the event dict or None."""
        self.seq += 1
        event = None
        try:
            frame, audio = self.source.read()
            m = self.analyzer.analyze(frame, audio)
        except (StreamError, ValueError) as e:
            self.errors += 1
            self.consecutive += 1
            log.warning("stream error (%d consecutive): %s", self.consecutive, e)
            if self.consecutive >= self.max_err:
                self.status = "DOWN"
                self.reconnects += 1
                log.error("stream DOWN, reopening source")
                self.source.reopen()
                self.consecutive = 0
            else:
                self.status = "DEGRADED"
        else:
            self.frames_ok += 1
            self.consecutive = 0
            self.status = "DEGRADED" if (m["black"] or m["silent"]) else "OK"
            event = {"type": "event", "seq": self.seq, "ts": utcnow(), "stream_id": self.stream_id,
                     **m, "status": self.status}
            self._emit("event", event)
        if self.seq % self.hb_every == 0:
            hb = self.health()
            log.info("heartbeat %s", hb)
            self._emit("heartbeat", hb)
        return event

    def run(self, max_frames=None):
        log.info("ingest started stream=%s", self.stream_id)
        try:
            while max_frames is None or self.seq < max_frames:
                t0 = time.monotonic()
                self.step()
                if self.interval:
                    time.sleep(max(0.0, self.interval - (time.monotonic() - t0)))
        except KeyboardInterrupt:
            log.info("stopped by user")
        return self.health()


def setup_logging(out_dir, max_bytes=5_000_000, backups=3):
    os.makedirs(out_dir, exist_ok=True)
    fh = RotatingFileHandler(os.path.join(out_dir, "streampulse.log"), maxBytes=max_bytes, backupCount=backups)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(threadName)s %(message)s",
                        handlers=[logging.StreamHandler(), fh])


def main(argv=None):
    p = argparse.ArgumentParser(description="StreamPulse ingestion worker")
    p.add_argument("--source", default="synthetic", help="'synthetic' or path to a video file")
    p.add_argument("--fps", type=int, default=10)
    p.add_argument("--frames", type=int, default=None, help="stop after N frames (default: run forever)")
    p.add_argument("--fail-rate", type=float, default=0.02, help="synthetic corrupt-chunk probability")
    p.add_argument("--out", default="out")
    p.add_argument("--stream-id", default="ch1")
    a = p.parse_args(argv)
    setup_logging(a.out)
    src = SyntheticSource(fps=a.fps, fail_rate=a.fail_rate) if a.source == "synthetic" else FileSource(a.source)
    w = IngestWorker(src, [FileSink(a.out)], stream_id=a.stream_id, interval=1.0 / a.fps)
    print(w.run(a.frames))


if __name__ == "__main__":
    main()
