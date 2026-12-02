"""All-in-one service: ingestion worker thread -> SQLite (+ JSON/XML files) -> HTTP API/dashboard."""
import argparse
import logging
import threading

from .api import make_server
from .db import Database
from .emitters import FileSink
from .sources import FileSource, SyntheticSource
from .worker import IngestWorker, setup_logging

log = logging.getLogger("streampulse")


def main(argv=None):
    p = argparse.ArgumentParser(description="StreamPulse service (worker + API)")
    p.add_argument("--source", default="synthetic")
    p.add_argument("--fps", type=int, default=10)
    p.add_argument("--fail-rate", type=float, default=0.02)
    p.add_argument("--db", default="out/streampulse.db")
    p.add_argument("--out", default="out")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--no-worker", action="store_true", help="serve API only (worker runs elsewhere)")
    a = p.parse_args(argv)
    setup_logging(a.out)
    db = Database(a.db)
    if not a.no_worker:
        src = SyntheticSource(fps=a.fps, fail_rate=a.fail_rate) if a.source == "synthetic" else FileSource(a.source)
        w = IngestWorker(src, [FileSink(a.out), db], interval=1.0 / a.fps)
        threading.Thread(target=w.run, daemon=True, name="ingest").start()
    srv = make_server(db, a.host, a.port)
    log.info("dashboard: http://%s:%d/", a.host, a.port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
