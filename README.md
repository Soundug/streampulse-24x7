# StreamPulse 24×7

A small working prototype of a 24×7 multimedia feed and monitoring pipeline, modeled on broadcast radio/TV monitoring. The streams are simulated (synthetic frames with a tone, or a looped local video), so no tuner is needed.

```
 media source ──► IngestWorker ──► FrameAnalyzer (OpenCV)
 (synthetic /       │  retries, health,      brightness · motion · scene cut · audio RMS
  looped file)      │  reconnects            black / silence detection
                    ▼
        sinks: FileSink (feed.jsonl, feed.xml, health.json)  +  Database (SQLite, WAL)
                                                                  │
                                         ThreadingHTTPServer API ◄┘ ──► HTML/JS dashboard (polls every 2s)
```

| Module | Role |
|---|---|
| `streampulse/sources.py` | `SyntheticSource` (scene cuts, silent gaps, black slates, injected corrupt chunks) and `FileSource` (loops a video) |
| `streampulse/metrics.py` | Per-frame metrics: brightness, motion, scene-change score, audio dBFS, black/silent flags |
| `streampulse/worker.py` | Ingestion loop that keeps running on bad chunks: OK / DEGRADED / DOWN, auto-reopen, heartbeats, rotating log |
| `streampulse/emitters.py` | JSON Lines plus an atomically replaced XML snapshot and health JSON |
| `streampulse/db.py` | SQLite schema (events and heartbeats, indexed on `(stream_id, ts)`), queries, retention pruning |
| `streampulse/api.py` | HTTP API and dashboard, standard library only |
| `streampulse/app.py` | Runs everything in one process: worker thread plus API |
| `scripts/sp.py` | Helper commands: setup, lint, test, run, health, rotate, prune, clean, docker-build, docker-up |

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
python scripts/sp.py setup                              # install runtime + dev dependencies
python scripts/sp.py test                               # 13 unit/integration tests
python scripts/sp.py run -- --fps 10 --fail-rate 0.05   # then open http://127.0.0.1:8080/
python scripts/sp.py health                             # exit 0 = healthy, 1 = unhealthy/unreachable
```
Worker only (files, no database or API): `python -m streampulse.worker --frames 200`. To monitor a real clip: `--source media/clip.mp4`.

**Docker:** `docker compose up -d --build`, then open http://localhost:8080. The image has a built-in health check.

## HTTP API
| Endpoint | Returns |
|---|---|
| `GET /` | Live dashboard |
| `GET /api/health` | Latest heartbeat plus `heartbeat_age_s`. HTTP 200 for OK/DEGRADED, 503 for DOWN, STALE (no heartbeat for more than 15s) or NO_DATA |
| `GET /api/events?limit=50&stream_id=ch1` | Most recent events first |
| `GET /api/stats` | Counts of events, scene changes, black frames, silent frames and degraded frames |
| `GET /feed.json` / `GET /feed.xml` | Feed snapshot (health plus events) as JSON, or events as XML |

## Operations
- **Log rotation:** the app rotates its own log at 5 MB and keeps 3 old copies. `sp.py rotate --max-mb 10 --keep 5` gzips large `*.log` and `*.jsonl` files; run it from cron.
- **Retention:** `sp.py prune --keep-hours 24` deletes old events and heartbeats from the database.
- **CI** (`.github/workflows/ci.yml`): on every push it runs ruff and pytest on Python 3.11 and 3.12, then builds the Docker image and smoke-tests the running container's `/api/health` and `/feed.xml`.

## How it maps to broadcast monitoring
| Broadcast concept | Here |
|---|---|
| Off-air / black-screen detection | `black` flag (mean luma below 16) |
| Dead-air / silence detection | `silent` flag (RMS below -50 dBFS) |
| Frozen picture / program change | `motion` score and histogram `scene_change` |
| Signal loss and recovery | Consecutive errors mark the feed DOWN, then the source is reopened and `reconnects` goes up |
| As-run log / compliance record | `events` table plus JSON/XML feeds |
| NOC status wall | Dashboard and `/api/health` (STALE if the worker stops sending heartbeats) |

## Trade-offs
- **Python only (no C++):** OpenCV already runs native code underneath, and one language keeps the prototype small. The metric functions are pure and could be ported to C++ without changing their contracts.
- **Standard-library HTTP server and SQLite:** no extra dependencies, and WAL mode lets the API read while the worker writes. The schema uses portable types: `INTEGER PRIMARY KEY AUTOINCREMENT` becomes `BIGSERIAL`, ISO text timestamps become `TIMESTAMPTZ`, and the 0/1 columns become `BOOLEAN`, so it moves to PostgreSQL or MySQL directly.
- **Polling instead of push:** a 2s poll is simple and robust. For many viewers, Server-Sent Events or WebSockets would scale better.
- **Simulated streams:** fully reproducible, and faults can be injected (`--fail-rate`) for testing. Real feeds would plug in through `FileSource` (OpenCV accepts RTSP/HTTP URLs) or a capture-card source with the same `read()`/`reopen()` interface.
